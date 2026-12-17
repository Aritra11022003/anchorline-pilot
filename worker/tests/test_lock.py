"""Worker lock, chain detection and the production pass's use of them: malformed rows, stale reads, crashed workers,
real concurrent acquisition, GitHub pagination, and chain-owned lock evidence."""
import json
import threading
from datetime import datetime, timedelta, timezone

import pytest

from anchorline import lock as L
from anchorline import main as app
from anchorline import paper_test as pt
from anchorline.config import load_config
from tests import sim
import tests.test_run as tr

T0 = datetime(2026, 12, 17, 15, 0, tzinfo=timezone.utc)


def row(kind, holder, t=T0, ttl=900, **extra):
    return {"ts": t.strftime("%Y-%m-%dT%H:%M:%SZ"), "kind": kind, "run_id": holder,
            "payload": json.dumps(dict({"holder": holder, "ttl": ttl}, **extra))}


class Clock:
    def __init__(self, t=T0): self.t = t
    def now(self): return self.t
    def sleep(self, s): self.t += timedelta(seconds=s)


def lock(sheets, holder, clock=None, ttl=900, **kw):
    clock = clock or Clock()
    return L.WorkerLock(sheets, clock.now, holder, ttl=ttl, sleep=clock.sleep, **kw)


# ------------------------------------------------------------------ basic protocol

def test_first_acquirer_wins_second_is_held_and_withdraws():
    sh, c = sim.Sheets(), Clock()
    a, b = lock(sh, "A", c), lock(sh, "B", c)
    assert a.acquire() == (L.ACQUIRED, None)
    assert b.acquire() == (L.HELD, "A")
    assert L.active_holders(sh.read("Reports"), c.now()) == ["A"]
    a.release()
    assert L.active_holders(sh.read("Reports"), c.now()) == []
    assert lock(sh, "C", c).acquire()[0] == L.ACQUIRED


def test_withdrawn_holder_can_ask_again():
    sh, c = sim.Sheets(), Clock()
    a = lock(sh, "A", c); a.acquire()
    b = lock(sh, "B", c); assert b.acquire()[0] == L.HELD
    a.release()
    assert b.acquire()[0] == L.ACQUIRED


def test_crashed_worker_blocks_until_ttl_then_is_ignored():  # crash: never releases
    sh, c = sim.Sheets(), Clock()
    lock(sh, "crashed", c).acquire()
    c.sleep(899)
    assert lock(sh, "B", c).acquire()[0] == L.HELD
    c.sleep(3)  # 902 s after the crashed holder's row
    assert lock(sh, "C", c).acquire()[0] == L.ACQUIRED


def test_sheets_down_on_append_or_read_is_unknown():
    assert lock(sim.Sheets(fail_kinds={"lock_acquire"}), "A").acquire()[0] == L.UNKNOWN
    assert lock(sim.Sheets(fail_read=True), "A").acquire()[0] == L.UNKNOWN


def test_stale_read_that_hides_our_own_row_is_unknown_never_acquired():
    class Stale(sim.Sheets):
        def read(self, tab):
            return [r for r in super().read(tab) if r["run_id"] != "A"]
    assert lock(Stale(), "A").acquire()[0] == L.UNKNOWN


def test_stale_read_cannot_produce_two_owners():
    """A's read is a snapshot taken before B appended; B's read is current. Only A may own it."""
    sh, c = sim.Sheets(), Clock()
    a, b = lock(sh, "A", c), lock(sh, "B", c)
    real_read = sh.read
    snap = {}
    def a_read(tab):
        snap.setdefault("rows", real_read(tab))   # frozen at A's first read
        return snap["rows"]
    sh.read = a_read
    assert a.acquire()[0] == L.ACQUIRED
    sh.read = real_read
    assert b.acquire() == (L.HELD, "A")


def test_real_threads_racing_for_the_lock_yield_exactly_one_owner():
    for _ in range(20):
        sh, results, barrier = sim.Sheets(), {}, threading.Barrier(6)
        def go(name):
            lk = L.WorkerLock(sh, lambda: T0, name, sleep=lambda s: None)
            barrier.wait()
            results[name] = lk.acquire()[0]
        ts = [threading.Thread(target=go, args=("h%d" % i,)) for i in range(6)]
        [t.start() for t in ts]; [t.join() for t in ts]
        assert sorted(results.values()).count(L.ACQUIRED) == 1, results
        assert L.ACQUIRED in results.values()


def test_require_time_enforces_remaining_lifetime():
    sh, c = sim.Sheets(), Clock()
    lk = lock(sh, "A", c, ttl=420); lk.acquire()
    lk.require_time(150)
    c.sleep(300)
    with pytest.raises(L.LockLost):
        lk.require_time(150)
    assert lk.remaining() == 120
    assert lock(sh, "B", c).remaining() == 0.0   # a lock we do not own has no life


# ------------------------------------------------------------------ P6 / P7 / P13: malformed rows fail closed

@pytest.mark.parametrize("bad", [
    {"ts": "2026-12-17T14:59:30.123Z", "kind": "lock_acquire", "payload": json.dumps({"holder": "X", "ttl": 900})},  # ms timestamp
    {"ts": "garbage", "kind": "lock_acquire", "payload": json.dumps({"holder": "X", "ttl": 900})},
    {"ts": "2026-12-17T14:59:30Z", "kind": "lock_acquire", "payload": "{not json"},
    {"ts": "2026-12-17T14:59:30Z", "kind": "lock_acquire", "payload": json.dumps({"ttl": 900})},       # no holder
    {"ts": "2026-12-17T14:59:30Z", "kind": "lock_acquire", "payload": json.dumps({"holder": "X", "ttl": "soon"})},
    {"ts": "2026-12-17T14:59:30Z", "kind": "lock_release", "payload": ""},
    {"ts": "2026-12-17T14:59:30.5Z", "kind": "lock_release", "payload": json.dumps({"holder": "A", "ttl": 900})},  # ms ts
    {"ts": "", "kind": "lock_release", "payload": json.dumps({"holder": "A", "ttl": 900})},
])
def test_malformed_recent_lock_row_makes_the_state_unknown(bad):  # P6
    sh = sim.Sheets()
    sh.tabs["Reports"].append(bad)
    status, why = lock(sh, "A").acquire()
    assert status == L.UNKNOWN and "unparseable" in why


def test_ancient_malformed_row_does_not_block_for_ever():
    sh = sim.Sheets()
    sh.tabs["Reports"].append({"ts": "junk", "kind": "lock_acquire", "payload": "{"})
    for i in range(L.MALFORMED_TAIL_ROWS + 5):
        sh.tabs["Reports"].append({"ts": "2026-12-10T10:00:00Z", "kind": "run", "payload": "{}"})
    assert lock(sh, "A").acquire()[0] == L.ACQUIRED


def test_ttl_boundary_is_exact():  # P7
    rows = [row("lock_acquire", "X", T0)]
    assert L.active_holders(rows, T0 + timedelta(seconds=899)) == ["X"]
    assert L.active_holders(rows, T0 + timedelta(seconds=901)) == []


def test_a_release_only_cancels_that_holders_earlier_rows():
    rows = [row("lock_acquire", "A"), row("lock_acquire", "B"), row("lock_release", "A")]
    assert L.active_holders(rows, T0) == ["B"]


def test_forged_release_limit_is_documented_not_claimed_solved():  # P13
    # Anyone who can append to the Sheet can forge a release naming a holder; the lock is mutual exclusion between
    # cooperating workers, not a security boundary against the Sheet's writers (Apps Script token = the trust root).
    rows = [row("lock_acquire", "A"), row("lock_release", "A")]
    assert L.active_holders(rows, T0) == []
    assert L.active_holders(rows + [row("lock_acquire", "A", T0 + timedelta(seconds=1))], T0) == ["A"]  # and A may ask again


# ------------------------------------------------------------------ chain-owned lock evidence

def test_only_production_pass_rows_with_the_matching_run_id_count_as_evidence():  # 13
    now = T0 + timedelta(minutes=10)
    prod = [row("lock_acquire", "trade-abc", T0, gh_run_id="111")]
    assert L.chain_lock_evidence(prod, now, {"111"}, 2700)
    assert not L.chain_lock_evidence(prod, now, {"222"}, 2700)                       # another run's lock
    assert not L.chain_lock_evidence([row("lock_acquire", "paper-test-1", T0, gh_run_id="111")], now, {"111"}, 2700)
    assert not L.chain_lock_evidence([row("lock_acquire", "trade-abc", T0)], now, {"111"}, 2700)  # old code: no run id
    assert not L.chain_lock_evidence(prod, T0 + timedelta(minutes=50), {"111"}, 2700)  # too old


def _fetch(pages, record=None):
    def http_get(url, params=None, **kw):
        if record is not None:
            record.append(dict(params))
        status, page = params["status"], params["page"]
        runs = pages.get(status, [])
        per = params["per_page"]
        chunk = runs[(page - 1) * per: page * per]
        class R:
            def raise_for_status(self): pass
            def json(self_inner): return {"total_count": len(runs), "workflow_runs": chunk}
        return R()
    return http_get


def test_github_check_covers_all_active_statuses_and_pages(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r"); monkeypatch.setenv("GITHUB_TOKEN", "t")
    seen = []
    runs = pt.github_fetch_runs(_fetch({"in_progress": [{"id": 1}], "waiting": [{"id": 2}], "pending": [{"id": 3}]}, seen))
    assert {r["id"] for r in runs} == {1, 2, 3}
    assert {p["status"] for p in seen} == {"in_progress", "queued", "waiting", "requested", "pending"}
    big = [{"id": i} for i in range(120)]
    runs = pt.github_fetch_runs(_fetch({"queued": big}))
    assert len(runs) == 120   # three pages of 50


def test_github_pagination_that_cannot_complete_raises(monkeypatch):
    monkeypatch.setenv("GITHUB_REPOSITORY", "o/r"); monkeypatch.setenv("GITHUB_TOKEN", "t")
    def lying(url, params=None, **kw):
        class R:
            def raise_for_status(self): pass
            def json(self): return {"total_count": 500, "workflow_runs": []}
        return R()
    with pytest.raises(RuntimeError, match="could not page"):
        pt.github_fetch_runs(lying)


def _reports(*rows):
    return list(rows)


NOWC = T0 + timedelta(minutes=10)


def test_empty_github_answer_with_recent_production_lock_is_ambiguous():  # P10
    rep = _reports(row("lock_acquire", "trade-abc", T0, gh_run_id="111"))
    with pytest.raises(pt.Abort, match="disagree"):
        pt.check_chain(lambda: [], rep, NOWC)


def test_empty_github_answer_and_no_recent_lock_activity_is_allowed():
    pt.check_chain(lambda: [], [], NOWC)
    pt.check_chain(lambda: [], [row("lock_acquire", "trade-old", T0 - timedelta(hours=3), gh_run_id="1")], NOWC)


def test_active_run_needs_its_own_lock_evidence():
    with pytest.raises(pt.Abort, match="has not taken the worker lock"):
        pt.check_chain(lambda: [{"id": 111}], [row("lock_acquire", "trade-x", T0, gh_run_id="222")], NOWC)
    with pytest.raises(pt.Abort, match="has not taken the worker lock"):
        pt.check_chain(lambda: [{"id": 111}], [row("lock_acquire", "paper-test-1", T0, gh_run_id="111")], NOWC)
    pt.check_chain(lambda: [{"id": 111}], [row("lock_acquire", "trade-x", T0, gh_run_id="111")], NOWC)


def test_ambiguous_or_unreadable_github_state_aborts():
    with pytest.raises(pt.Abort, match="2 trade runs"):
        pt.check_chain(lambda: [{"id": 1}, {"id": 2}], [], NOWC)
    with pytest.raises(pt.Abort, match="cannot establish chain status"):
        pt.check_chain(lambda: (_ for _ in ()).throw(RuntimeError("503")), [], NOWC)
    with pytest.raises(pt.Abort, match="unexpected GitHub response"):
        pt.check_chain(lambda: {"message": "rate limited"}, [], NOWC)


# ------------------------------------------------------------------ production pass uses the lock

def _prod(alpaca=None, sheets=None):
    cfg = load_config(dict(tr.ENV, DRY_RUN="1"))
    sheets = sheets or tr.FakeSheets()
    deps, sent = tr.make_deps(sheets, alpaca or tr.FakeAlpaca(), tr.BUY)
    return cfg, deps, sheets


def test_production_pass_records_run_id_and_releases(monkeypatch):
    monkeypatch.setenv("GITHUB_RUN_ID", "4242")
    cfg, deps, sheets = _prod()
    app.run_trade(cfg, deps)
    locks = [r for r in sheets.tabs["Reports"] if r["kind"].startswith("lock_")]
    assert [r["kind"] for r in locks] == ["lock_acquire", "lock_release"]
    assert json.loads(locks[0]["payload"])["gh_run_id"] == "4242" and locks[0]["run_id"].startswith("trade-")


def test_production_pass_skips_when_the_test_holds_the_lock():
    sheets = tr.FakeSheets()
    sheets.append("Reports", {"ts": "2026-12-15T14:59:00Z", "kind": "lock_acquire", "run_id": "paper-test-1",
                              "payload": json.dumps({"holder": "paper-test-1", "ttl": 900})})
    cfg, deps, _ = _prod(sheets=sheets)
    assert app.run_trade(cfg, deps) == 0
    assert deps.alpaca.orders == [] and sheets.tabs["Decisions"] == []


def test_production_pass_skips_on_unreadable_or_malformed_lock_state():
    class Down(tr.FakeSheets):
        def read(self, tab): raise RuntimeError("down")
    cfg, deps, _ = _prod(sheets=Down())
    assert app.run_trade(cfg, deps) == 0 and deps.alpaca.orders == []
    sheets = tr.FakeSheets()
    sheets.append("Reports", {"ts": "2026-12-15T14:59:30.5Z", "kind": "lock_acquire", "payload": json.dumps({"holder": "?"})})
    cfg, deps, _ = _prod(sheets=sheets)
    assert app.run_trade(cfg, deps) == 0 and deps.alpaca.orders == [] and sheets.tabs["Decisions"] == []


def test_market_closed_pass_does_not_touch_the_lock():
    cfg, deps, sheets = _prod(alpaca=tr.FakeAlpaca(is_open=False))
    app.run_trade(cfg, deps)
    assert not [r for r in sheets.tabs["Reports"] if r["kind"].startswith("lock_")]


def _four_buys(test_tag):
    sheets = tr.FakeSheets()
    for i in range(4):
        sheets.append("Trades", dict({"trade_id": "t%d" % i, "symbol": "KO", "side": "buy", "date_et": "2026-12-15",
                                      "qty": 1, "price": 90}, **({"test": "paper_test"} if test_tag else {})))
        sheets.append("Trades", {"trade_id": "t%d" % i, "symbol": "KO", "side": "sell", "date_et": "2026-12-15"})
    return sheets


def test_paper_test_buys_do_not_use_up_the_production_daily_entry_allowance():  # P9, against the production path
    def decisions(sheets):
        cfg, deps, _ = _prod(sheets=sheets)
        app.run_trade(cfg, deps)
        return " ".join(r.get("outcome", "") for r in sheets.tabs["Decisions"])
    assert "would buy" in decisions(_four_buys(test_tag=True))
    assert "would buy" not in decisions(_four_buys(test_tag=False))   # control: four real buys do hit the limit


def test_release_with_malformed_timestamp_cannot_remove_a_live_lock():
    """Regression: a release naming a live holder but carrying a bad timestamp used to cancel that holder's lock."""
    sh, c = sim.Sheets(), Clock()
    a = lock(sh, "A", c)
    assert a.acquire()[0] == L.ACQUIRED
    sh.tabs["Reports"].append({"ts": "not-a-time", "kind": "lock_release", "run_id": "x",
                               "payload": json.dumps({"holder": "A", "ttl": 900})})
    rows = sh.read("Reports")
    live, malformed = L.lock_state(rows, c.now())
    assert malformed and "lock_release" in malformed[0]
    status, why = lock(sh, "B", c).acquire()
    assert status == L.UNKNOWN and "unparseable" in why     # B must not take the lock
