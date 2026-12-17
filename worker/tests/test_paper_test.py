"""Controlled paper-order test: every gate and every realistic failure, against a stateful broker simulator.
No network, no orders. See tests/sim.py for what the simulator models (late fills, timeouts, pending orders...)."""
import json

import pytest

from anchorline import paper_test as pt
from anchorline.lock import LockLost
from tests import sim
from tests.sim import Broker, Sheets, make


def run(**kw):
    cfg, deps, runs, clock = make(**kw)
    return pt.run_round_trip(cfg, deps, runs, sim.WL), deps


def abort(match, **kw):
    with pytest.raises(pt.Abort, match=match) as e:
        run(**kw)
    return e


@pytest.fixture(autouse=True)
def gate_env(monkeypatch):
    monkeypatch.setenv("ANCHORLINE_PAPER_TEST", "1")
    monkeypatch.setenv("DRY_RUN", "0")
    monkeypatch.setenv("GITHUB_REF", "refs/heads/main")
    monkeypatch.setenv("GITHUB_RUN_ID", "999")


def phases(sheets):
    return sheets.phases()


# ------------------------------------------------------------------ the happy path, step by step

def test_round_trip_exact_sequence_and_zero_position_reconciliation():
    sheets = Sheets()
    broker = Broker()
    out, deps = run(sheets=sheets, broker=broker)
    assert [(s, q) for s, q, _, _ in broker.submissions] == [("buy", 5), ("sell", 5)]
    buy_cid, sell_cid = broker.submissions[0][3], broker.submissions[1][3]
    assert buy_cid.endswith("-buy") and sell_cid.endswith("-sell-1") and buy_cid.startswith("paper_test-")
    assert phases(sheets) == ["intent", "bought", "selling", "complete"]
    assert broker.pos.get("KO", 0) == 0 and broker.positions() == []
    assert broker.cancels == []   # filled orders are never cancelled
    assert out["filled_qty"] == 5 and out["fill_check"] == "verified" and out["pnl"] == 0.0
    trades = sheets.tabs["Trades"]
    assert [t["side"] for t in trades] == ["buy", "sell"] and all(t["test"] == "paper_test" for t in trades)
    assert all(t["confidence"] == "" for t in trades) and all(t["news_url"] == sim.URL for t in trades)
    assert "human-approved" in trades[0]["reason"] and trades[0]["approval_path"] == pt.APPROVAL_PATH
    kinds = [r["kind"] for r in sheets.tabs["Reports"] if r["kind"].startswith("lock_")]
    assert kinds[-1] == "lock_release" and "lock_acquire" in kinds


def test_intent_is_durable_before_any_order_exists():
    seen = {}
    broker = Broker(on_submit=lambda side: seen.setdefault(side, list(sheets.phases())))
    sheets = Sheets()
    run(sheets=sheets, broker=broker)
    assert seen["buy"] == ["intent"] and seen["sell"] == ["intent", "bought", "selling"]


def test_orders_are_price_protected_limit_orders_within_the_cap():
    broker = Broker(price=100.0)
    run(broker=broker)
    side, qty, limit, _ = broker.submissions[0]
    assert limit == 101.0 and qty == 5 and qty * limit <= pt.MAX_NOTIONAL
    assert broker.submissions[1][2] == 98.0


def test_buy_is_not_chased_when_worst_case_exceeds_cap():  # P6
    sheets, broker = Sheets(), Broker(price=119.5)
    abort(r"exceeds the \$600", sheets=sheets, broker=broker)
    assert broker.submissions == [] and sheets.phases() == []


def test_test_buy_does_not_consume_a_production_entry():  # P9
    from anchorline.main import entries_step  # noqa: F401  (exists: the production path)
    sheets = Sheets()
    run(sheets=sheets)
    buys = [t for t in sheets.tabs["Trades"] if t["side"] == "buy"]
    counted = [t for t in buys if t.get("test") != "paper_test"]
    assert buys and counted == []


def test_confidence_is_not_fabricated_as_a_model_score():  # P11
    out, _ = run()
    assert out["approval_path"] == "controlled_test_human_approved_environment"
    src = open(pt.__file__).read()
    assert "1.0, settings" not in src and "max(settings[\"confidence_threshold\"], MIN_CONFIDENCE)" in src


def test_no_model_and_no_mail_are_reachable():
    cfg, deps, runs, clock = make()
    paper = pt.build_paper_deps.__wrapped__ if hasattr(pt.build_paper_deps, "__wrapped__") else None
    assert paper is None
    for name in ("the model", "mail"):
        with pytest.raises(RuntimeError, match="not available in the paper-order test"):
            pt._refuse(name)()


def test_workflow_passes_no_model_or_mail_secrets():  # item 18
    import pathlib
    wf = (pathlib.Path(pt.__file__).resolve().parents[2] / ".github/workflows/paper-test.yml").read_text()
    for name in ("GEMINI_API_KEY", "GEMINI_MODEL", "MAIL_ADDRESS", "MAIL_APP_PASSWORD"):
        assert "secrets." + name not in wf and "vars." + name not in wf


# ------------------------------------------------------------------ input and environment gates

def test_confirmation_text_and_symbol_and_quantity():
    with pytest.raises(pt.Abort):
        pt.check_inputs("run", "go")
    with pytest.raises(pt.Abort):
        pt.check_inputs("flatten", pt.CONFIRM_RUN)
    with pytest.raises(pt.Abort):
        pt.check_inputs("run", pt.CONFIRM_RUN, symbol="AAPL")
    with pytest.raises(pt.Abort):
        pt.check_inputs("run", pt.CONFIRM_RUN, qty=6)
    pt.check_inputs("run", pt.CONFIRM_RUN)


@pytest.mark.parametrize("var,val", [("ANCHORLINE_PAPER_TEST", "0"), ("DRY_RUN", "1"), ("DRY_RUN", ""),
                                     ("GITHUB_REF", "refs/heads/feat/x")])
def test_process_flags_must_be_exact(monkeypatch, var, val):
    monkeypatch.setenv(var, val)
    with pytest.raises(pt.Abort):
        pt.check_inputs("run", pt.CONFIRM_RUN)


def test_dry_run_unset_is_refused(monkeypatch):
    monkeypatch.delenv("DRY_RUN")
    with pytest.raises(pt.Abort, match="DRY_RUN"):
        pt.check_inputs("run", pt.CONFIRM_RUN)


@pytest.mark.parametrize("minute", [0, 5, 10, 28, 35, 40])
def test_outside_quiet_window_aborts(minute):
    from datetime import timedelta
    with pytest.raises(pt.Abort, match="quiet window"):
        pt.check_window(sim.NOW.replace(minute=minute % 60))


def _env(reviewers=True, branches=("main",), protected=False, custom=True):
    def f():
        return {"protection_rules": [{"type": "required_reviewers", "reviewers": [{"x": 1}] if reviewers else [],
                                      "prevent_self_review": False}],
                "deployment_branch_policy": {"protected_branches": protected, "custom_branch_policies": custom} if custom or protected else None,
                "_branch_policies": [{"name": b, "type": "branch"} for b in branches]}
    return f


def test_environment_protection_accepts_the_documented_configuration():
    assert "prevent_self_review" in pt.check_environment_protection(_env())


@pytest.mark.parametrize("kw,match", [(dict(reviewers=False), "required reviewers"),
                                      (dict(branches=("main", "dev")), "exactly 'main'"),
                                      (dict(branches=()), "exactly 'main'"),
                                      (dict(branches=("develop",)), "exactly 'main'"),
                                      (dict(protected=True, custom=False), "selected branches"),
                                      (dict(custom=False), "selected branches")])
def test_environment_protection_fails_closed(kw, match):
    with pytest.raises(pt.Abort, match=match):
        pt.check_environment_protection(_env(**kw))


def test_environment_that_cannot_be_read_fails_closed():
    def boom():
        raise RuntimeError("403")
    with pytest.raises(pt.Abort, match="refusing to run unprotected"):
        pt.check_environment_protection(boom)


def test_missing_environment_with_no_protection_rules_is_refused():
    with pytest.raises(pt.Abort):
        pt.check_environment_protection(lambda: {"protection_rules": [], "deployment_branch_policy": None})


@pytest.mark.parametrize("acct,match", [({"status": "INACTIVE"}, "not active"), ({"trading_blocked": True}, "not active"),
                                        ({"account_number": "123456"}, "not a paper account")])
def test_account_gates(acct, match):
    abort(match, broker=Broker(account=dict({"status": "ACTIVE", "trading_blocked": False, "account_blocked": False,
                                             "account_number": "PA1"}, **acct)))


def test_market_closed_aborts():
    abort("market is closed", broker=Broker(is_open=False))


def test_wrong_base_url_aborts():
    b = Broker(); b.base = "https://api.alpaca.markets"
    abort("exact paper endpoint", broker=b)


def test_ko_not_on_watchlist_aborts():
    cfg, deps, runs, _ = make()
    with pytest.raises(pt.Abort, match="not on the watchlist"):
        pt.run_round_trip(cfg, deps, runs, {"AAPL": "Apple"})


def test_watchlist_subset_excluding_ko_is_honoured():  # P8
    sheets, broker = Sheets(), Broker()
    sheets.append("Reports", {"ts": "2026-12-17T14:00:00Z", "kind": "setting", "payload": json.dumps({"watchlist_subset": ["AAPL"]})})
    abort("excluded by the current watchlist", sheets=sheets, broker=broker)
    assert broker.submissions == []


def test_pause_is_respected():
    sheets = Sheets()
    sheets.append("Reports", {"ts": "2026-12-17T14:00:00Z", "kind": "setting", "payload": json.dumps({"paused": True})})
    abort("paused", sheets=sheets)


def test_existing_ko_position_open_orders_and_sheet_trade_abort():
    abort("existing KO position", broker=Broker(start_pos={"KO": 2}))
    abort("open orders", broker=Broker(preexisting_open=[{"id": "x", "symbol": "AAPL", "side": "buy", "status": "new",
                                                          "client_order_id": "z", "filled_qty": "0"}]))
    sheets = Sheets()
    sheets.append("Trades", {"trade_id": "t1", "symbol": "KO", "side": "buy", "qty": 1})
    abort("open KO trade", sheets=sheets)


def test_no_real_filing_link_aborts_and_none_is_invented():
    sheets, broker = Sheets(), Broker()
    abort("no real KO filing link", sheets=sheets, broker=broker, news=False)
    assert broker.submissions == [] and sheets.phases() == []


def test_low_cash_guardrail_still_applies():
    abort("guardrail rejected", broker=Broker(cash=10000.0))


def test_unresolved_previous_test_blocks_a_new_one():
    sheets = Sheets()
    sheets.append("Reports", {"ts": "2026-12-17T14:00:00Z", "kind": "paper_test_state",
                              "payload": json.dumps({"test_id": "old", "phase": "selling"})})
    abort("previous paper test is unresolved", sheets=sheets)


def test_sheets_unavailable_aborts_fail_closed():
    abort("Sheets unavailable", sheets=Sheets(fail_read=True))


# ------------------------------------------------------------------ P1: late fill after cancel

def test_late_fill_after_cancel_is_recovered_not_orphaned():  # P1
    sheets, broker = Sheets(), Broker(buy_fill="none", late_fill=3)
    out, _ = run(sheets=sheets, broker=broker)
    assert out["filled_qty"] == 3 and broker.pos.get("KO", 0) == 0
    assert [s for s, *_ in broker.submissions] == ["buy", "sell"] and broker.submissions[1][1] == 3
    assert phases(sheets)[-1] == "complete"


def test_zero_fill_buy_is_cancelled_and_leaves_nothing_behind():
    sheets, broker = Sheets(), Broker(buy_fill="none")
    abort("buy not filled", sheets=sheets, broker=broker)
    assert [s for s, *_ in broker.submissions] == ["buy"] and broker.pos.get("KO", 0) == 0
    assert phases(sheets) == ["intent", "aborted_clean"] and sheets.tabs["Trades"] == []


def test_partial_fill_sells_only_the_filled_quantity():
    sheets, broker = Sheets(), Broker(buy_fill="2")
    out, _ = run(sheets=sheets, broker=broker)
    assert out["filled_qty"] == 2 and broker.submissions[1][1] == 2 and broker.pos.get("KO", 0) == 0


def test_cancel_failure_is_unresolved_not_assumed_clean():
    sheets, broker = Sheets(), Broker(buy_fill="none", cancel_error=True)
    with pytest.raises(pt.Unresolved, match="cancel failed"):
        run(sheets=sheets, broker=broker)
    assert [s for s, *_ in broker.submissions] == ["buy"] and "complete" not in phases(sheets)


def test_order_that_never_reaches_a_final_state_is_unresolved():
    broker = Broker(buy_fill="none", never_terminal=True)
    with pytest.raises(pt.Unresolved, match="did not reach a final state"):
        run(broker=broker)


# ------------------------------------------------------------------ P3: submission timeouts and duplicates

def test_timeout_after_broker_accepted_is_recovered_by_client_order_id():  # P3
    sheets, broker = Sheets(), Broker(timeout_after_accept={"buy"})
    out, _ = run(sheets=sheets, broker=broker)
    assert out["filled_qty"] == 5 and len(broker.submissions) == 2 and broker.pos.get("KO", 0) == 0


def test_timeout_where_order_never_reached_broker_is_unresolved_with_guidance():
    broker = Broker(fail_before_accept={"buy"})
    with pytest.raises(pt.Unresolved, match="outcome unknown.*flatten"):
        run(broker=broker)
    assert broker.submissions == [] and broker.orders == {}


def test_duplicate_submission_is_rejected_by_the_broker_and_creates_no_second_order():  # item 17
    broker = Broker()
    cfg, deps, runs, clock = make(broker=broker)
    cid = "paper_test-abc-buy"
    first = broker.submit_limit_order("KO", 5, "buy", 94.0, cid)
    with pytest.raises(Exception) as e:
        broker.submit_limit_order("KO", 5, "buy", 94.0, cid)
    assert getattr(e.value.response, "status_code", None) == 422
    assert len(broker.orders) == 1 and broker.pos["KO"] == 5 and first["client_order_id"] == cid


def test_resubmitting_the_same_step_returns_the_original_order_not_a_new_one():
    from anchorline.paper_test import _submit
    from anchorline.lock import WorkerLock
    broker = Broker(timeout_after_accept={"buy"})
    cfg, deps, runs, clock = make(broker=broker)
    lock = pt._new_lock(deps, "h"); lock.acquire()
    a = _submit(deps, lock, "buy", 5, 94.0, "paper_test-z-buy")
    broker.timeout_after_accept = set()
    b = _submit(deps, lock, "buy", 5, 94.0, "paper_test-z-buy")  # broker 422 -> recovered by id
    assert a["id"] == b["id"] and len(broker.orders) == 1 and broker.pos["KO"] == 5


# ------------------------------------------------------------------ P5: real fills only

def test_missing_fill_price_is_never_estimated():  # P5
    sheets, broker = Sheets(), Broker(hide_fill_price=True)
    with pytest.raises(pt.Unresolved, match="no fill price"):
        run(sheets=sheets, broker=broker)
    assert sheets.tabs["Trades"] == []  # no invented 0.00 P&L row


def test_pnl_comes_from_actual_fill_prices():
    broker = Broker()
    seen = {"n": 0}

    def drift(side):
        if side == "sell":
            broker.price = 94.10
    broker.on_submit = drift
    out, _ = run(broker=broker)
    assert out["buy_price"] == 93.10 and out["sell_price"] == 94.10 and out["pnl"] == 5.0


@pytest.mark.parametrize("mode,word", [("mismatch", "mismatch"), ("empty", "unverified")])
def test_unverified_fills_never_produce_closed_rows_or_complete(mode, word):
    sheets = Sheets()
    with pytest.raises(pt.Unresolved, match=word):
        run(sheets=sheets, broker=Broker(activity_mode=mode))
    assert phases(sheets) == ["intent", "bought", "selling", "unresolved_reconciliation"]
    assert "complete" not in phases(sheets) and sheets.tabs["Trades"] == []      # nothing written before verification
    assert pt.unresolved_tests(sheets.tabs["Reports"]) != []                      # and it blocks the next test
    abort("previous paper test is unresolved", sheets=sheets, broker=Broker())


def test_flatten_reverifies_a_flat_unreconciled_test_and_completes_it_once_fills_are_confirmed():
    sheets, broker = Sheets(), Broker(activity_mode="empty")
    cfg, deps, runs, clock = make(sheets=sheets, broker=broker)
    with pytest.raises(pt.Unresolved):
        pt.run_round_trip(cfg, deps, runs, sim.WL)
    n_orders = len(broker.submissions)
    broker.activity_mode = "normal"          # Alpaca's activity feed catches up
    clock.advance(120)
    out = pt.flatten(cfg, deps, runs)
    assert out["fill_check"] == "verified" and len(broker.submissions) == n_orders   # no new order placed
    assert phases(sheets)[-1] == "complete" and [t["side"] for t in sheets.tabs["Trades"]] == ["buy", "sell"]
    assert pt.unresolved_tests(sheets.tabs["Reports"]) == []


def test_record_failure_is_unresolved_reconciliation_and_retry_does_not_duplicate_rows():
    class Flaky(Sheets):
        fail_sell = True
        def append(self, tab, row):
            if tab == "Trades" and row.get("side") == "sell" and self.fail_sell:
                raise RuntimeError("down")
            super().append(tab, row)
    sheets, broker = Flaky(), Broker()
    cfg, deps, runs, clock = make(sheets=sheets, broker=broker)
    with pytest.raises(pt.Unresolved, match="NOT marked complete"):
        pt.run_round_trip(cfg, deps, runs, sim.WL)
    assert phases(sheets)[-1] == "unresolved_reconciliation" and [t["side"] for t in sheets.tabs["Trades"]] == ["buy"]
    sheets.fail_sell = False
    clock.advance(120)
    pt.flatten(cfg, deps, runs)
    assert [t["side"] for t in sheets.tabs["Trades"]] == ["buy", "sell"] and phases(sheets)[-1] == "complete"


def test_unresolved_tests_recognises_every_non_final_phase():
    for ph in ("intent", "bought", "selling", "flattening", "sell_incomplete", "unresolved_reconciliation"):
        rows = [{"kind": "paper_test_state", "payload": json.dumps({"test_id": "t", "phase": ph})}]
        assert pt.unresolved_tests(rows) == ["t"], ph
    for ph in ("complete", "aborted_clean"):
        rows = [{"kind": "paper_test_state", "payload": json.dumps({"test_id": "t", "phase": ph})}]
        assert pt.unresolved_tests(rows) == [], ph


# ------------------------------------------------------------------ sell side: failed, pending, and "closed only when flat"

def test_failed_sell_leaves_trade_open_unresolved_and_flatten_recovers_it():
    sheets, broker = Sheets(), Broker(sell_fill="none")
    cfg, deps, runs, clock = make(sheets=sheets, broker=broker)
    with pytest.raises(pt.Unresolved, match="sell incomplete"):
        pt.run_round_trip(cfg, deps, runs, sim.WL)
    assert broker.pos["KO"] == 5 and sheets.tabs["Trades"] == [] and phases(sheets)[-1] == "sell_incomplete"
    broker.sell_fill = "full"
    clock.advance(120)
    out = pt.flatten(cfg, deps, runs)   # works from broker state; there is no Trades row at all
    assert out["filled_qty"] == 5 and broker.pos["KO"] == 0
    assert [s[3].rsplit("-", 2)[-2:] for s in broker.submissions if s[0] == "sell"] == [["sell", "1"], ["sell", "2"]]
    assert phases(sheets)[-1] == "complete" and [t["side"] for t in sheets.tabs["Trades"]] == ["buy", "sell"]


def test_trade_is_not_closed_while_alpaca_still_shows_a_position():
    sheets, broker = Sheets(), Broker(phantom=1)
    with pytest.raises(pt.Unresolved, match="not zero"):
        run(sheets=sheets, broker=broker)
    assert sheets.tabs["Trades"] == [] and "complete" not in phases(sheets)


def test_flatten_aborts_if_a_sell_is_already_pending():  # P2
    broker = Broker(start_pos={"KO": 5}, preexisting_open=[{"id": "p1", "symbol": "KO", "side": "sell", "status": "new",
                                                              "client_order_id": "paper_test-abc-sell-1", "filled_qty": "0"}])
    sheets = Sheets()
    sheets.append("Reports", {"ts": "2026-12-17T15:00:00Z", "kind": "paper_test_state",
                              "payload": json.dumps({"test_id": "abc", "phase": "selling"})})
    cfg, deps, runs, _ = make(sheets=sheets, broker=broker)
    with pytest.raises(pt.Abort, match="never stacks a second order"):
        pt.flatten(cfg, deps, runs)
    assert broker.submissions == []


def test_flatten_never_sells_shares_that_are_not_the_tests():
    broker = Broker(start_pos={"KO": 3})
    cfg, deps, runs, _ = make(broker=broker)
    with pytest.raises(pt.Abort, match="do not belong to a paper test"):
        pt.flatten(cfg, deps, runs)
    assert broker.submissions == []


def test_flatten_with_nothing_to_do_aborts():
    cfg, deps, runs, _ = make()
    with pytest.raises(pt.Abort, match="nothing to flatten"):
        pt.flatten(cfg, deps, runs)


def test_flatten_sells_only_the_tests_quantity_when_extra_shares_exist():
    sheets, broker = Sheets(), Broker(sell_fill="none")
    cfg, deps, runs, clock = make(sheets=sheets, broker=broker)
    with pytest.raises(pt.Unresolved):
        pt.run_round_trip(cfg, deps, runs, sim.WL)
    broker.pos["KO"] += 4   # four shares that are not the test's appear
    broker.sell_fill = "full"
    clock.advance(120)
    with pytest.raises(pt.Unresolved, match="not zero"):   # selling 5 leaves 4: never marked closed
        pt.flatten(cfg, deps, runs)
    assert broker.pos["KO"] == 4 and [s[1] for s in broker.submissions if s[0] == "sell"][-1] == 5
    assert phases(sheets)[-1] == "flattening" and sheets.tabs["Trades"] == []


def test_flatten_is_refused_when_chain_is_unknown():
    cfg, deps, _, _ = make()
    def boom():
        raise RuntimeError("github down")
    with pytest.raises(pt.Abort, match="cannot establish chain status"):
        pt.flatten(cfg, deps, boom)


def test_lock_lifetime_guard_stops_a_new_order_step_that_could_outlive_the_lock():
    sheets = Sheets()
    broker = Broker(on_submit=lambda side: None)
    cfg, deps, runs, clock = make(sheets=sheets, broker=broker)
    broker.on_submit = lambda side: clock.advance(300) if side == "buy" else None
    with pytest.raises(LockLost, match="refusing to start another order step"):
        pt.run_round_trip(cfg, deps, runs, sim.WL)
    assert [s for s, *_ in broker.submissions] == ["buy"]  # no second order started on an expiring lock


# ------------------------------------------------------------------ P4: Sheets write failures

def test_intent_write_failure_stops_before_any_order():  # P4
    sheets, broker = Sheets(fail_kinds={"intent"}), Broker()
    abort("could not persist the intent record", sheets=sheets, broker=broker)
    assert broker.submissions == []


def test_closing_trade_write_failure_is_unresolved_and_loud():  # P4
    sheets, broker = Sheets(fail_tabs={"Trades"}), Broker()
    with pytest.raises(pt.Unresolved, match="record write\\(s\\) failed.*result JSON"):  # fills verified, writes failed
        run(sheets=sheets, broker=broker)
    assert broker.pos.get("KO", 0) == 0   # the broker side still ended flat


def test_state_write_failure_after_buy_is_counted_and_fails_the_run():
    sheets, broker = Sheets(fail_kinds={"bought"}), Broker()
    with pytest.raises(pt.Unresolved, match="record write"):
        run(sheets=sheets, broker=broker)


def test_main_exits_nonzero_for_unresolved_and_zero_for_success(monkeypatch, capsys):
    monkeypatch.setattr(pt, "load_paper_config", lambda: make()[0])
    sheets, broker = Sheets(fail_tabs={"Trades"}), Broker()
    cfg, deps, runs, _ = make(sheets=sheets, broker=broker)
    monkeypatch.setattr(pt, "build_paper_deps", lambda c: deps)
    assert pt.main(["run", "--confirm", pt.CONFIRM_RUN], lambda: runs(), _env()) == 2
    assert "UNRESOLVED" in capsys.readouterr().err
    cfg, deps2, runs2, _ = make()
    monkeypatch.setattr(pt, "build_paper_deps", lambda c: deps2)
    assert pt.main(["run", "--confirm", pt.CONFIRM_RUN], lambda: runs2(), _env()) == 0


def test_main_aborts_with_exit_1_and_unexpected_errors_exit_2_with_the_cause(monkeypatch, capsys):
    assert pt.main(["run", "--confirm", "wrong"], lambda: [], _env()) == 1
    assert "confirmation text" in capsys.readouterr().err
    monkeypatch.setattr(pt, "load_paper_config", lambda: make()[0])
    cfg, deps, runs, _ = make(broker=Broker())
    monkeypatch.setattr(pt, "build_paper_deps", lambda c: deps)
    monkeypatch.setattr(pt, "run_round_trip", lambda *a, **k: (_ for _ in ()).throw(KeyError("boom-detail")))
    assert pt.main(["run", "--confirm", pt.CONFIRM_RUN], lambda: runs(), _env()) == 2
    err = capsys.readouterr().err
    assert "KeyError" in err and "boom-detail" in err and "run the flatten action" in err and "Traceback" in err


def test_main_refuses_unprotected_environment_before_touching_broker(monkeypatch, capsys):
    monkeypatch.setattr(pt, "load_paper_config", lambda: make()[0])
    monkeypatch.setattr(pt, "build_paper_deps", lambda c: (_ for _ in ()).throw(AssertionError("must not build deps")))
    assert pt.main(["run", "--confirm", pt.CONFIRM_RUN], lambda: [], _env(reviewers=False)) == 1
    assert "required reviewers" in capsys.readouterr().err


def test_non_paper_endpoint_is_refused_at_config_load():
    from anchorline.config import ConfigError, load_config
    with pytest.raises(ConfigError):
        load_config(dict(sim.ENV, ALPACA_BASE_URL="https://api.alpaca.markets"))
