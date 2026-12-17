"""A small paper-broker and Sheets simulator for the paper-order test. No network.

The broker models what the review found dangerous: late fills that land as a cancel arrives, submissions that time out
after the broker accepted them, duplicate client ids, pending orders, cancels that fail, positions that go negative
(shorting is enabled on the paper account), missing fill prices, and missing or mismatched fill activities.
"""
import json
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import requests

from anchorline import main as app
from anchorline.config import load_config
from anchorline.news import NewsItem

PAPER = "https://paper-api.alpaca.markets"
NOW = datetime(2026, 12, 17, 15, 15, tzinfo=timezone.utc)  # 10:15 ET, minute 15: inside the quiet window
URL = "https://www.sec.gov/Archives/ko-8k.htm"
WL = {"KO": "Coca-Cola", "AAPL": "Apple"}
ENV = {k: "x" for k in ("APPS_SCRIPT_URL", "APPS_SCRIPT_TOKEN", "ALPACA_KEY_ID", "ALPACA_SECRET_KEY")}
ENV.update(ALPACA_BASE_URL=PAPER, REPORT_TO="squad_1@pg27.mesaschool.co", COMMAND_FROM="squad_1@pg27.mesaschool.co",
           DRY_RUN="0", GEMINI_API_KEY="unused", GEMINI_MODEL="unused", MAIL_ADDRESS="unused", MAIL_APP_PASSWORD="unused")
CHAIN_RUN_ID = "111"


def http_error(code):
    e = requests.HTTPError("HTTP %d" % code)
    e.response = SimpleNamespace(status_code=code)
    return e


class Clock:
    def __init__(self, t=NOW):
        self.t = t

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += timedelta(seconds=s)

    def advance(self, s):
        self.t += timedelta(seconds=s)


class Sheets:
    TABS = ("Trades", "Decisions", "Sources", "Reports", "Costs")

    def __init__(self, fail_kinds=(), fail_tabs=(), fail_read=False, on_append=None):
        self.tabs = {t: [] for t in self.TABS}
        self.fail_kinds, self.fail_tabs, self.fail_read, self.on_append = set(fail_kinds), set(fail_tabs), fail_read, on_append
        self.mu = threading.Lock()

    def append(self, tab, row):
        if tab in self.fail_tabs or row.get("kind") in self.fail_kinds or (
                row.get("kind") == "paper_test_state" and json.loads(row["payload"]).get("phase") in self.fail_kinds):
            raise RuntimeError("apps script down")
        with self.mu:
            if self.on_append:
                self.on_append(tab, row)
            self.tabs[tab].append({k: str(v) for k, v in row.items()})

    def read(self, tab):
        if self.fail_read:
            raise RuntimeError("sheets down")
        with self.mu:
            return list(self.tabs[tab])

    def phases(self):
        return [json.loads(r["payload"])["phase"] for r in self.tabs["Reports"] if r["kind"] == "paper_test_state"]

    def kinds(self, kind):
        return [r for r in self.tabs["Reports"] if r["kind"] == kind]


def seed_chain_evidence(sheets, now=NOW, run_id=CHAIN_RUN_ID, minutes_ago=10):
    ts = (now - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    sheets.append("Reports", {"ts": ts, "kind": "lock_acquire", "run_id": "trade-abc", "payload": json.dumps(
        {"holder": "trade-abc", "ttl": 900, "gh_run_id": run_id, "gh_event": "workflow_dispatch"})})
    sheets.append("Reports", {"ts": ts, "kind": "lock_release", "run_id": "trade-abc",
                              "payload": json.dumps({"holder": "trade-abc", "ttl": 900, "gh_run_id": run_id})})


class Broker:
    base = PAPER

    def __init__(self, price=93.10, cash=100000.0, clock=None, buy_fill="full", sell_fill="full", late_fill=0,
                 timeout_after_accept=(), fail_before_accept=(), cancel_error=False, never_terminal=False,
                 activity_mode="normal", is_open=True, preexisting_open=(), start_pos=None, hide_fill_price=False,
                 phantom=0, account=None, on_submit=None, truncate=False):
        self.price, self.cash, self.clock = price, cash, clock
        self.buy_fill, self.sell_fill, self.late_fill = buy_fill, sell_fill, late_fill
        self.timeout_after_accept, self.fail_before_accept = set(timeout_after_accept), set(fail_before_accept)
        self.cancel_error, self.never_terminal, self.activity_mode = cancel_error, never_terminal, activity_mode
        self.is_open, self.preexisting_open, self.hide_fill_price, self.phantom = is_open, list(preexisting_open), hide_fill_price, phantom
        self.pos = dict(start_pos or {})
        self.orders, self.by_cid, self.acts, self.submissions, self.n = {}, {}, [], [], 0
        self.on_submit, self.truncate, self.cancels = on_submit, truncate, []
        self.acct = account or {"status": "ACTIVE", "trading_blocked": False, "account_blocked": False,
                                "account_number": "PA3ABC", "shorting_enabled": True}

    # ---- read side
    def clock_(self): return {"is_open": self.is_open}
    def account(self): return dict(self.acct, cash=str(self.cash), equity=str(self.cash))
    def latest_prices(self, symbols): return {s: self.price for s in symbols}
    def positions(self):
        out = [{"symbol": s, "qty": str(q), "market_value": str(q * self.price)} for s, q in self.pos.items() if q]
        if self.phantom and self.submissions:
            out.append({"symbol": "KO", "qty": str(self.phantom), "market_value": "0"})
        return out
    def order_by_client_id(self, cid):
        return dict(self.by_cid[cid]) if cid in self.by_cid else None
    def get_order(self, oid): return dict(self.orders[oid])
    def wait_fill(self, order, **kw): return dict(self.orders[order["id"]])
    def list_orders(self, status="all", symbol="", limit=500):
        if self.truncate:
            raise RuntimeError("order list may be truncated")
        rows = [dict(o) for o in self.orders.values()] + [dict(o) for o in self.preexisting_open]
        if status == "open":
            rows = [o for o in rows if o["status"] in ("new", "partially_filled", "accepted")]
        if symbol:
            rows = [o for o in rows if o["symbol"] == symbol]
        return rows
    def fill_activities(self, page_size=100):
        if self.activity_mode == "empty":
            return []
        if self.activity_mode == "mismatch":
            return [dict(a, price=str(float(a["price"]) + 1.0)) for a in self.acts]
        return [dict(a) for a in self.acts]

    # ---- write side
    def _fill(self, o, n):
        n = min(n, o["qty"] - o["filled"])
        if n <= 0:
            return
        o["filled"] += n
        o["notional"] += n * self.price
        sign = 1 if o["side"] == "buy" else -1
        self.pos[o["symbol"]] = self.pos.get(o["symbol"], 0) + sign * n  # may go negative: shorting is enabled
        self.acts.append({"order_id": o["id"], "qty": str(n), "price": str(self.price), "side": o["side"], "symbol": o["symbol"]})
        self._sync(o)

    def _sync(self, o):
        out = self.orders[o["id"]]
        out["filled_qty"] = str(o["filled"])
        if o["filled"]:
            out["filled_avg_price"] = None if self.hide_fill_price else str(round(o["notional"] / o["filled"], 4))
        if o["filled"] >= o["qty"]:
            out["status"] = "filled"
        elif o["filled"]:
            out["status"] = "partially_filled"

    def submit_limit_order(self, symbol, qty, side, limit, cid):
        if self.on_submit:
            self.on_submit(side)
        if side in self.fail_before_accept:
            raise requests.exceptions.ConnectTimeout("never reached the broker")
        if cid in self.by_cid:
            raise http_error(422)
        self.n += 1
        oid = "o%d" % self.n
        o = {"id": oid, "client_order_id": cid, "symbol": symbol, "side": side, "qty": qty, "limit": limit,
             "filled": 0, "notional": 0.0}
        pub = {"id": oid, "client_order_id": cid, "symbol": symbol, "side": side, "qty": str(qty), "limit_price": str(limit),
               "type": "limit", "status": "new", "filled_qty": "0", "filled_avg_price": None}
        self.orders[oid], self.by_cid[cid] = pub, pub
        self._raw = getattr(self, "_raw", {}); self._raw[oid] = o
        self.submissions.append((side, qty, limit, cid))
        if (limit >= self.price) if side == "buy" else (limit <= self.price):  # marketable
            mode = self.buy_fill if side == "buy" else self.sell_fill
            n = qty if mode == "full" else (0 if mode == "none" else int(mode))
            self._fill(o, n)
        if side in self.timeout_after_accept:
            raise requests.exceptions.ReadTimeout("client timed out after the broker accepted the order")
        return dict(pub)

    def cancel_order(self, oid):
        self.cancels.append(oid)
        if self.cancel_error:
            raise http_error(500)
        pub, raw = self.orders[oid], self._raw[oid]
        if pub["status"] in ("filled", "canceled"):
            return
        if self.late_fill:
            self._fill(raw, self.late_fill)  # filled in the instant before the cancel landed
            self.late_fill = 0
        if pub["status"] != "filled" and not self.never_terminal:
            pub["status"] = "canceled"


def deps_for(sheets, broker, clock=None, news=True):
    clock = clock or Clock()
    broker.clock_fn = clock
    broker.clock = broker.clock_
    item = NewsItem("KO", "8-K", URL, clock.now(), "sec_edgar_8k", "filing", "Item 2.02")
    boom = lambda *a, **k: (_ for _ in ()).throw(AssertionError("must not be called in the paper test"))
    deps = app.Deps(sheets=sheets, alpaca=broker, llm=boom, news=lambda syms, n, e: [item] if news else [],
                    mail_fetch=boom, mail_mark_seen=boom, mail_send=boom, now=clock.now, sleep=clock.sleep)
    return deps, clock


def make(sheets=None, broker=None, runs=None, news=True, evidence=True, **broker_kw):
    sheets = sheets if sheets is not None else Sheets()
    clock = Clock()
    broker = broker or Broker(**broker_kw)
    if evidence and runs is None:
        seed_chain_evidence(sheets)
    deps, clock = deps_for(sheets, broker, clock, news)
    runs = [{"id": CHAIN_RUN_ID}] if runs is None else runs
    return load_config(ENV), deps, (lambda: list(runs)), clock
