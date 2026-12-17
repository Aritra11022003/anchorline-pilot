"""Run the lock and the whole paper test through the REAL SheetsClient against an emulation of apps_script/Code.gs.

The emulator reproduces what Code.gs actually does (read apps_script/Code.gs, which this test also checks for the
assumptions below): token check, fixed tab whitelist, columns created from row keys, every cell stored as text with
JavaScript's String() semantics (null/undefined -> '', true -> 'true', objects -> '[object Object]'), reads returning
only strings, and appends serialised. It cannot prove the deployed script behaves identically; it proves that this code
only relies on behaviour Code.gs documents and that no row contains a value JavaScript would mangle.
"""
import json
import pathlib
import re

import pytest

from anchorline import lock as L
from anchorline import paper_test as pt
from anchorline.sheets import SheetsClient, SheetsError
from tests import sim
from tests.sim import Broker, make

CODE_GS = (pathlib.Path(__file__).resolve().parents[2] / "apps_script" / "Code.gs").read_text()
TOKEN = "tok"


def js_string(v):
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float) and v == int(v):
        return str(int(v))
    if isinstance(v, (dict, list)):
        return "[object Object]" if isinstance(v, dict) else ",".join(js_string(x) for x in v)
    return str(v)


class AppsScript:
    TABS = ["Trades", "Decisions", "Sources", "Reports", "Costs"]

    def __init__(self):
        self.sheets = {t: {"headers": [], "rows": []} for t in self.TABS}
        self.posts = 0

    def post(self, url, json=None, timeout=None):
        self.posts += 1
        body = json
        class R:
            def __init__(s, o): s.o = o
            def raise_for_status(s): pass
            def json(s): return s.o
        if body.get("token") != TOKEN:
            return R({"ok": False, "error": "unauthorized"})
        if body.get("tab") not in self.TABS:
            return R({"ok": False, "error": "unknown tab"})
        sh = self.sheets[body["tab"]]
        if body.get("action") == "read":
            if len(sh["rows"]) < 1:
                return R({"ok": True, "rows": []})
            return R({"ok": True, "rows": [{h: (r[i] if i < len(r) else "") for i, h in enumerate(sh["headers"])}
                                           for r in sh["rows"]]})
        if isinstance(body.get("row"), dict):
            for k in body["row"]:
                if k not in sh["headers"]:
                    sh["headers"].append(k)
            sh["rows"].append([js_string(body["row"].get(h)) for h in sh["headers"]])
            return R({"ok": True})
        return R({"ok": False, "error": "bad request"})


class Adapter:
    """sim.Sheets-compatible object backed by SheetsClient -> AppsScript emulator."""
    def __init__(self, script=None):
        self.script = script or AppsScript()
        self.client = SheetsClient("https://script.example/exec", TOKEN, session=self.script)
        self.tabs = None

    def append(self, tab, row): self.client.append(tab, row)
    def read(self, tab): return self.client.read(tab)
    def phases(self): return [json.loads(r["payload"])["phase"] for r in self.read("Reports") if r["kind"] == "paper_test_state"]


def test_code_gs_still_has_the_properties_the_worker_relies_on():
    for needle in ("var TABS = ['Trades', 'Decisions', 'Sources', 'Reports', 'Costs']", "LockService.getScriptLock()",
                   "setNumberFormat('@')", "String(v)", "unknown tab", "getLastRow() < 2"):
        assert needle in CODE_GS, needle


def test_adapter_rejects_bad_token_unknown_tab_and_reports_errors_as_sheets_errors():
    a = Adapter()
    bad = SheetsClient("u", "wrong", session=a.script)
    with pytest.raises(SheetsError, match="unauthorized"):
        bad.append("Reports", {"a": 1})
    with pytest.raises(SheetsError, match="unknown tab"):
        a.client.append("Locks", {"a": 1})   # why the lock lives in Reports: no new tab without redeploying Code.gs


def test_lock_protocol_works_through_the_adapter():
    a = Adapter()
    c = sim.Clock()
    l1 = L.WorkerLock(a, c.now, "A", sleep=c.sleep, meta={"gh_run_id": "7"})
    l2 = L.WorkerLock(a, c.now, "B", sleep=c.sleep)
    assert l1.acquire()[0] == L.ACQUIRED and l2.acquire() == (L.HELD, "A")
    assert l1.release()
    rows = a.read("Reports")
    assert all(isinstance(v, str) for r in rows for v in r.values())          # reads return text only
    assert json.loads(rows[0]["payload"])["gh_run_id"] == "7"


def test_full_round_trip_through_the_adapter_and_every_stored_cell_is_js_safe():
    a = Adapter()
    cfg, deps, runs, clock = make(sheets=sim.Sheets(), broker=Broker())
    deps.sheets = a
    sim.seed_chain_evidence(a)
    out = pt.run_round_trip(cfg, deps, runs, sim.WL)
    assert out["fill_check"] == "verified"
    assert a.phases() == ["intent", "bought", "selling", "complete"]
    trades = a.read("Trades")
    assert [t["side"] for t in trades] == ["buy", "sell"] and trades[0]["qty"] == "5" and trades[0]["confidence"] == ""
    ts = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
    for tab in AppsScript.TABS:
        for r in a.read(tab):
            assert "[object Object]" not in r.values()
            assert ts.match(r["ts"]), (tab, r["ts"])           # exact format lock.py parses
    assert pt.unresolved_tests(a.read("Reports")) == []
    assert not L.lock_state(a.read("Reports"), clock.now())[1]  # nothing malformed in what we wrote


def test_unresolved_state_round_trips_through_the_adapter():
    a = Adapter()
    cfg, deps, runs, clock = make(sheets=sim.Sheets(), broker=Broker(activity_mode="empty"))
    deps.sheets = a
    sim.seed_chain_evidence(a)
    with pytest.raises(pt.Unresolved):
        pt.run_round_trip(cfg, deps, runs, sim.WL)
    assert a.phases()[-1] == "unresolved_reconciliation" and a.read("Trades") == []
    assert pt.unresolved_tests(a.read("Reports"))
