"""The scheduled daily report must actually reach the sending path (run 49905936222 succeeded without sending)."""
import re
from datetime import date, datetime, timezone
from pathlib import Path

from anchorline import commands
from anchorline import main as app
from anchorline.config import load_config
from tests.test_run import BUY, ENV, FakeAlpaca, FakeSheets, make_deps

WF = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "report.yml"


def at(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=timezone.utc)


def deps_at(when, sessions=None):
    sheets, alpaca = FakeSheets(), FakeAlpaca()
    if sessions is not None:
        alpaca.sessions = lambda start, end: sessions
    deps, sent = make_deps(sheets, alpaca, BUY)
    deps.now = lambda: when
    return deps, sent, sheets


WINTER = [date(2026, 12, d) for d in range(14, 19)]  # Mon-Fri; Wed 16 Dec is a session
SUMMER = [date(2026, 7, d) for d in range(13, 18)]   # Mon-Fri; EDT, market closes 20:00 UTC


def test_scheduled_invocation_without_force_reaches_the_sending_path_after_the_close():
    """The exact failing case: scheduled run, no --force, 21:11 UTC on a session day."""
    cfg = load_config(ENV)
    deps, sent, sheets = deps_at(at(2026, 12, 16, 21, 11), WINTER)
    assert app.run_report(cfg, deps, force=False) == 0
    assert len(sent) == 1 and sent[0][0] == "squad_1@pg27.mesaschool.co"
    assert "2026-12-16" in sent[0][1]  # today's session, not yesterday's
    [daily] = [r for r in sheets.tabs["Reports"] if r["kind"] == "daily"]
    assert "2026-12-16" in daily["payload"]


def test_main_entry_point_for_scheduled_run_sends(monkeypatch):
    """`python -m anchorline.main report` (what report.yml runs on schedule) with no --force."""
    cfg = load_config(ENV)
    deps, sent, _ = deps_at(at(2026, 12, 16, 21, 11), WINTER)
    monkeypatch.setattr(app, "load_config", lambda: cfg)
    monkeypatch.setattr(app, "build_deps", lambda c: deps)
    assert app.main(["report"]) == 0
    assert len(sent) == 1


def test_delayed_cron_still_sends_late_in_the_evening():
    cfg = load_config(ENV)
    deps, sent, _ = deps_at(at(2026, 12, 16, 23, 50), WINTER)  # slot delayed by 30+ minutes
    app.run_report(cfg, deps)
    assert len(sent) == 1


def test_report_is_sent_once_across_repeated_scheduled_runs():
    cfg = load_config(ENV)
    deps, sent, _ = deps_at(at(2026, 12, 16, 21, 11), WINTER)
    app.run_report(cfg, deps)
    deps.now = lambda: at(2026, 12, 16, 22, 17)
    app.run_report(cfg, deps)
    deps.now = lambda: at(2026, 12, 16, 23, 17)
    app.run_report(cfg, deps)
    assert len(sent) == 1


def test_morning_catch_up_sends_a_missed_evening_report_at_any_hour():
    cfg = load_config(ENV)
    deps, sent, _ = deps_at(at(2026, 12, 17, 13, 17), WINTER)  # Thursday morning; Wednesday's was missed
    app.run_report(cfg, deps)
    assert len(sent) == 1 and "2026-12-16" in sent[0][1]
    app.run_report(cfg, deps)  # the same slot again: nothing more
    assert len(sent) == 1


def test_before_the_configured_hour_today_waits_then_sends():
    cfg = load_config(ENV)
    deps, sent, _ = deps_at(at(2026, 7, 15, 20, 30), SUMMER)  # EDT: 16:30 ET, closed, but 20:30 UTC < 21
    app.run_report(cfg, deps)
    assert sent == []
    deps.now = lambda: at(2026, 7, 15, 21, 17)
    app.run_report(cfg, deps)
    assert len(sent) == 1 and "2026-07-15" in sent[0][1]


def test_before_the_close_only_a_previous_sessions_unsent_report_is_eligible():
    cfg = load_config(ENV)
    deps, sent, _ = deps_at(at(2026, 12, 16, 15, 0), WINTER)  # 10:00 ET Wednesday
    app.run_report(cfg, deps)
    assert len(sent) == 1 and "2026-12-15" in sent[0][1]  # never a report for a session still in progress


def test_force_still_sends_immediately():
    cfg = load_config(ENV)
    deps, sent, _ = deps_at(at(2026, 12, 16, 15, 0), WINTER)
    app.run_report(cfg, deps, force=True)
    assert len(sent) == 1


def test_smtp_failure_writes_no_daily_row_so_the_next_slot_retries():
    cfg = load_config(ENV)
    deps, sent, sheets = deps_at(at(2026, 12, 16, 21, 11), WINTER)
    deps.mail_send = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("smtp down"))
    app.run_report(cfg, deps)
    assert not [r for r in sheets.tabs["Reports"] if r["kind"] == "daily"]
    deps.mail_send = lambda *a, **k: sent.append(a)
    deps.now = lambda: at(2026, 12, 16, 22, 17)
    app.run_report(cfg, deps)
    assert len(sent) == 1


def test_report_time_setting_range_covers_the_post_market_window():
    assert commands.DEFAULT_SETTINGS["report_hour_utc"] == 21
    assert commands._report_hour("5:00 am IST") == 23  # 23:30 UTC
    assert commands._report_hour("8:00 pm IST") == 14
    for bad in ("3:00 pm IST", "10:00 UTC"):
        try:
            commands._report_hour(bad)
            assert False, bad
        except ValueError:
            pass


# ---- workflow file: every cron slot is consistent with the code's window

def _crons():
    return re.findall(r'cron:\s*"([^"]+)"', WF.read_text())


def test_report_workflow_has_evening_slots_and_a_morning_catch_up():
    crons = _crons()
    assert "17 21-23 * * 1-5" in crons and "17 13 * * 2-6" in crons
    evening = [c for c in crons if c.startswith("17 21-")][0]
    hours = evening.split()[1]
    lo, hi = [int(x) for x in hours.split("-")]
    assert lo >= commands.DEFAULT_SETTINGS["report_hour_utc"]  # a slot at the default hour or later exists
    assert not any(re.match(r"\d+ 1[2-9]|\d+ 20", c) for c in crons if c != "17 13 * * 2-6")  # no more dead 12-20 slots


def test_scheduled_step_never_passes_force():
    text = WF.read_text()
    assert "python -m anchorline.main report ${{ inputs.force && '--force' || '' }}" in text
    assert "workflow_dispatch" in text and "schedule" in text
