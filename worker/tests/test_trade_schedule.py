"""Scheduled trade execution: timing, concurrency, overlap and missed-run handling (all fakes, no orders)."""
import json
import re
from pathlib import Path

from anchorline import main as app
from anchorline.config import load_config
from tests.test_run import BUY, ENV, FakeAlpaca, FakeSheets, make_deps

WF = (Path(__file__).resolve().parents[2] / ".github" / "workflows" / "trade.yml").read_text()


def run_pass(env=None, reports=(), alpaca=None, sheets=None):
    cfg = load_config(dict(ENV, DRY_RUN="1", **(env or {})))
    sheets = sheets or FakeSheets()
    for r in reports:
        sheets.append("Reports", r)
    alpaca = alpaca or FakeAlpaca()
    deps, _ = make_deps(sheets, alpaca, BUY)
    app.run_trade(cfg, deps)
    return sheets, alpaca


def ran(sheets):
    return any(r["kind"] == "snapshot" for r in sheets.tabs["Reports"] if r.get("run_id") and not r["kind"].startswith("lock"))


def run_row(ts):
    return {"ts": ts, "kind": "run", "run_id": "prev", "message": "run complete (DRY_RUN)", "payload": "{}"}


# ---- workflow file

def test_cron_expression_is_unchanged_market_hours():
    assert 'cron: "7,37 13-21 * * 1-5"' in WF


def test_scheduled_runs_have_their_own_concurrency_group_chain_and_manual_keep_theirs():
    m = re.search(r"group: (\$\{\{.*\}\})", WF)
    expr = m.group(1)
    assert "'anchorline-trade-scheduled'" in expr and "github.event_name == 'schedule'" in expr
    assert expr.count("'anchorline-trade'") == 1  # chain + manual dispatch keep the original group name
    assert "cancel-in-progress: false" in WF


def test_scheduled_runs_set_a_min_gap_and_chain_runs_do_not():
    assert "TRADE_MIN_GAP_S: ${{ github.event_name == 'schedule' && '720' || '0' }}" in WF


def test_chain_handover_step_and_loop_are_untouched():
    assert "gh workflow run trade.yml" in WF and "-f chain=true" in WF
    assert "STOP=$(( $(date +%s) + 6600 ))" in WF and "timeout 840 python -m anchorline.main trade" in WF
    assert "if: ${{ !cancelled() && inputs.chain == true }}" in WF


def test_run_name_shows_the_trigger():
    assert "run-name: trade (${{ github.event_name }}" in WF


# ---- min gap (a slot the chain already covered is not run twice)

def test_scheduled_pass_right_after_a_chain_pass_is_skipped():
    sheets, alpaca = run_pass({"TRADE_MIN_GAP_S": "720"}, [run_row("2026-12-15T14:55:00Z")])  # 5 min before "now"
    assert not ran(sheets) and alpaca.orders == [] and sheets.tabs["Decisions"] == []


def test_scheduled_pass_after_a_real_gap_runs():
    sheets, _ = run_pass({"TRADE_MIN_GAP_S": "720"}, [run_row("2026-12-15T14:30:00Z")])  # 30 min
    assert ran(sheets) and sheets.tabs["Decisions"]


def test_scheduled_pass_with_no_history_runs():
    sheets, _ = run_pass({"TRADE_MIN_GAP_S": "720"})
    assert ran(sheets)


def test_chain_and_manual_passes_are_not_gap_limited():
    sheets, _ = run_pass({}, [run_row("2026-12-15T14:59:00Z")])  # TRADE_MIN_GAP_S unset: 0
    assert ran(sheets)


def test_gap_setting_is_parsed_defensively():
    assert load_config(dict(ENV, TRADE_MIN_GAP_S="720")).min_gap_s == 720
    assert load_config(dict(ENV, TRADE_MIN_GAP_S="-5")).min_gap_s == 0
    assert load_config(ENV).min_gap_s == 0


# ---- missed-run handling

def test_missed_passes_are_recorded_as_a_warning():
    sheets, _ = run_pass({}, [run_row("2026-12-15T13:30:00Z")])  # 90 min gap on the same ET day
    [w] = [r for r in sheets.tabs["Reports"] if r["kind"] == "warn" and "missed" in r["message"]]
    assert "90 minutes" in w["message"] and json.loads(w["payload"])["minutes_since_last_run"] == 90
    assert ran(sheets)  # it still runs


def test_normal_cadence_and_first_pass_of_the_day_do_not_warn():
    for last in ("2026-12-15T14:30:00Z", "2026-12-14T20:30:00Z", None):
        sheets, _ = run_pass({}, [run_row(last)] if last else [])
        assert not [r for r in sheets.tabs["Reports"] if "missed" in r.get("message", "")], last


# ---- overlap protection (the lock replaces the shared concurrency group)

def hold(sheets, holder):
    sheets.append("Reports", {"ts": "2026-12-15T14:59:30Z", "kind": "lock_acquire", "run_id": holder,
                              "payload": json.dumps({"holder": holder, "ttl": 900})})


def test_scheduled_pass_does_not_overlap_a_chain_pass_that_holds_the_lock():
    sheets = FakeSheets()
    hold(sheets, "trade-chainpass")
    sheets, alpaca = run_pass({"TRADE_MIN_GAP_S": "720"}, sheets=sheets)
    assert not ran(sheets) and alpaca.orders == [] and sheets.tabs["Decisions"] == []


def test_after_the_chain_pass_releases_the_scheduled_pass_can_run():
    sheets = FakeSheets()
    hold(sheets, "trade-chainpass")
    sheets.append("Reports", {"ts": "2026-12-15T14:59:50Z", "kind": "lock_release", "run_id": "trade-chainpass",
                              "payload": json.dumps({"holder": "trade-chainpass"})})
    sheets, _ = run_pass({"TRADE_MIN_GAP_S": "720"}, sheets=sheets)
    assert ran(sheets)


def test_back_to_back_passes_run_once_in_live_paper_mode_with_the_gap():
    """Two triggers for the same slot place at most one order (live-paper fake, DRY_RUN off)."""
    cfg = load_config(dict(ENV, TRADE_MIN_GAP_S="720"))
    sheets, alpaca = FakeSheets(), FakeAlpaca()
    deps, _ = make_deps(sheets, alpaca, BUY)
    app.run_trade(cfg, deps)
    app.run_trade(cfg, deps)
    assert len(alpaca.orders) == 1
