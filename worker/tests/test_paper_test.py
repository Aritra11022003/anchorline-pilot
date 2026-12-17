"""Every safety gate and failure path of the controlled paper-order test. All fakes: no network, no orders."""
import json
from datetime import datetime, timezone

import pytest

from anchorline import lock as lockmod
from anchorline import main as app
from anchorline import paper_test as pt
from anchorline.config import ConfigError, load_config
from anchorline.news import NewsItem

ENV = {k: "x" for k in ("APPS_SCRIPT_URL", "APPS_SCRIPT_TOKEN", "ALPACA_KEY_ID", "ALPACA_SECRET_KEY",
                        "GEMINI_API_KEY", "GEMINI_MODEL", "MAIL_ADDRESS", "MAIL_APP_PASSWORD")}
ENV.update(ALPACA_BASE_URL="https://paper-api.alpaca.markets", REPORT_TO="squad_1@pg27.mesaschool.co",
           COMMAND_FROM="squad_1@pg27.mesaschool.co", DRY_RUN="0")
NOW = datetime(2026, 12, 17, 15, 15, tzinfo=timezone.utc)  # 10:15 ET, minute 15: inside the quiet window
URL = "https://www.sec.gov/Archives/ko-8k.htm"
WL = {"KO": "Coca-Cola", "AAPL": "Apple"}


class FakeSheets:
    def __init__(self, fail_read=False):
        self.tabs = {t: [] for t in ("Trades", "Decisions", "Sources", "Reports", "Costs")}
        self.fail_read = fail_read

    def append(self, tab, row):
        self.tabs[tab].append({k: str(v) for k, v in row.items()})

    def read(self, tab):
        if self.fail_read:
            raise RuntimeError("sheets down")
        return list(self.tabs[tab])


class FakeAlpaca:
    """Stateful paper broker. fill_ratio < 1 gives partial fills; sell_ratio controls sells; reject rejects buys."""
    base = "https://paper-api.alpaca.markets"

    def __init__(self, cash=100000.0, price=93.10, fill_ratio=1.0, sell_ratio=1.0, reject=False, held_extra=0,
                 account=None, is_open=True, positions=None):
        self.cash, self.price, self.fill_ratio, self.sell_ratio, self.reject = cash, price, fill_ratio, sell_ratio, reject
        self.pos = dict(positions or {})
        if held_extra:
            self.pos["KO"] = self.pos.get("KO", 0) + held_extra
        self.orders, self.cancelled, self.open_orders, self._is_open = [], [], [], is_open
        self.acct = account or {"status": "ACTIVE", "trading_blocked": False, "account_blocked": False,
                                "account_number": "PA3ABC", "cash": str(cash), "equity": str(cash)}

    def clock(self): return {"is_open": self._is_open}
    def account(self): return dict(self.acct, cash=str(self.cash), equity=str(self.cash))
    def positions(self): return [{"symbol": s, "qty": str(q), "market_value": str(q * self.price)} for s, q in self.pos.items() if q]
    def latest_prices(self, symbols): return {s: self.price for s in symbols}
    def cancel_order(self, oid): self.cancelled.append(oid)
    def _req(self, method, url, **kw):
        assert url.startswith(self.base) and method == "GET"
        return list(self.open_orders)

    def submit_market_order(self, symbol, qty, side, cid):
        self.orders.append((symbol, qty, side, cid))
        if side == "buy" and self.reject:
            return {"id": "o%d" % len(self.orders), "status": "rejected", "filled_qty": "0"}
        ratio = self.fill_ratio if side == "buy" else self.sell_ratio
        f = int(qty * ratio)
        status = "filled" if f == qty else ("partially_filled" if f else "new")
        if side == "buy":
            self.pos[symbol] = self.pos.get(symbol, 0) + f
        else:
            self.pos[symbol] = self.pos.get(symbol, 0) - f
        return {"id": "o%d" % len(self.orders), "status": status, "filled_qty": str(f),
                "filled_avg_price": str(self.price if side == "buy" else self.price + 1)}

    def wait_fill(self, order, **kw): return order


def make(sheets=None, alpaca=None, news=True, now=NOW, runs=()):
    sheets = sheets or FakeSheets()
    alpaca = alpaca or FakeAlpaca()
    item = NewsItem("KO", "8-K", URL, now, "sec_edgar_earnings", "earnings", "Item 2.02")
    deps = app.Deps(sheets=sheets, alpaca=alpaca, llm=lambda p: None,
                    news=lambda syms, n, on_err: [item] if news else [],
                    mail_fetch=lambda: [], mail_mark_seen=lambda u: None, mail_send=lambda *a, **k: None,
                    now=lambda: now, sleep=lambda s: None)
    return load_config(ENV), deps, (lambda: list(runs))


def run(**kw):
    cfg, deps, fetch = make(**kw)
    return deps, pt.run_round_trip(cfg, deps, fetch, WL)


def abort(match, **kw):
    cfg, deps, fetch = make(**kw)
    with pytest.raises(pt.Abort, match=match):
        pt.run_round_trip(cfg, deps, fetch, WL)
    return deps


@pytest.fixture(autouse=True)
def gate_env(monkeypatch):
    monkeypatch.setenv("ANCHORLINE_PAPER_TEST", "1")


# ------------------------------------------------------------------ happy path

def test_round_trip_buys_five_ko_sells_five_and_reconciles():
    deps, res = run()
    assert [(o[0], o[1], o[2]) for o in deps.alpaca.orders] == [("KO", 5, "buy"), ("KO", 5, "sell")]
    assert deps.alpaca.positions() == [] and res["filled_qty"] == 5
    buy, sell = deps.sheets.tabs["Trades"]
    assert buy["side"] == "buy" and buy["news_url"] == URL and buy["test"] == "paper_test" and buy["qty"] == "5"
    assert sell["side"] == "sell" and sell["exit_reason"] == "paper_test_manual" and sell["status"] == "closed"
    assert "not a model decision" in buy["reason"]
    assert any(r["kind"] == "paper_test" for r in deps.sheets.tabs["Reports"])
    assert app.open_trades(deps.sheets.tabs["Trades"]) == []  # production reconciliation sees no open trade


def test_lock_is_taken_and_released_around_the_round_trip():
    deps, _ = run()
    kinds = [r["kind"] for r in deps.sheets.tabs["Reports"] if r["kind"].startswith("lock_")]
    assert kinds == ["lock_acquire", "lock_release"]


def test_client_order_ids_are_unique_per_side_and_tagged():
    deps, _ = run()
    ids = [o[3] for o in deps.alpaca.orders]
    assert len(set(ids)) == 2 and all(i.startswith("paper_test-") for i in ids)


# ------------------------------------------------------------------ input gates

def test_wrong_confirmation_text_is_refused():
    with pytest.raises(pt.Abort, match="confirmation"):
        pt.check_inputs("run", "yes")
    with pytest.raises(pt.Abort, match="confirmation"):
        pt.check_inputs("flatten", pt.CONFIRM_RUN)


def test_only_ko_and_at_most_five_shares():
    with pytest.raises(pt.Abort, match="only KO"):
        pt.check_inputs("run", pt.CONFIRM_RUN, symbol="AAPL")
    for q in (0, 6, 100):
        with pytest.raises(pt.Abort, match="quantity"):
            pt.check_inputs("run", pt.CONFIRM_RUN, qty=q)
    pt.check_inputs("run", pt.CONFIRM_RUN)  # valid


def test_refuses_without_the_workflow_only_env_flag(monkeypatch):
    monkeypatch.delenv("ANCHORLINE_PAPER_TEST")
    with pytest.raises(pt.Abort, match="ANCHORLINE_PAPER_TEST"):
        pt.check_inputs("run", pt.CONFIRM_RUN)


def test_non_paper_endpoint_is_refused_at_config_load():
    with pytest.raises(ConfigError):
        load_config(dict(ENV, ALPACA_BASE_URL="https://api.alpaca.markets"))


def test_dry_run_flag_in_process_aborts_main(monkeypatch):
    for k, v in dict(ENV, DRY_RUN="1").items():
        monkeypatch.setenv(k, v)
    assert pt.main(["run", "--confirm", pt.CONFIRM_RUN]) == 1


def test_main_refuses_bad_confirmation_without_touching_anything(monkeypatch):
    for k, v in ENV.items():
        monkeypatch.setenv(k, v)
    assert pt.main(["run", "--confirm", "nope"]) == 1


def test_ko_not_on_watchlist_aborts():
    cfg, deps, fetch = make()
    with pytest.raises(pt.Abort, match="watchlist"):
        pt.run_round_trip(cfg, deps, fetch, {"AAPL": "Apple"})
    assert deps.alpaca.orders == []


# ------------------------------------------------------------------ timing and chain status

@pytest.mark.parametrize("minute", [0, 5, 8, 10, 11, 28, 29, 30, 35, 38, 41, 58])
def test_outside_quiet_window_aborts(minute):
    deps = abort("quiet window", now=NOW.replace(minute=minute))
    assert deps.alpaca.orders == []


@pytest.mark.parametrize("minute", [12, 20, 27, 42, 50, 57])
def test_inside_quiet_window_is_allowed(minute):
    deps, res = run(now=NOW.replace(minute=minute))
    assert res["filled_qty"] == 5


def test_github_unreachable_aborts():
    cfg, deps, _ = make()
    def boom(): raise ConnectionError("x")
    with pytest.raises(pt.Abort, match="cannot establish chain status"):
        pt.run_round_trip(cfg, deps, boom, WL)
    assert deps.alpaca.orders == []


def test_malformed_github_response_aborts():
    cfg, deps, _ = make()
    with pytest.raises(pt.Abort, match="unknown"):
        pt.run_round_trip(cfg, deps, lambda: {"message": "rate limited"}, WL)


def test_two_active_trade_runs_is_ambiguous_and_aborts():
    deps = abort("ambiguous", runs=[{"id": 1}, {"id": 2}])
    assert deps.alpaca.orders == []


def test_active_chain_without_recent_lock_evidence_aborts():
    deps = abort("honours the lock", runs=[{"id": 1}])
    assert deps.alpaca.orders == []


def test_active_chain_with_recent_lock_evidence_is_allowed():
    sheets = FakeSheets()
    sheets.append("Reports", {"ts": "2026-12-17T14:37:05Z", "kind": "lock_acquire", "run_id": "trade-abc",
                              "payload": json.dumps({"holder": "trade-abc", "ttl": 900})})
    sheets.append("Reports", {"ts": "2026-12-17T14:41:00Z", "kind": "lock_release", "run_id": "trade-abc",
                              "payload": json.dumps({"holder": "trade-abc"})})
    deps, res = run(sheets=sheets, runs=[{"id": 1}])
    assert res["filled_qty"] == 5


def test_no_active_chain_is_allowed():
    deps, res = run(runs=[])
    assert res["filled_qty"] == 5


# ------------------------------------------------------------------ mutual exclusion

def test_worker_pass_holding_the_lock_blocks_the_test():
    sheets = FakeSheets()
    sheets.append("Reports", {"ts": "2026-12-17T15:14:00Z", "kind": "lock_acquire", "run_id": "trade-x",
                              "payload": json.dumps({"holder": "trade-x", "ttl": 900})})
    deps = abort("worker lock held", sheets=sheets)
    assert deps.alpaca.orders == []
    assert [r["kind"] for r in sheets.tabs["Reports"]].count("lock_release") == 1  # withdrew its own request


def test_expired_stale_lock_does_not_block():
    sheets = FakeSheets()
    sheets.append("Reports", {"ts": "2026-12-17T14:00:00Z", "kind": "lock_acquire", "run_id": "trade-x",
                              "payload": json.dumps({"holder": "trade-x", "ttl": 900})})
    deps, res = run(sheets=sheets)
    assert res["filled_qty"] == 5


def test_sheets_unavailable_aborts_fail_closed():
    deps = abort("Sheets unavailable", sheets=FakeSheets(fail_read=True))
    assert deps.alpaca.orders == []


def test_lock_released_even_when_the_round_trip_fails():
    cfg, deps, fetch = make(alpaca=FakeAlpaca(reject=True))
    with pytest.raises(pt.Abort):
        pt.run_round_trip(cfg, deps, fetch, WL)
    kinds = [r["kind"] for r in deps.sheets.tabs["Reports"] if r["kind"].startswith("lock_")]
    assert kinds == ["lock_acquire", "lock_release"]


def test_simultaneous_acquirers_agree_on_one_winner():
    sheets = FakeSheets()
    a = lockmod.WorkerLock(sheets, lambda: NOW, "a")
    b = lockmod.WorkerLock(sheets, lambda: NOW, "b")
    sheets.append("Reports", a._row(lockmod.KIND_ACQUIRE, "a"))  # both append before either reads
    sheets.append("Reports", b._row(lockmod.KIND_ACQUIRE, "b"))
    assert lockmod.active_holders(sheets.read("Reports"), NOW) == ["a", "b"]
    sa, sb = a.acquire(), b.acquire()
    assert [sa[0], sb[0]] == [lockmod.ACQUIRED, lockmod.HELD] and sb[1] == "a"
    a.release()
    assert b.acquire()[0] == lockmod.ACQUIRED


# ------------------------------------------------------------------ account / environment gates

@pytest.mark.parametrize("acct,match", [
    ({"status": "ACCOUNT_UPDATED"}, "not active"),
    ({"status": "ACTIVE", "trading_blocked": True}, "not active"),
    ({"status": "ACTIVE", "trading_blocked": False, "account_number": "123456"}, "paper account"),
])
def test_account_gates(acct, match):
    base = {"account_blocked": False, "account_number": "PA1", "trading_blocked": False}
    deps = abort(match, alpaca=FakeAlpaca(account=dict(base, **acct)))
    assert deps.alpaca.orders == []


def test_market_closed_aborts():
    deps = abort("closed", alpaca=FakeAlpaca(is_open=False))
    assert deps.alpaca.orders == []


def test_existing_ko_position_aborts():
    deps = abort("existing KO position", alpaca=FakeAlpaca(held_extra=3))
    assert deps.alpaca.orders == []


def test_open_broker_orders_abort():
    al = FakeAlpaca(); al.open_orders = [{"id": "z"}]
    deps = abort("open orders", alpaca=al)
    assert deps.alpaca.orders == []


def test_open_ko_trade_in_sheet_aborts():
    sheets = FakeSheets()
    sheets.append("Trades", {"trade_id": "t1", "symbol": "KO", "side": "buy", "qty": "5", "date_et": "2026-12-16"})
    deps = abort("open KO trade", sheets=sheets)
    assert deps.alpaca.orders == []


def test_pause_is_respected():
    sheets = FakeSheets()
    sheets.append("Reports", {"ts": "2026-12-17T10:00:00Z", "kind": "setting", "run_id": "r",
                              "payload": json.dumps({"paused": True, "max_entries_per_day": 4,
                                                     "confidence_threshold": 0.6, "report_hour_utc": 14,
                                                     "watchlist_subset": None})})
    deps = abort("paused", sheets=sheets)
    assert deps.alpaca.orders == []


def test_no_real_filing_link_aborts_and_none_is_invented():
    deps = abort("no real KO filing link", news=False)
    assert deps.alpaca.orders == [] and deps.sheets.tabs["Trades"] == []


def test_guardrail_still_applies_low_cash_blocks_the_test():
    deps = abort("guardrail rejected", alpaca=FakeAlpaca(cash=20100.0))
    assert deps.alpaca.orders == []


def test_notional_cap_blocks_expensive_symbol_price():
    deps = abort("test cap", alpaca=FakeAlpaca(price=130.0))  # 5 x 130 = 650 > 600
    assert deps.alpaca.orders == []


# ------------------------------------------------------------------ failure scenarios

def test_rejected_buy_opens_nothing_and_never_sells():
    cfg, deps, fetch = make(alpaca=FakeAlpaca(reject=True))
    with pytest.raises(pt.Abort, match="buy not filled"):
        pt.run_round_trip(cfg, deps, fetch, WL)
    assert [o[2] for o in deps.alpaca.orders] == ["buy"] and deps.sheets.tabs["Trades"] == []


def test_partial_fill_sells_only_the_filled_quantity():
    deps, res = run(alpaca=FakeAlpaca(fill_ratio=0.6))  # 3 of 5
    assert [(o[1], o[2]) for o in deps.alpaca.orders] == [(5, "buy"), (3, "sell")]
    assert res["filled_qty"] == 3 and deps.alpaca.positions() == []
    assert deps.alpaca.cancelled == ["o1"]  # unfilled remainder of the buy was cancelled


def test_zero_fill_buy_is_cancelled_and_recorded_nowhere():
    cfg, deps, fetch = make(alpaca=FakeAlpaca(fill_ratio=0.0))
    with pytest.raises(pt.Abort):
        pt.run_round_trip(cfg, deps, fetch, WL)
    assert [o[2] for o in deps.alpaca.orders] == ["buy"] and deps.sheets.tabs["Trades"] == []


def test_broker_holding_more_than_filled_sells_only_the_filled_quantity():
    class Extra(FakeAlpaca):
        def positions(self):  # the broker reports 4 more shares than the test bought
            qty = self.pos.get("KO", 0) + (4 if self.orders else 0)
            return [{"symbol": "KO", "qty": str(qty), "market_value": "0"}] if qty > 0 else []
    cfg, deps, fetch = make(alpaca=Extra())
    with pytest.raises(pt.Abort):  # leftover 4 shares remain, so reconciliation must fail loudly
        pt.run_round_trip(cfg, deps, fetch, WL)
    sells = [o for o in deps.alpaca.orders if o[2] == "sell"]
    assert sells and all(o[1] <= 5 for o in sells) and sum(o[1] for o in sells) == 5


def test_incomplete_sell_leaves_row_open_and_aborts():
    cfg, deps, fetch = make(alpaca=FakeAlpaca(sell_ratio=0.4))  # 2 of 5 sold
    with pytest.raises(pt.Abort, match="flatten"):
        pt.run_round_trip(cfg, deps, fetch, WL)
    assert [t["side"] for t in deps.sheets.tabs["Trades"]] == ["buy"]  # no closing row
    assert deps.alpaca.pos["KO"] == 3


def test_flatten_sells_only_what_remains_and_never_more_than_recorded():
    sheets, al = FakeSheets(), FakeAlpaca(sell_ratio=0.4)
    cfg, deps, fetch = make(sheets=sheets, alpaca=al)
    with pytest.raises(pt.Abort):
        pt.run_round_trip(cfg, deps, fetch, WL)
    al.sell_ratio = 1.0
    out = pt.flatten(cfg, deps, fetch)
    assert out["flattened_qty"] == 3 and al.pos["KO"] == 0
    assert app.open_trades(sheets.tabs["Trades"]) == []
    assert sheets.tabs["Trades"][-1]["exit_reason"] == "paper_test_flatten"


def test_flatten_with_extra_unrelated_shares_sells_only_the_recorded_quantity():
    sheets, al = FakeSheets(), FakeAlpaca()
    sheets.append("Trades", {"trade_id": "t9", "symbol": "KO", "side": "buy", "qty": "5", "price": "93",
                             "test": "paper_test", "date_et": "2026-12-17"})
    al.pos["KO"] = 12  # someone else's shares
    cfg, deps, fetch = make(sheets=sheets, alpaca=al)
    out = pt.flatten(cfg, deps, fetch)
    assert out["flattened_qty"] == 5 and al.pos["KO"] == 7
    assert [o[1] for o in al.orders if o[2] == "sell"] == [5]


def test_flatten_aborts_when_nothing_is_open_or_when_trade_is_not_a_test():
    cfg, deps, fetch = make()
    with pytest.raises(pt.Abort, match="exactly one open"):
        pt.flatten(cfg, deps, fetch)
    deps.sheets.append("Trades", {"trade_id": "p1", "symbol": "KO", "side": "buy", "qty": "5", "date_et": "2026-12-17"})
    deps.alpaca.pos["KO"] = 5
    with pytest.raises(pt.Abort, match="exactly one open"):  # a production trade is never touched
        pt.flatten(cfg, deps, fetch)
    assert deps.alpaca.orders == []


def test_flatten_aborts_when_no_shares_at_broker():
    sheets = FakeSheets()
    sheets.append("Trades", {"trade_id": "t9", "symbol": "KO", "side": "buy", "qty": "5", "price": "93",
                             "test": "paper_test", "date_et": "2026-12-17"})
    cfg, deps, fetch = make(sheets=sheets)
    with pytest.raises(pt.Abort, match="no KO shares"):
        pt.flatten(cfg, deps, fetch)
    assert deps.alpaca.orders == []


def test_sell_helper_refuses_out_of_range_quantity():
    cfg, deps, _ = make()
    from anchorline.util import RunLog
    log = RunLog(deps.sheets, "x", [])
    for q in (0, 6, 50):
        with pytest.raises(pt.Abort):
            pt._sell(deps, log, "t", q, "1")
    assert deps.alpaca.orders == []


def test_duplicate_client_order_id_cannot_double_buy():
    """A retry reuses the same client_order_id; Alpaca rejects the duplicate (the client then fetches the original)."""
    deps, _ = run()
    buy_ids = [o[3] for o in deps.alpaca.orders if o[2] == "buy"]
    assert len(buy_ids) == len(set(buy_ids)) == 1  # one deterministic id per test_id, submitted once


# ------------------------------------------------------------------ production worker honours the lock

import tests.test_run as tr  # noqa: E402  (reuse the production fakes)


def _prod(alpaca=None, sheets=None):
    cfg = load_config(dict(tr.ENV, DRY_RUN="1"))
    sheets = sheets or tr.FakeSheets()
    deps, sent = tr.make_deps(sheets, alpaca or tr.FakeAlpaca(), tr.BUY)
    return cfg, deps, sheets


def test_production_pass_takes_and_releases_the_lock_in_market_hours():
    cfg, deps, sheets = _prod()
    app.run_trade(cfg, deps)
    kinds = [r["kind"] for r in sheets.tabs["Reports"] if r["kind"].startswith("lock_")]
    assert kinds == ["lock_acquire", "lock_release"]


def test_production_pass_skips_when_the_test_holds_the_lock():
    sheets = tr.FakeSheets()
    sheets.append("Reports", {"ts": "2026-12-15T14:59:00Z", "kind": "lock_acquire", "run_id": "paper-test-1",
                              "payload": json.dumps({"holder": "paper-test-1", "ttl": 900})})
    cfg, deps, _ = _prod(sheets=sheets)
    alpaca = deps.alpaca
    assert app.run_trade(cfg, deps) == 0
    assert alpaca.orders == [] and sheets.tabs["Decisions"] == []  # no state read, no decisions, no orders


def test_production_pass_skips_when_lock_state_is_unknown():
    class DownSheets(tr.FakeSheets):
        def read(self, tab):
            raise RuntimeError("down")
    cfg, deps, sheets = _prod(sheets=DownSheets())
    assert app.run_trade(cfg, deps) == 0 and deps.alpaca.orders == []


def test_market_closed_pass_does_not_touch_the_lock():
    cfg, deps, sheets = _prod(alpaca=tr.FakeAlpaca(is_open=False))
    app.run_trade(cfg, deps)
    assert not [r for r in sheets.tabs["Reports"] if r["kind"].startswith("lock_")]
