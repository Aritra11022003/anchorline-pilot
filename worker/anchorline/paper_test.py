"""Controlled Alpaca PAPER order test: one KO round trip, hard-capped, separate from the production worker.

Never reads or writes the DRY_RUN repository variable and never calls run_trade. Reachable only through
`.github/workflows/paper-test.yml` (environment-gated, main-only). Every gate below must pass; anything that cannot be
established (Sheets, GitHub, Alpaca, the Environment's protection) aborts.

  python -m anchorline.paper_test run --confirm "PAPER-ONLY KO 5"
  python -m anchorline.paper_test flatten --confirm "FLATTEN KO"

Exit codes: 0 success; 1 aborted cleanly (no order or position was left behind); 2 UNRESOLVED (an order or position
may exist at Alpaca, or a record could not be persisted: read the message, check Alpaca, then run `flatten`).

Design rules (see docs/paper-order-test.md):
  * a durable `intent` record is written to the Reports tab BEFORE any order is submitted; if it cannot be persisted
    nothing is submitted;
  * every order has a deterministic client order id, so an unknown submission outcome is recovered by lookup, and a
    duplicate submission is rejected by the broker instead of creating a second order;
  * after any cancel the order is re-read to its final state; a cancel is never assumed to mean "no more fills";
  * all quantities and prices come from Alpaca's orders and fill activities; nothing is estimated after the fact;
  * a trade is recorded closed only after Alpaca shows the KO position at zero and no open orders;
  * `flatten` works from broker state (orders carrying this test's client-id prefix, current position), not from Trades;
  * orders are price-protected limit orders, and a new order step starts only if enough lock lifetime remains.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

import requests

from . import commands
from .config import Config, ConfigError, load_config, load_watchlist
from .guardrails import MIN_CONFIDENCE, PAPER_URL, BuyContext, GuardrailError, assert_paper_url, evaluate_buy
from .lock import ACQUIRED, LockLost, WorkerLock, any_production_lock_activity, chain_lock_evidence
from .main import Deps, build_deps, open_trades
from .util import RunLog, et_date, new_id, redact, to_float

SYMBOL = "KO"
MAX_QTY = 5
MAX_NOTIONAL = 600.0
BUY_PROTECTION = 0.01   # buy limit: at most 1% above the last trade
SELL_PROTECTION = 0.02  # sell limit: at most 2% below the last trade
CONFIRM_RUN = "PAPER-ONLY KO 5"
CONFIRM_FLATTEN = "FLATTEN KO"
TEST_TAG = "paper_test"
CID_PREFIX = "paper_test-"
ENVIRONMENT = "paper-order-test"
REQUIRED_REF = "refs/heads/main"
TEST_LOCK_TTL_S = 420  # a whole round trip takes about a minute; no heartbeat (see lock.py)
ORDER_STEP_MIN_LIFE_S = 150  # worst case for one order step is about 70 s (submit 20 + poll 12 + cancel 20 + re-read 10)
LOCK_EVIDENCE_S = 45 * 60  # a healthy chain takes the lock every 30 minutes during market hours
TERMINAL = ("filled", "canceled", "expired", "rejected", "done_for_day", "replaced")
RESOLVED_PHASES = ("complete", "aborted_clean")
UNRESOLVED_RECON = "unresolved_reconciliation"  # deliberately NOT in RESOLVED_PHASES: blocks new tests until re-verified
GH_RUN_STATUSES = ("in_progress", "queued", "waiting", "requested", "pending")
APPROVAL_PATH = "controlled_test_human_approved_environment"


class Abort(Exception):
    """A safety gate failed. Exit 1: nothing was left behind."""
    exit_code = 1


class Unresolved(Abort):
    """An order or position may exist at the broker, or a record is missing. Exit 2: needs a human."""
    exit_code = 2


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
    if os.environ.get("DRY_RUN") != "0":
        raise Abort("DRY_RUN must be exactly '0' in this process (set by the paper-test workflow, never the repository variable)")
    if os.environ.get("GITHUB_REF") != REQUIRED_REF:
        raise Abort("must run from %s (got %r); the Environment must also restrict deployments to main"
                    % (REQUIRED_REF, os.environ.get("GITHUB_REF")))


def check_window(now: datetime) -> None:
    """Quiet gap between chain passes (:07 and :37). The lock is the real protection; this is defence in depth."""
    if not (12 <= now.minute % 30 <= 27):
        raise Abort("outside the quiet window between worker passes (minute %02d)" % now.minute)


def _gh_get(path: str, params: Optional[Dict[str, Any]] = None, http_get: Callable[..., Any] = requests.get) -> Any:
    repo, token = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_TOKEN")
    if not repo or not token:
        raise RuntimeError("GITHUB_REPOSITORY / GITHUB_TOKEN missing")
    r = http_get("https://api.github.com/repos/%s/%s" % (repo, path), params=params or {}, timeout=20,
                 headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json"})
    r.raise_for_status()
    return r.json()


def github_fetch_runs(http_get: Callable[..., Any] = requests.get) -> List[Dict[str, Any]]:
    """All active trade.yml runs (in_progress, queued, waiting, requested, pending), fully paginated or an error."""
    runs: Dict[str, Dict[str, Any]] = {}
    for status in GH_RUN_STATUSES:
        page, got, total = 1, 0, None
        while True:
            data = _gh_get("actions/workflows/trade.yml/runs", {"status": status, "per_page": 50, "page": page},
                           http_get)
            batch = data["workflow_runs"]
            total = data["total_count"]
            for r in batch:
                runs[str(r["id"])] = r
            got += len(batch)
            if got >= total:
                break
            if not batch or page >= 10:
                raise RuntimeError("could not page through all %s runs (%d of %d)" % (status, got, total))
            page += 1
    return list(runs.values())


def github_fetch_environment(http_get: Callable[..., Any] = requests.get) -> Dict[str, Any]:
    env = _gh_get("environments/" + ENVIRONMENT, None, http_get)
    env["_branch_policies"] = _gh_get("environments/%s/deployment-branch-policies" % ENVIRONMENT, None,
                                      http_get).get("branch_policies", [])
    return env


def check_environment_protection(fetch_env: Callable[[], Dict[str, Any]]) -> str:
    """Fail closed unless the Environment has required reviewers and a main-only deployment branch policy.

    GitHub creates a missing Environment with NO protection the first time a workflow references it, so this check is
    what stops an unprotected Environment from being used. Returns a note about the self-review setting for the log.
    """
    try:
        env = fetch_env()
    except Exception as exc:
        raise Abort("cannot read the %s Environment's protection (%s); refusing to run unprotected"
                    % (ENVIRONMENT, type(exc).__name__))
    rules = env.get("protection_rules") or []
    reviewers = [r for r in rules if r.get("type") == "required_reviewers" and r.get("reviewers")]
    if not reviewers:
        raise Abort("Environment %s has no required reviewers" % ENVIRONMENT)
    dbp = env.get("deployment_branch_policy")
    policies = env.get("_branch_policies") or []
    if not dbp or not dbp.get("custom_branch_policies") or dbp.get("protected_branches"):
        raise Abort("Environment %s must restrict deployments to selected branches (custom policy: main only)" % ENVIRONMENT)
    names = sorted((p.get("name"), p.get("type", "branch")) for p in policies)
    if names != [("main", "branch")]:
        raise Abort("Environment %s deployment branches must be exactly 'main' (found %s)" % (ENVIRONMENT, names))
    return "prevent_self_review=%s" % reviewers[0].get("prevent_self_review", "unknown")


def check_chain(fetch_runs: Callable[[], List[Dict[str, Any]]], reports: List[Dict[str, Any]],
                now: datetime) -> None:
    """Abort unless two independent sources (GitHub run state and lock rows) agree about the production chain."""
    try:
        runs = fetch_runs()
    except Exception as exc:
        raise Abort("cannot establish chain status from GitHub (%s)" % type(exc).__name__)
    if not isinstance(runs, list):
        raise Abort("unexpected GitHub response; chain status unknown")
    if len(runs) > 1:
        raise Abort("%d trade runs active/queued/pending; chain state is ambiguous" % len(runs))
    if runs:
        ids = {str(r.get("id")) for r in runs}
        if not chain_lock_evidence(reports, now, ids, LOCK_EVIDENCE_S):
            raise Abort("trade run %s is active but has not taken the worker lock in the last %d min; cannot confirm it "
                        "runs lock-aware code (wait for its next market-hours pass)" % (",".join(ids), LOCK_EVIDENCE_S // 60))
    elif any_production_lock_activity(reports, now, LOCK_EVIDENCE_S):
        raise Abort("GitHub reports no active trade run but a production pass took the lock in the last %d min; "
                    "the two sources disagree" % (LOCK_EVIDENCE_S // 60))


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


# ------------------------------------------------------------------ records (intent / state)

class Recorder:
    """Writes the durable state machine to the Reports tab and remembers whether any write failed."""

    def __init__(self, log: RunLog, test_id: str):
        self.log, self.test_id, self.failed = log, test_id, 0

    def state(self, phase: str, required: bool = False, **fields: Any) -> bool:
        ok = self.log.report("paper_test_state", phase, dict(fields, test_id=self.test_id, phase=phase))
        if not ok:
            self.failed += 1
            if required:
                raise Abort("could not persist the %s record to Google Sheets; nothing was submitted" % phase)
        return ok


def unresolved_tests(reports: List[Dict[str, Any]]) -> List[str]:
    last: Dict[str, str] = {}
    for r in reports:
        if r.get("kind") == "paper_test_state":
            try:
                p = json.loads(r.get("payload") or "{}")
            except ValueError:
                continue
            if p.get("test_id"):
                last[p["test_id"]] = p.get("phase", "")
    return [t for t, ph in last.items() if ph not in RESOLVED_PHASES]


# ------------------------------------------------------------------ broker helpers

def _qty(order: Dict[str, Any]) -> int:
    return int(to_float(order.get("filled_qty")))


def _position(deps: Deps) -> int:
    return next((int(to_float(p.get("qty"))) for p in deps.alpaca.positions() if p.get("symbol") == SYMBOL), 0)


def _open_orders(deps: Deps) -> List[Dict[str, Any]]:
    return deps.alpaca.list_orders("open")


def _test_orders(deps: Deps, test_id: Optional[str] = None) -> List[Dict[str, Any]]:
    prefix = CID_PREFIX + (test_id + "-" if test_id else "")
    return [o for o in deps.alpaca.list_orders("all", SYMBOL) if str(o.get("client_order_id", "")).startswith(prefix)]


def _recover(deps: Deps, cid: str) -> Optional[Dict[str, Any]]:
    """Look an order up by client id after a submission whose outcome is unknown. Two looks, two seconds apart."""
    for i in range(2):
        found = deps.alpaca.order_by_client_id(cid)
        if found:
            return found
        if i == 0:
            deps.sleep(2)
    return None


def _settle(deps: Deps, order: Dict[str, Any]) -> Dict[str, Any]:
    """Drive an order to a terminal state and return the re-read final order. Never assumes a cancel means no fills."""
    order = deps.alpaca.wait_fill(order)
    if order.get("status") in TERMINAL:
        return order
    try:
        deps.alpaca.cancel_order(order["id"])
    except Exception as exc:
        raise Unresolved("order %s is still live and cancel failed (%s); check Alpaca, then run flatten"
                         % (order.get("id"), type(exc).__name__))
    for _ in range(6):
        order = deps.alpaca.get_order(order["id"])  # re-read: a fill may have landed before the cancel did
        if order.get("status") in TERMINAL:
            return order
        deps.sleep(1)
    raise Unresolved("order %s did not reach a final state after cancel; check Alpaca, then run flatten" % order.get("id"))


def _submit(deps: Deps, lock: WorkerLock, side: str, qty: int, limit: float, cid: str) -> Dict[str, Any]:
    """Submit one limit order exactly once and settle it. Recovers by client order id if the outcome is unknown."""
    lock.require_time(ORDER_STEP_MIN_LIFE_S)
    try:
        order = deps.alpaca.submit_limit_order(SYMBOL, qty, side, limit, cid)
    except Exception as exc:
        order = _recover(deps, cid)  # also what stops a duplicate: the broker rejects a reused client id
        if order is None:
            raise Unresolved("%s submission outcome unknown (%s) and Alpaca has no order %s; verify at Alpaca, then run "
                             "flatten (safe when nothing is open)" % (side, type(exc).__name__, cid))
    return _settle(deps, order)


# ------------------------------------------------------------------ reconciliation and records

def _weighted(orders: List[Dict[str, Any]]) -> Tuple[int, float]:
    qty, value = 0, 0.0
    for o in orders:
        q = _qty(o)
        if q <= 0:
            continue
        px = to_float(o.get("filled_avg_price"))
        if px <= 0:
            raise Unresolved("order %s filled %d but Alpaca returned no fill price; refusing to estimate one" % (o.get("id"), q))
        qty, value = qty + q, value + q * px
    return qty, (value / qty if qty else 0.0)


def _check_fills(deps: Deps, orders: List[Dict[str, Any]]) -> str:
    """Compare order data with Alpaca's FILL activities. Returns 'verified', 'mismatch' or 'unverified'."""
    ids = {o["id"] for o in orders if _qty(o) > 0}
    for attempt in range(4):
        try:
            acts = [a for a in deps.alpaca.fill_activities() if a.get("order_id") in ids]
        except Exception:
            acts = []
        seen = {i: [a for a in acts if a.get("order_id") == i] for i in ids}
        if all(seen[i] for i in ids):
            for o in orders:
                if o["id"] not in ids:
                    continue
                q = sum(to_float(a.get("qty")) for a in seen[o["id"]])
                px = sum(to_float(a.get("qty")) * to_float(a.get("price")) for a in seen[o["id"]]) / q if q else 0.0
                if int(q) != _qty(o) or abs(px - to_float(o.get("filled_avg_price"))) > 0.005:
                    return "mismatch"
            return "verified"
        if attempt < 3:
            deps.sleep(3)
    return "unverified"


def _finalize(deps: Deps, log: RunLog, rec: Recorder, test_id: str, exit_reason: str,
              result: Dict[str, Any]) -> Dict[str, Any]:
    """Close the trade ONLY if Alpaca shows no KO position and no open orders; record from actual fills."""
    for i in range(5):
        if _position(deps) == 0:
            break
        if i < 4:
            deps.sleep(2)
    else:
        raise Unresolved("KO position is not zero at Alpaca after the sell; trade NOT marked closed; run flatten")
    if _open_orders(deps):
        raise Unresolved("open orders remain at Alpaca; trade NOT marked closed; check Alpaca, then run flatten")
    orders = _test_orders(deps, test_id)
    buys = [o for o in orders if o.get("side") == "buy"]
    sells = [o for o in orders if o.get("side") == "sell"]
    if any(o.get("status") not in TERMINAL for o in orders):
        raise Unresolved("a test order is not in a final state; trade NOT marked closed")
    bq, bpx = _weighted(buys)
    sq, spx = _weighted(sells)
    if bq < 1 or bq != sq:
        raise Unresolved("bought %d but sold %d according to Alpaca; trade NOT marked closed; run flatten" % (bq, sq))
    check = _check_fills(deps, buys + sells)
    pnl = round((spx - bpx) * bq, 2)
    result.update(filled_qty=bq, buy_price=round(bpx, 4), sell_price=round(spx, 4), pnl=pnl, fill_check=check,
                  buy_order_ids=[o["id"] for o in buys], sell_order_ids=[o["id"] for o in sells])
    if check != "verified":
        # Flat at the broker, but the fills are not confirmed against Alpaca's activity feed. NOT complete: no closed
        # Trades rows, and a non-resolved state that unresolved_tests() reports and flatten can re-verify later.
        rec.state(UNRESOLVED_RECON, reason="fill verification %s" % check, **{k: result[k] for k in ("filled_qty", "buy_price", "sell_price", "pnl", "fill_check")})
        log.report(TEST_TAG, "KO flat at Alpaca but fills %s; NOT recorded as complete" % check, result, level="warn")
        raise Unresolved("account is flat but fill verification is %s; recorded as %s, NOT complete, no closed Trades rows "
                         "written. Compare Alpaca's orders and activity page by hand, then run flatten to re-verify; "
                         "result JSON: %s" % (check, UNRESOLVED_RECON, json.dumps(result, default=str)))
    trades = _read(deps, "Trades")
    news_url, source = result.get("news_url"), result.get("source")
    have = {t.get("side") for t in trades if t.get("trade_id") == test_id}
    common = {"trade_id": test_id, "symbol": SYMBOL, "test": TEST_TAG, "approval_path": APPROVAL_PATH,
              "confidence": "", "news_url": news_url, "source": source, "fill_check": check,
              "reason": "controlled paper-order test (human-approved; not a model decision)"}
    wrote = True
    if "buy" not in have:
        wrote = log.write("Trades", dict(common, side="buy", qty=bq, price=round(bpx, 4), notional=round(bq * bpx, 2),
                                         status="closed", order_id=",".join(o["id"] for o in buys))) and wrote
    if "sell" not in have:
        wrote = log.write("Trades", dict(common, side="sell", qty=bq, price=round(spx, 4), entry_price=round(bpx, 4),
                                         entry_date=str(et_date(deps.now())), exit_reason=exit_reason, pnl=pnl,
                                         pnl_pct=round(spx / bpx - 1, 4) if bpx else 0, status="closed",
                                         order_id=",".join(o["id"] for o in sells))) and wrote
    wrote = log.write("Decisions", {"symbol": SYMBOL, "action": "buy", "confidence": "", "news_url": news_url,
                                    "source": source, "reason": "controlled paper-order test (human-approved; not a model decision)",
                                    "outcome": "ordered %s" % test_id, "test": TEST_TAG}) and wrote
    if not wrote or rec.failed:
        rec.state(UNRESOLVED_RECON, reason="record writes failed", **{k: result[k] for k in ("filled_qty", "pnl", "fill_check")})
        raise Unresolved("flat at Alpaca and fills verified, but %d record write(s) failed so the test is NOT marked complete; "
                         "run flatten to retry the missing rows (existing rows are not duplicated); result JSON: %s"
                         % (max(rec.failed, 1), json.dumps(result, default=str)))
    if not rec.state("complete", **{k: result[k] for k in ("filled_qty", "buy_price", "sell_price", "pnl", "fill_check")}):
        raise Unresolved("trade recorded but the `complete` state could not be written; run flatten to retry; result JSON: %s"
                         % json.dumps(result, default=str))
    log.report(TEST_TAG, "KO round trip complete: %d shares, pnl %.2f, fills verified" % (bq, pnl), result)
    return result


# ------------------------------------------------------------------ run

def run_round_trip(cfg: Config, deps: Deps, fetch_runs: Callable[[], List[Dict[str, Any]]],
                   watchlist: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    now = deps.now()
    log = RunLog(deps.sheets, new_id(), cfg.secrets(), deps.now, deps.sleep)
    watchlist = watchlist or load_watchlist()
    if SYMBOL not in watchlist:
        raise Abort("%s is not on the watchlist" % SYMBOL)
    check_window(now)
    check_chain(fetch_runs, _read(deps, "Reports"), now)
    lock = _new_lock(deps, "paper-test-" + log.run_id)
    status, other = lock.acquire()
    if status != ACQUIRED:
        raise Abort("worker lock %s (%s)" % (status, other))
    try:
        return _round_trip_locked(cfg, deps, log, lock, watchlist)
    finally:
        lock.release()


def _new_lock(deps: Deps, holder: str) -> WorkerLock:
    return WorkerLock(deps.sheets, deps.now, holder, ttl=TEST_LOCK_TTL_S, sleep=deps.sleep, meta={
        "gh_run_id": os.environ.get("GITHUB_RUN_ID", ""), "gh_event": os.environ.get("GITHUB_EVENT_NAME", "")})


def _round_trip_locked(cfg: Config, deps: Deps, log: RunLog, lock: WorkerLock, watchlist: Dict[str, str]) -> Dict[str, Any]:
    acct = check_account(deps)
    state = {t.lower(): _read(deps, t) for t in ("Trades", "Reports")}
    settings = commands.latest_settings(state["reports"])
    if settings["paused"]:
        raise Abort("new entries are paused; the test respects PAUSE")
    active = set(settings["watchlist_subset"] or watchlist)
    if SYMBOL not in active:
        raise Abort("%s is excluded by the current watchlist setting; the test honours it" % SYMBOL)
    stale = unresolved_tests(state["reports"])
    if stale:
        raise Abort("a previous paper test is unresolved (%s); run flatten first. No second test is started." % ", ".join(stale))
    positions = deps.alpaca.positions()
    if any(p.get("symbol") == SYMBOL for p in positions):
        raise Abort("an existing %s position is open; flatten or reconcile first" % SYMBOL)
    if _open_orders(deps):
        raise Abort("open orders exist at the broker")
    if any(t.get("symbol") == SYMBOL for t in open_trades(state["trades"])):
        raise Abort("an open %s trade exists in the Sheet; reconcile first" % SYMBOL)
    price = deps.alpaca.latest_prices([SYMBOL]).get(SYMBOL, 0.0)
    if not price or price <= 0:
        raise Abort("no price for %s" % SYMBOL)
    news = [i for i in deps.news([SYMBOL], deps.now(), lambda s, e: None) if i.symbol == SYMBOL and i.url]
    if not news:
        raise Abort("no real %s filing link available (a news link is required; none will be invented)" % SYMBOL)
    item = news[0]
    today = et_date(deps.now())
    entries_today = sum(1 for t in state["trades"] if t.get("side") == "buy" and t.get("date_et") == str(today)
                        and t.get("test") != TEST_TAG)
    ctx = BuyContext(watchlist=set(watchlist), active=active, open_symbols={p["symbol"] for p in positions},
                     entries_today=entries_today, max_entries=settings["max_entries_per_day"],
                     cash=to_float(acct.get("cash")), portfolio_value=to_float(acct.get("equity")), paused=False,
                     position_values={p["symbol"]: to_float(p.get("market_value")) for p in positions})
    # Controlled approval path: a human approved this run in the GitHub Environment. There is no model score, so the
    # confidence gate is satisfied exactly at the floor (not a fabricated 1.0), every other guardrail runs unchanged,
    # and every record says so. The record's confidence field is left blank.
    verdict = evaluate_buy(SYMBOL, price, item.url, ctx, max(settings["confidence_threshold"], MIN_CONFIDENCE),
                           settings["confidence_threshold"])
    if not verdict.ok:
        raise Abort("guardrail rejected the test buy: " + verdict.reason)
    qty = min(MAX_QTY, verdict.qty)
    limit = round(price * (1 + BUY_PROTECTION), 2)
    if qty * limit > MAX_NOTIONAL:
        raise Abort("worst-case order $%.2f (limit $%.2f x %d) exceeds the $%.0f test cap; not chasing the price"
                    % (qty * limit, limit, qty, MAX_NOTIONAL))

    test_id = new_id()
    rec = Recorder(log, test_id)
    result: Dict[str, Any] = {"test_id": test_id, "symbol": SYMBOL, "requested_qty": qty, "last_price": price,
                              "buy_limit": limit, "news_url": item.url, "source": item.source,
                              "approval_path": APPROVAL_PATH}
    buy_cid = "%s%s-buy" % (CID_PREFIX, test_id)
    rec.state("intent", required=True, buy_client_order_id=buy_cid, qty=qty, limit=limit, news_url=item.url,
              approval_path=APPROVAL_PATH)  # durable BEFORE any order exists

    buy = _submit(deps, lock, "buy", qty, limit, buy_cid)
    bq = _qty(buy)
    if bq < 1:
        if _position(deps) != 0:
            raise Unresolved("buy ended %s with no fills but a KO position exists; run flatten" % buy.get("status"))
        rec.state("aborted_clean", reason="buy not filled (%s)" % buy.get("status"))
        raise Abort("buy not filled (%s) at limit $%.2f; no position was opened, nothing was chased" % (buy.get("status"), limit))
    if bq > qty:
        raise Unresolved("buy reports %d filled but only %d were requested; run flatten" % (bq, qty))
    result.update(buy_order_id=buy.get("id"), buy_filled_qty=bq)
    rec.state("bought", buy_order_id=buy.get("id"), filled_qty=bq, buy_status=buy.get("status"))

    held = _position(deps)
    if _open_orders(deps):
        raise Unresolved("an order is open after the buy settled; not selling on top of it; run flatten")
    sell_qty = min(bq, held, MAX_QTY)
    if held != bq:
        log.report("warn", "KO position %d differs from filled %d; selling only %d" % (held, bq, sell_qty), result, level="warn")
    if sell_qty < 1:
        raise Unresolved("no KO position visible at Alpaca after a %d-share fill; run flatten" % bq)
    sell_price = deps.alpaca.latest_prices([SYMBOL]).get(SYMBOL, 0.0) or price
    sell_limit = round(sell_price * (1 - SELL_PROTECTION), 2)
    rec.state("selling", sell_client_order_id="%s%s-sell-1" % (CID_PREFIX, test_id), qty=sell_qty, limit=sell_limit)
    sell = _submit(deps, lock, "sell", sell_qty, sell_limit, "%s%s-sell-1" % (CID_PREFIX, test_id))
    sq = _qty(sell)
    result.update(sell_order_id=sell.get("id"), sell_filled_qty=sq)
    if sq != bq:
        rec.state("sell_incomplete", sold=sq, bought=bq)
        raise Unresolved("sell incomplete (%d of %d filled, status %s); trade left open; run flatten" % (sq, bq, sell.get("status")))
    return _finalize(deps, log, rec, test_id, "paper_test_manual", result)


# ------------------------------------------------------------------ flatten

def flatten(cfg: Config, deps: Deps, fetch_runs: Callable[[], List[Dict[str, Any]]]) -> Dict[str, Any]:
    """Close what a failed test left behind, from broker state. Sells at most what the test's own orders still hold."""
    log = RunLog(deps.sheets, new_id(), cfg.secrets(), deps.now, deps.sleep)
    check_chain(fetch_runs, _read(deps, "Reports"), deps.now())
    lock = _new_lock(deps, "paper-flatten-" + log.run_id)
    status, other = lock.acquire()
    if status != ACQUIRED:
        raise Abort("worker lock %s (%s)" % (status, other))
    try:
        return _flatten_locked(deps, log, lock)
    finally:
        lock.release()


def _flatten_locked(deps: Deps, log: RunLog, lock: WorkerLock) -> Dict[str, Any]:
    check_account(deps)
    open_orders = _open_orders(deps)
    if any(o.get("symbol") == SYMBOL for o in open_orders):
        raise Abort("open %s order(s) exist at Alpaca (%s); flatten never stacks a second order. Cancel them in Alpaca "
                    "or wait for expiry, then run flatten again" % (SYMBOL, ", ".join(str(o.get("id")) for o in open_orders)))
    held = _position(deps)
    reports = _read(deps, "Reports")
    orders = _test_orders(deps)
    net: Dict[str, int] = {}
    for o in orders:
        tid = str(o.get("client_order_id", ""))[len(CID_PREFIX):].split("-")[0]
        net[tid] = net.get(tid, 0) + (_qty(o) if o.get("side") == "buy" else -_qty(o))
    todo = sorted({t for t, n in net.items() if n != 0} | set(unresolved_tests(reports)))
    if not todo:
        if held:
            raise Abort("%d KO share(s) at Alpaca do not belong to a paper test; flatten refuses to touch them" % held)
        raise Abort("nothing to flatten: no unresolved test, no test shares, no KO position")
    if len(todo) > 1:
        raise Abort("more than one unresolved test (%s); resolve them one at a time in Alpaca" % ", ".join(todo))
    test_id, owned = todo[0], net.get(todo[0], 0)
    rec = Recorder(log, test_id)
    result: Dict[str, Any] = {"test_id": test_id, "symbol": SYMBOL, "via": "flatten", "approval_path": APPROVAL_PATH}
    intents = [r for r in reports if r.get("kind") == "paper_test_state" and test_id in str(r.get("payload"))]
    for r in intents:
        try:
            p = json.loads(r.get("payload") or "{}")
            result.setdefault("news_url", p.get("news_url"))
        except ValueError:
            pass
    if owned < 0:
        raise Unresolved("the test sold %d more than it bought; stop and inspect Alpaca (possible short); flatten will not trade" % -owned)
    if owned == 0:
        if held:
            raise Abort("%d KO share(s) at Alpaca but the test's orders net to zero; not the test's shares; refusing" % held)
        if any(_qty(o) for o in orders if test_id in str(o.get("client_order_id"))):
            return _finalize(deps, log, rec, test_id, "paper_test_flatten", result)  # flat already: just record it
        rec.state("aborted_clean", reason="flatten found no fills and no position for this test")
        return {"flattened_qty": 0, "test_id": test_id, "note": "no fills and nothing held; the test is marked resolved"}
    qty = min(held, owned, MAX_QTY)
    if held > owned:
        log.report("warn", "Alpaca holds %d KO but the test owns %d; selling only %d" % (held, owned, qty), level="warn")
    if qty < 1:
        raise Unresolved("the test owns %d KO but Alpaca shows none held; inspect Alpaca" % owned)
    n_sells = sum(1 for o in orders if o.get("side") == "sell" and test_id in str(o.get("client_order_id")))
    price = deps.alpaca.latest_prices([SYMBOL]).get(SYMBOL, 0.0)
    if not price:
        raise Abort("no price for %s" % SYMBOL)
    limit = round(price * (1 - SELL_PROTECTION), 2)
    cid = "%s%s-sell-%d" % (CID_PREFIX, test_id, n_sells + 1)  # deterministic: a repeat of the same step cannot double-sell
    rec.state("flattening", sell_client_order_id=cid, qty=qty, limit=limit)
    sell = _submit(deps, lock, "sell", qty, limit, cid)
    if _qty(sell) != qty:
        rec.state("sell_incomplete", sold=_qty(sell), wanted=qty)
        raise Unresolved("flatten sell incomplete (%d of %d filled, %s); run flatten again" % (_qty(sell), qty, sell.get("status")))
    return _finalize(deps, log, rec, test_id, "paper_test_flatten", result)


# ------------------------------------------------------------------ entry point

def _refuse(name: str) -> Callable[..., Any]:
    def f(*a: Any, **k: Any) -> Any:
        raise RuntimeError("%s is not available in the paper-order test (no email, no model)" % name)
    return f


def load_paper_config() -> Config:
    """Config for the test. Model and mail credentials are deliberately NOT provided; placeholders satisfy the schema."""
    env = dict(os.environ)
    for k in ("GEMINI_API_KEY", "GEMINI_MODEL", "MAIL_ADDRESS", "MAIL_APP_PASSWORD"):
        env.setdefault(k, "unused")
    return load_config(env)


def build_paper_deps(cfg: Config) -> Deps:
    deps = build_deps(cfg)
    return Deps(sheets=deps.sheets, alpaca=deps.alpaca, llm=_refuse("the model"), news=deps.news,
                mail_fetch=_refuse("mail"), mail_mark_seen=_refuse("mail"), mail_send=_refuse("mail"))


def main(argv: Optional[List[str]] = None, fetch_runs: Callable[[], List[Dict[str, Any]]] = github_fetch_runs,
         fetch_env: Callable[[], Dict[str, Any]] = github_fetch_environment) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("action", choices=("run", "flatten"))
    ap.add_argument("--confirm", default="")
    args = ap.parse_args(argv)
    try:
        check_inputs(args.action, args.confirm)
        cfg = load_paper_config()
        assert_paper_url(cfg.alpaca_base_url)
        print("Environment protection OK (%s)" % check_environment_protection(fetch_env))
        deps = build_paper_deps(cfg)
        out = run_round_trip(cfg, deps, fetch_runs) if args.action == "run" else flatten(cfg, deps, fetch_runs)
        print(json.dumps(out, default=str))
        return 0
    except Unresolved as exc:
        print("UNRESOLVED (exit 2): %s\nAn order or position may exist at Alpaca, or a record is missing. Check Alpaca "
              "(orders, positions), then run the flatten action." % redact(str(exc), []), file=sys.stderr)
        return 2
    except (Abort, ConfigError, GuardrailError) as exc:
        print("ABORTED (exit 1): " + redact(str(exc), []), file=sys.stderr)
        return getattr(exc, "exit_code", 1)
    except LockLost as exc:
        print("UNRESOLVED (exit 2): lock lifetime guard stopped the run: %s. Check Alpaca, then run flatten." % exc,
              file=sys.stderr)
        return 2
    except Exception as exc:  # never hide the cause, but always say what to do next
        print("UNEXPECTED FAILURE (exit 2): %s: %s\nThe full traceback follows. An order or position MAY exist at Alpaca: "
              "check orders and positions, then run the flatten action (it is safe when nothing is open)."
              % (type(exc).__name__, redact(str(exc), [])), file=sys.stderr)
        traceback.print_exc()
        return 2


if __name__ == "__main__":
    sys.exit(main())
