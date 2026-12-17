"""Controlled Alpaca PAPER order test: one KO round trip, hard-capped, separate from the production worker.

Never reads or writes the DRY_RUN repository variable and never calls run_trade. It is reachable only through
`.github/workflows/paper-test.yml` (environment-gated) and refuses unless every gate below passes. Any gate that
cannot be established (Sheets, GitHub, Alpaca) aborts: nothing is assumed.

  python -m anchorline.paper_test run --confirm "PAPER-ONLY KO 5"
  python -m anchorline.paper_test flatten --confirm "FLATTEN KO"
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

import requests

from . import commands
from .config import ConfigError, load_config, load_watchlist
from .guardrails import PAPER_URL, BuyContext, GuardrailError, assert_paper_url, evaluate_buy
from .lock import ACQUIRED, WorkerLock, recent_lock_activity
from .main import Deps, build_deps, open_trades
from .util import RunLog, et_date, new_id, redact, to_float

SYMBOL = "KO"
MAX_QTY = 5
MAX_NOTIONAL = 600.0
CONFIRM_RUN = "PAPER-ONLY KO 5"
CONFIRM_FLATTEN = "FLATTEN KO"
TEST_TAG = "paper_test"
LOCK_EVIDENCE_S = 45 * 60  # a healthy chain takes the lock every 30 minutes during market hours
MAX_ACTIVE_TRADE_RUNS = 1  # more than one active trade run means a handover overlap or a duplicate chain


class Abort(Exception):
    """A safety gate failed. Nothing has been ordered by the time this is raised, unless stated."""


# ------------------------------------------------------------------ gates

def check_inputs(action: str, confirm: str, symbol: str = SYMBOL, qty: int = MAX_QTY) -> None:
    want = CONFIRM_RUN if action == "run" else CONFIRM_FLATTEN
    if confirm != want:
        raise Abort("confirmation text does not match")
    if symbol != SYMBOL:
        raise Abort("only %s is allowed" % SYMBOL)
    if not (1 <= qty <= MAX_QTY):
        raise Abort("quantity must be 1..%d" % MAX_QTY)
    if os.environ.get("ANCHORLINE_PAPER_TEST") != "1":
        raise Abort("ANCHORLINE_PAPER_TEST=1 is not set (only the paper-test workflow sets it)")


def check_window(now: datetime) -> None:
    """Quiet gap between chain passes (:07 and :37). The lock is the real protection; this is defence in depth."""
    if not (12 <= now.minute % 30 <= 27):
        raise Abort("outside the quiet window between worker passes (minute %02d)" % now.minute)


def github_fetch_runs() -> List[Dict[str, Any]]:
    repo, token = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_TOKEN")
    if not repo or not token:
        raise RuntimeError("GITHUB_REPOSITORY / GITHUB_TOKEN missing")
    runs: List[Dict[str, Any]] = []
    for status in ("in_progress", "queued"):
        r = requests.get("https://api.github.com/repos/%s/actions/workflows/trade.yml/runs" % repo,
                         params={"status": status, "per_page": 20}, timeout=20,
                         headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json"})
        r.raise_for_status()
        runs += r.json()["workflow_runs"]
    return runs


def check_chain_known(fetch_runs: Callable[[], List[Dict[str, Any]]], reports: List[Dict[str, Any]],
                      now: datetime) -> None:
    """Abort unless the production chain's state is positively established."""
    try:
        runs = fetch_runs()
    except Exception as exc:
        raise Abort("cannot establish chain status from GitHub (%s)" % type(exc).__name__)
    if not isinstance(runs, list):
        raise Abort("unexpected GitHub response; chain status unknown")
    if len(runs) > MAX_ACTIVE_TRADE_RUNS:
        raise Abort("%d trade runs active or queued; chain state is ambiguous" % len(runs))
    if runs and not recent_lock_activity(reports, now, LOCK_EVIDENCE_S):
        raise Abort("a trade run is active but no worker lock row in the last %d min; "
                    "cannot confirm it honours the lock" % (LOCK_EVIDENCE_S // 60))


def check_account(deps: Deps) -> Dict[str, Any]:
    if deps.alpaca.base != PAPER_URL:
        raise Abort("Alpaca base URL is not the exact paper endpoint")
    acct = deps.alpaca.account()
    if acct.get("status") != "ACTIVE" or acct.get("trading_blocked") or acct.get("account_blocked"):
        raise Abort("paper account is not active and unblocked")
    if not str(acct.get("account_number", "")).startswith("PA"):
        raise Abort("account number is not a paper account (PA...)")
    if not deps.alpaca.clock().get("is_open"):
        raise Abort("market is closed")
    return acct


def _read(deps: Deps, tab: str) -> List[Dict[str, Any]]:
    try:
        return deps.sheets.read(tab)
    except Exception as exc:
        raise Abort("Google Sheets unavailable (%s); cannot establish state" % type(exc).__name__)


def alpaca_open_orders(deps: Deps) -> List[Dict[str, Any]]:
    return deps.alpaca._req("GET", deps.alpaca.base + "/v2/orders", params={"status": "open"})


# ------------------------------------------------------------------ orders

def _sell(deps: Deps, log: RunLog, test_id: str, qty: int, tag: str) -> Dict[str, Any]:
    """Sell at most `qty` shares of KO. Callers pass min(recorded filled qty, shares held)."""
    if qty < 1 or qty > MAX_QTY:
        raise Abort("refusing to sell %d shares" % qty)
    order = deps.alpaca.wait_fill(deps.alpaca.submit_market_order(
        SYMBOL, qty, "sell", "%s-%s-sell-%s" % (TEST_TAG, test_id, tag)))
    if order.get("status") != "filled":
        deps.alpaca.cancel_order(order["id"])
    return order


def run_round_trip(cfg: Any, deps: Deps, fetch_runs: Callable[[], List[Dict[str, Any]]],
                   watchlist: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    now = deps.now()
    log = RunLog(deps.sheets, new_id(), cfg.secrets(), deps.now, deps.sleep)
    watchlist = watchlist or load_watchlist()
    if SYMBOL not in watchlist:
        raise Abort("%s is not on the watchlist" % SYMBOL)
    check_window(now)
    reports = _read(deps, "Reports")
    check_chain_known(fetch_runs, reports, now)
    lock = WorkerLock(deps.sheets, deps.now, "paper-test-" + log.run_id, sleep=deps.sleep)
    status, other = lock.acquire()
    if status != ACQUIRED:
        raise Abort("worker lock %s (%s)" % (status, other))
    try:
        return _round_trip_locked(cfg, deps, log, watchlist)
    finally:
        lock.release()


def _round_trip_locked(cfg: Any, deps: Deps, log: RunLog, watchlist: Dict[str, str]) -> Dict[str, Any]:
    acct = check_account(deps)
    state = {t.lower(): _read(deps, t) for t in ("Trades", "Decisions", "Reports")}
    settings = commands.latest_settings(state["reports"])
    if settings["paused"]:
        raise Abort("new entries are paused; the test respects PAUSE")
    positions = deps.alpaca.positions()
    if any(p.get("symbol") == SYMBOL for p in positions):
        raise Abort("an existing %s position is open; flatten or reconcile first" % SYMBOL)
    if alpaca_open_orders(deps):
        raise Abort("open orders exist at the broker")
    opens = open_trades(state["trades"])
    if any(t.get("symbol") == SYMBOL for t in opens):
        raise Abort("an open %s trade exists in the Sheet; reconcile first" % SYMBOL)
    price = deps.alpaca.latest_prices([SYMBOL]).get(SYMBOL, 0.0)
    if not price or price <= 0:
        raise Abort("no price for %s" % SYMBOL)
    news = [i for i in deps.news([SYMBOL], deps.now(), lambda s, e: None) if i.symbol == SYMBOL and i.url]
    if not news:
        raise Abort("no real %s filing link available (a news link is required; none will be invented)" % SYMBOL)
    item = news[0]
    today = et_date(deps.now())
    entries_today = sum(1 for t in state["trades"] if t.get("side") == "buy" and t.get("date_et") == str(today))
    ctx = BuyContext(watchlist=set(watchlist), active=set(watchlist), open_symbols={p["symbol"] for p in positions},
                     entries_today=entries_today, max_entries=settings["max_entries_per_day"],
                     cash=to_float(acct.get("cash")), portfolio_value=to_float(acct.get("equity")), paused=False,
                     position_values={p["symbol"]: to_float(p.get("market_value")) for p in positions})
    verdict = evaluate_buy(SYMBOL, price, item.url, ctx, 1.0, settings["confidence_threshold"])
    if not verdict.ok:
        raise Abort("guardrail rejected the test buy: " + verdict.reason)
    qty = min(MAX_QTY, verdict.qty)
    if qty * price > MAX_NOTIONAL:
        raise Abort("estimated order $%.2f exceeds the $%.0f test cap" % (qty * price, MAX_NOTIONAL))

    test_id = new_id()
    result: Dict[str, Any] = {"test_id": test_id, "symbol": SYMBOL, "requested_qty": qty, "estimated_price": price}
    order = deps.alpaca.wait_fill(deps.alpaca.submit_market_order(
        SYMBOL, qty, "buy", "%s-%s-buy" % (TEST_TAG, test_id)))
    if order.get("status") != "filled":
        deps.alpaca.cancel_order(order["id"])
    fqty = int(to_float(order.get("filled_qty")))
    if fqty < 1:
        log.report("warn", "paper test buy not filled (%s); nothing to sell" % order.get("status"),
                   dict(result, order_status=order.get("status")), level="warn")
        raise Abort("buy not filled (%s); no position was opened" % order.get("status"))
    fqty = min(fqty, qty)  # never trust a fill larger than what was requested
    buy_px = to_float(order.get("filled_avg_price")) or price
    log.write("Trades", {
        "trade_id": test_id, "symbol": SYMBOL, "side": "buy", "qty": fqty, "price": buy_px,
        "notional": round(fqty * buy_px, 2), "reason": "controlled paper-order test (not a model decision)",
        "news_url": item.url, "source": item.source, "confidence": 1.0, "status": "open",
        "order_id": order.get("id"), "order_status": order.get("status"), "test": TEST_TAG})
    result.update(filled_qty=fqty, buy_price=buy_px, buy_order_id=order.get("id"))

    held = next((int(to_float(p.get("qty"))) for p in deps.alpaca.positions() if p.get("symbol") == SYMBOL), 0)
    sell_qty = min(fqty, held)
    if held != fqty:
        log.report("warn", "paper test position %d differs from filled %d; selling only %d" % (held, fqty, sell_qty),
                   result, level="warn")
    if sell_qty < 1:
        raise Abort("no %s position found after the buy; Sheet row left open for reconcile" % SYMBOL)
    sold = _sell(deps, log, test_id, sell_qty, "1")
    sqty = int(to_float(sold.get("filled_qty")))
    result.update(sell_filled_qty=sqty, sell_order_id=sold.get("id"))
    if sold.get("status") != "filled" or sqty != fqty:
        log.report("warn", "paper test sell incomplete (%d of %d filled); position/Sheet row left open; "
                   "use the flatten action" % (sqty, fqty), result, level="warn")
        raise Abort("sell incomplete; run the flatten action")
    sell_px = to_float(sold.get("filled_avg_price")) or price
    pnl = round((sell_px - buy_px) * fqty, 2)
    log.write("Trades", {
        "trade_id": test_id, "symbol": SYMBOL, "side": "sell", "qty": fqty, "price": sell_px,
        "entry_price": buy_px, "entry_date": str(today), "exit_reason": "paper_test_manual", "pnl": pnl,
        "pnl_pct": round(sell_px / buy_px - 1, 4) if buy_px else 0, "status": "closed",
        "reason": "controlled paper-order test (not a model decision)", "news_url": item.url, "source": item.source,
        "order_id": sold.get("id"), "test": TEST_TAG})
    log.write("Decisions", {"symbol": SYMBOL, "action": "buy", "confidence": 1.0, "news_url": item.url,
                            "source": item.source, "reason": "controlled paper-order test, not a model decision",
                            "outcome": "ordered %s" % test_id, "test": TEST_TAG})
    left = [p for p in deps.alpaca.positions() if p.get("symbol") == SYMBOL]
    orders_left = alpaca_open_orders(deps)
    if left or orders_left:
        raise Abort("reconciliation failed: %d %s position(s), %d open order(s) remain" % (len(left), SYMBOL, len(orders_left)))
    result.update(sell_price=sell_px, pnl=pnl)
    log.report(TEST_TAG, "KO round trip complete: %d shares, pnl %.2f" % (fqty, pnl), result)
    return result


def flatten(cfg: Any, deps: Deps, fetch_runs: Callable[[], List[Dict[str, Any]]]) -> Dict[str, Any]:
    """Close what a failed test left open. Sells at most the recorded filled quantity, only KO."""
    log = RunLog(deps.sheets, new_id(), cfg.secrets(), deps.now, deps.sleep)
    check_chain_known(fetch_runs, _read(deps, "Reports"), deps.now())
    lock = WorkerLock(deps.sheets, deps.now, "paper-flatten-" + log.run_id, sleep=deps.sleep)
    status, other = lock.acquire()
    if status != ACQUIRED:
        raise Abort("worker lock %s (%s)" % (status, other))
    try:
        check_account(deps)
        trades = _read(deps, "Trades")
        mine = [t for t in open_trades(trades) if t.get("test") == TEST_TAG and t.get("symbol") == SYMBOL]
        if len(mine) != 1:
            raise Abort("expected exactly one open %s test trade in the Sheet, found %d" % (TEST_TAG, len(mine)))
        t = mine[0]
        recorded = min(int(to_float(t.get("qty"))), MAX_QTY)
        held = next((int(to_float(p.get("qty"))) for p in deps.alpaca.positions() if p.get("symbol") == SYMBOL), 0)
        qty = min(recorded, held)
        if held > recorded:
            log.report("warn", "broker holds %d %s but the test bought %d; selling only %d" % (held, SYMBOL, recorded, qty),
                       level="warn")
        if qty < 1:
            raise Abort("no %s shares at the broker to sell (held %d); reconcile the Sheet row manually" % (SYMBOL, held))
        sold = _sell(deps, log, t["trade_id"], qty, "flat" + new_id()[:4])
        sqty = int(to_float(sold.get("filled_qty")))
        if sold.get("status") != "filled" or sqty != qty:
            raise Abort("flatten sell incomplete (%d of %d); run flatten again" % (sqty, qty))
        entry = to_float(t.get("price"))
        px = to_float(sold.get("filled_avg_price"))
        log.write("Trades", {
            "trade_id": t["trade_id"], "symbol": SYMBOL, "side": "sell", "qty": sqty, "price": px,
            "entry_price": entry, "entry_date": t.get("date_et"), "exit_reason": "paper_test_flatten",
            "pnl": round((px - entry) * sqty, 2), "status": "closed", "news_url": t.get("news_url"),
            "source": t.get("source"), "order_id": sold.get("id"), "test": TEST_TAG})
        log.report(TEST_TAG, "KO flatten complete: sold %d" % sqty, {"trade_id": t["trade_id"], "qty": sqty})
        return {"flattened_qty": sqty}
    finally:
        lock.release()


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=("run", "flatten"))
    ap.add_argument("--confirm", default="")
    args = ap.parse_args(argv)
    try:
        check_inputs(args.action, args.confirm)
        cfg = load_config()
        assert_paper_url(cfg.alpaca_base_url)
        if cfg.dry_run:
            raise Abort("DRY_RUN is set in this process; the test workflow must run with DRY_RUN=0")
        deps = build_deps(cfg)
        out = run_round_trip(cfg, deps, github_fetch_runs) if args.action == "run" else flatten(cfg, deps, github_fetch_runs)
        print(json.dumps(out, default=str))
        return 0
    except (Abort, ConfigError, GuardrailError) as exc:
        print("ABORTED: " + redact(str(exc), []), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
