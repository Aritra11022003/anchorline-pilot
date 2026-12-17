"""Entry point: `python -m anchorline.main trade|report`. Stateless; all state lives in Google Sheets."""
from __future__ import annotations

import json
import sys
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from . import commands, gemini, learning, news
from .alpaca import Alpaca
from .config import Config, ConfigError, load_config, load_watchlist
from .guardrails import MIN_CONFIDENCE, BuyContext, GuardrailError, evaluate_buy, exit_reason
from .lock import ACQUIRED, WorkerLock
from .mail import fetch_unseen, mark_seen, send_mail
from .report import build_report
from .sheets import SheetsClient
from .util import ET, RunLog, et_date, new_id, redact, to_float, utcnow


@dataclass
class Deps:
    sheets: Any
    alpaca: Any
    llm: Callable[[str], gemini.GeminiResult]
    news: Callable[[List[str], datetime, Callable[[str, Exception], None]], List[news.NewsItem]]
    mail_fetch: Callable[[], list]
    mail_mark_seen: Callable[[list], None]
    mail_send: Callable[..., None]
    now: Callable[[], datetime] = utcnow
    sleep: Callable[[float], None] = time.sleep


def build_deps(cfg: Config) -> Deps:
    names = load_watchlist()
    return Deps(
        sheets=SheetsClient(cfg.apps_script_url, cfg.apps_script_token),
        alpaca=Alpaca(cfg.alpaca_key_id, cfg.alpaca_secret_key, cfg.alpaca_base_url),
        llm=lambda prompt: gemini.generate(cfg.gemini_api_key, cfg.gemini_model, prompt),
        news=lambda syms, now, on_err: news.collect(syms, names, cfg.sec_contact, now, on_err),
        mail_fetch=lambda: fetch_unseen(cfg.mail_address, cfg.mail_app_password),
        mail_mark_seen=lambda uids: mark_seen(cfg.mail_address, cfg.mail_app_password, uids),
        mail_send=lambda to, subject, body, in_reply_to=None: send_mail(
            cfg.mail_address, cfg.mail_app_password, to, subject, body, in_reply_to),
    )


def _payload(row: Dict[str, Any]) -> Dict[str, Any]:
    try:
        return json.loads(row.get("payload") or "{}")
    except ValueError:
        return {}


def open_trades(trade_rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    closed = {r.get("trade_id") for r in trade_rows if r.get("side") == "sell"}
    return [r for r in trade_rows if r.get("side") == "buy" and r.get("trade_id") not in closed]


def _llm_call(cfg: Config, deps: Deps, log: RunLog, prompt: str, purpose: str) -> Optional[gemini.GeminiResult]:
    ok, res = log.step("gemini_" + purpose, lambda: deps.llm(prompt))
    if not ok:
        return None
    log.write("Costs", {
        "service": "gemini", "purpose": purpose, "model": cfg.gemini_model,
        "tokens_in": res.tokens_in, "tokens_out": res.tokens_out,
        "cost_usd": gemini.cost_usd(res, cfg.gemini_price_in_per_m, cfg.gemini_price_out_per_m),
    })
    return res


# ---------------------------------------------------------------- inbox

def process_inbox(cfg: Config, deps: Deps, log: RunLog, reports: List[Dict[str, Any]],
                  settings: Dict[str, Any], watchlist: Dict[str, str]) -> Dict[str, Any]:
    ok, mails = log.step("imap_read", deps.mail_fetch)
    if not ok:
        return settings
    done_ids = {_payload(r).get("message_id") for r in reports if r.get("kind") == "email_seen"}
    handled, ignored = [], 0
    for m in mails:
        handled.append(m.uid)
        if m.from_addr != cfg.command_from or m.auth_failed:
            ignored += 1
            continue
        if m.message_id in done_ids:
            continue
        parsed = commands.parse_text(m.subject, m.body)
        if not parsed.recognised:
            res = _llm_call(cfg, deps, log, gemini.build_extract_prompt(m.subject, m.body), "email_extract")
            if res:
                try:
                    data = json.loads(res.text)
                    parsed = commands.from_extraction(data if isinstance(data, dict) else {})
                except ValueError:
                    log.report("email_rejected", "could not read the model's extraction", level="warn")
        new, applied, rejected = commands.apply_changes(settings, parsed, set(watchlist))
        if not applied and not rejected:
            rejected = ["no recognised command or setting; supported: PAUSE, RESUME, max entries per day, "
                        "confidence threshold, watchlist, report time"]
        if applied:
            settings = new
            log.report("setting", "; ".join(applied), settings)
        log.report("email_seen", "subject: %s" % m.subject[:80],
                   {"message_id": m.message_id, "applied": applied, "rejected": rejected})
        lines = ["Applied:"] + ["- " + a for a in applied] if applied else ["Nothing was changed."]
        if rejected:
            lines += ["", "Not applied:"] + ["- " + r for r in rejected]
        lines += ["", "Current settings: " + json.dumps(settings)]
        log.step("smtp_reply", lambda: deps.mail_send(
            cfg.command_from, "Re: " + m.subject, "\n".join(lines), in_reply_to=m.message_id or None))
    if ignored:
        log.report("email_ignored", "%d email(s) from other senders ignored" % ignored)
    if handled:
        log.step("imap_mark_seen", lambda: deps.mail_mark_seen(handled))
    return settings


# ---------------------------------------------------------------- trading

def _decision_row(d: Dict[str, Any], source: str, outcome: str, **extra: Any) -> Dict[str, Any]:
    row = {"symbol": d["symbol"], "action": d["action"], "confidence": d["confidence"],
           "reason": d["reason"], "news_url": d["news_url"], "source": source, "outcome": outcome}
    row.update(extra)
    return row


def entries_step(cfg: Config, deps: Deps, log: RunLog, state: Dict[str, Any], settings: Dict[str, Any],
                 watchlist: Dict[str, str], account: Dict[str, Any], positions: List[Dict[str, Any]],
                 today: date, sources: Dict[str, Any]) -> None:
    def quiet(reason: str) -> None:
        log.write("Decisions", {"symbol": "", "action": "no_trade", "reason": reason, "outcome": "no_trade"})

    if settings["paused"]:
        return quiet("new entries are paused by PAUSE command")
    active = set(settings["watchlist_subset"] or watchlist)
    held = {p["symbol"] for p in positions} | {t["symbol"] for t in open_trades(state["trades"])}
    entries_today = sum(1 for t in state["trades"] if t.get("side") == "buy" and t.get("date_et") == str(today))
    limit = min(settings["max_entries_per_day"], 4)
    if entries_today >= limit:
        return quiet("daily entry limit reached (%d)" % limit)

    ok, items = log.step("news", lambda: deps.news(sorted(active), deps.now(), lambda w, e: log.report(
        "warn", "news source %s failed: %s" % (w, redact(str(e), cfg.secrets())), level="warn")))
    if not ok:
        return quiet("news unavailable; no trade on partial data")
    seen = {r.get("news_url") for r in state["decisions"]}
    items = [i for i in items if i.url not in seen and i.symbol not in held][:40]
    if not items:
        return quiet("no new qualifying filings in the last 48 hours")
    url_source = {i.url: i for i in items}
    url_source.update({h["url"]: i for i in items for h in i.headlines})

    prompt = gemini.build_prompt(
        items, watchlist, learning.trust_map(state["sources"]),
        [{"symbol": p["symbol"], "unrealized_pl_pct": round(to_float(p.get("unrealized_plpc")) * 100, 2)}
         for p in positions], settings["confidence_threshold"], limit - entries_today)
    res = _llm_call(cfg, deps, log, prompt, "trade_proposal")
    if res is None:
        return quiet("Gemini unavailable; run skipped")
    try:
        decisions = gemini.parse_decisions(res.text, set(watchlist))
    except gemini.DecisionError as exc:
        log.report("error", "invalid Gemini JSON, run skipped: %s" % exc, level="error")
        return quiet("invalid Gemini response; run skipped, no trade")

    buys = sorted((d for d in decisions if d["action"] == "buy"), key=lambda d: -d["confidence"])
    for d in decisions:
        if d["action"] != "buy":
            src = url_source.get(d["news_url"])
            log.write("Decisions", _decision_row(d, src.source if src else "", "not_a_buy"))
    prices: Dict[str, float] = {}
    if buys:
        ok, prices = log.step("alpaca_prices", lambda: deps.alpaca.latest_prices(sorted({b["symbol"] for b in buys})))
        prices = prices if ok else {}

    cash, equity = to_float(account.get("cash")), to_float(account.get("equity"))
    placed = 0
    reasons: List[str] = []
    hits: List[str] = []
    for d in buys:
        item = url_source.get(d["news_url"])
        src = item.source if item else ""
        floor = max(settings["confidence_threshold"], MIN_CONFIDENCE)
        if d["symbol"] not in watchlist:
            outcome = "rejected: symbol not on watchlist"
        elif item is None or item.symbol != d["symbol"]:
            outcome = "rejected: news link not among fetched items for this symbol"
        elif d["confidence"] < floor:
            outcome = "rejected: confidence %.2f below threshold %.2f" % (d["confidence"], floor)
        else:
            ctx = BuyContext(
                watchlist=set(watchlist), active=active, open_symbols=held, entries_today=entries_today,
                max_entries=settings["max_entries_per_day"], cash=cash, portfolio_value=equity,
                paused=settings["paused"],
                position_values={p["symbol"]: to_float(p.get("market_value")) for p in positions})
            v = evaluate_buy(d["symbol"], prices.get(d["symbol"], 0.0), d["news_url"], ctx,
                             d["confidence"], settings["confidence_threshold"])
            if not v.ok:
                outcome = "rejected: " + v.reason
                hits.append("%s: %s" % (d["symbol"], v.reason))
            elif cfg.dry_run:
                outcome = "dry_run: would buy %d" % v.qty
                cash -= v.qty * prices[d["symbol"]]
                held.add(d["symbol"])
                entries_today += 1
                placed += 1
            else:
                outcome = _place_buy(deps, log, d, src, v.qty, prices[d["symbol"]])
                if outcome.startswith("ordered"):
                    cash -= v.qty * prices[d["symbol"]]
                    held.add(d["symbol"])
                    entries_today += 1
                    placed += 1
        if not (outcome.startswith("ordered") or outcome.startswith("dry_run")):
            reasons.append("%s %s" % (d["symbol"], outcome.replace("rejected: ", "")))
        log.write("Decisions", _decision_row(d, src, outcome))
    mentioned = {d["news_url"] for d in decisions}
    for i in items:
        if i.url not in mentioned:
            log.write("Decisions", {"symbol": i.symbol, "action": "skip", "confidence": "", "news_url": i.url,
                                    "source": i.source, "reason": "not selected by the model", "outcome": "not_a_buy"})
    if hits:
        body = "A buy proposed by the model was blocked by a hard guardrail:\n" + "\n".join("- " + h for h in hits)
        log.step("smtp_guardrail_alert", lambda: deps.mail_send(cfg.command_from, "Anchorline guardrail alert", body))
    if placed == 0:
        quiet("no buy passed: " + ("; ".join(reasons[:4]) if reasons else "model proposed no buys"))


def _place_buy(deps: Deps, log: RunLog, d: Dict[str, Any], source: str, qty: int, est_price: float) -> str:
    trade_id = new_id()
    ok, order = log.step("alpaca_buy_" + d["symbol"], lambda: deps.alpaca.wait_fill(
        deps.alpaca.submit_market_order(d["symbol"], qty, "buy", "%s-%s-buy" % (log.run_id, d["symbol"]))))
    if not ok:
        return "order_failed"
    if order.get("status") != "filled":
        log.step("alpaca_cancel_" + d["symbol"], lambda: deps.alpaca.cancel_order(order["id"]))
    fqty = int(to_float(order.get("filled_qty")))
    if fqty < 1:
        return "order_failed: not filled (%s)" % order.get("status")
    price = to_float(order.get("filled_avg_price")) or est_price
    log.write("Trades", {
        "trade_id": trade_id, "symbol": d["symbol"], "side": "buy", "qty": fqty, "price": price,
        "notional": round(fqty * price, 2), "reason": d["reason"], "news_url": d["news_url"], "source": source,
        "confidence": d["confidence"], "status": "open", "order_id": order.get("id"),
        "order_status": order.get("status")})
    return "ordered %s" % trade_id


def exits_step(cfg: Config, deps: Deps, log: RunLog, state: Dict[str, Any], positions: List[Dict[str, Any]],
               today: date, sources: Dict[str, Any]) -> None:
    opens = open_trades(state["trades"])
    if not opens:
        return
    by_symbol = {p["symbol"]: p for p in positions}
    first = min(date.fromisoformat(t["date_et"]) for t in opens)
    ok, sessions = log.step("alpaca_calendar", lambda: deps.alpaca.sessions(first, today))
    if not ok:
        return
    for t in opens:
        pos = by_symbol.get(t["symbol"])
        if pos is None:
            log.write("Trades", {"trade_id": t["trade_id"], "symbol": t["symbol"], "side": "sell", "qty": 0,
                                 "price": 0, "exit_reason": "missing_at_broker", "status": "closed",
                                 "source": t.get("source"), "news_url": t.get("news_url")})
            log.report("warn", "%s is open in Trades but not at the broker; closed without P&L" % t["symbol"], level="warn")
            continue
        entry_px, px = to_float(pos.get("avg_entry_price")), to_float(pos.get("current_price"))
        why = exit_reason(entry_px, px, date.fromisoformat(t["date_et"]), today, sessions)
        if not why:
            continue
        qty = int(to_float(pos.get("qty")))
        if cfg.dry_run:
            log.report("dry_run", "would sell %s x%d (%s)" % (t["symbol"], qty, why))
            continue
        ok, order = log.step("alpaca_sell_" + t["symbol"], lambda: deps.alpaca.wait_fill(
            deps.alpaca.submit_market_order(t["symbol"], qty, "sell", "%s-%s-sell" % (log.run_id, t["symbol"]))))
        if not ok:
            continue
        if order.get("status") != "filled":
            log.step("alpaca_cancel_" + t["symbol"], lambda: deps.alpaca.cancel_order(order["id"]))
            log.report("warn", "sell of %s not fully filled (%s); position kept, retried next run" % (
                t["symbol"], order.get("status")), level="warn")
            continue
        fill = to_float(order.get("filled_avg_price")) or px
        pnl = round((fill - entry_px) * qty, 2)
        log.write("Trades", {
            "trade_id": t["trade_id"], "symbol": t["symbol"], "side": "sell", "qty": qty, "price": fill,
            "entry_price": entry_px, "entry_date": t["date_et"], "exit_reason": why, "pnl": pnl,
            "pnl_pct": round(fill / entry_px - 1, 4) if entry_px else 0, "status": "closed",
            "reason": t.get("reason"), "news_url": t.get("news_url"), "source": t.get("source"),
            "order_id": order.get("id")})
        if t.get("source"):
            log.write("Sources", learning.after_close(sources, t["source"], pnl > 0))


# ---------------------------------------------------------------- run modes

def run_trade(cfg: Config, deps: Deps) -> int:
    watchlist = load_watchlist()
    log = RunLog(deps.sheets, new_id(), cfg.secrets(), deps.now, deps.sleep)
    ok, clock = log.step("alpaca_clock", deps.alpaca.clock)
    if not ok:
        return 0
    if not clock.get("is_open"):
        return _trade_pass(cfg, deps, log, watchlist, clock)
    # Market hours: take the worker lock so nothing else (for example the paper-order test) acts on the account
    # while this pass reads state and may place orders. Held or unknown means skip this pass, never proceed.
    lock = WorkerLock(deps.sheets, deps.now, "trade-" + log.run_id, sleep=deps.sleep)
    status, other = lock.acquire()
    if status != ACQUIRED:
        print("Worker lock %s (%s); skipping this pass." % (status, other))
        return 0
    try:
        return _trade_pass(cfg, deps, log, watchlist, clock)
    finally:
        lock.release()


def _trade_pass(cfg: Config, deps: Deps, log: RunLog, watchlist: Dict[str, str], clock: Dict[str, Any]) -> int:
    ok, state = log.step("read_sheets", lambda: {t.lower(): deps.sheets.read(t) for t in
                                                 ("Trades", "Decisions", "Sources", "Reports")})
    if not ok:
        print("Sheets unavailable; no partial-data run.", file=sys.stderr)
        return 0
    settings = commands.latest_settings(state["reports"])
    settings = process_inbox(cfg, deps, log, state["reports"], settings, watchlist)
    if not clock.get("is_open"):
        print("Market closed; nothing to trade.")
        return 0
    if _pass_too_recent(cfg, deps, state["reports"]):
        return 0
    _warn_if_passes_were_missed(deps, log, state["reports"])

    ok, account = log.step("alpaca_account", deps.alpaca.account)
    ok2, positions = log.step("alpaca_positions", deps.alpaca.positions)
    if not (ok and ok2):
        return 0
    today = et_date(deps.now())
    sources = learning.current_sources(state["sources"])
    entries_step(cfg, deps, log, state, settings, watchlist, account, positions, today, sources)
    exits_step(cfg, deps, log, state, positions, today, sources)

    if not cfg.dry_run:
        _, account = log.step("alpaca_account", deps.alpaca.account)
        _, positions = log.step("alpaca_positions", deps.alpaca.positions)
    if account and positions is not None:
        log.report("snapshot", "equity %s cash %s" % (account.get("equity"), account.get("cash")), {
            "equity": to_float(account.get("equity")), "cash": to_float(account.get("cash")),
            "positions": [{"symbol": p["symbol"], "qty": p["qty"], "unrealized_pl": p.get("unrealized_pl"),
                           "market_value": p.get("market_value")} for p in positions]})
    log.report("run", "run complete" + (" (DRY_RUN)" if cfg.dry_run else ""), {"dry_run": cfg.dry_run})
    return 0


MISSED_PASS_WARN_MIN = 75  # passes are 30 minutes apart; the dashboard calls the data stale at this age


def _last_run_ts(reports: List[Dict[str, Any]]) -> Optional[datetime]:
    best: Optional[datetime] = None
    for r in reports:
        if r.get("kind") == "run":
            try:
                t = datetime.strptime(str(r.get("ts")), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            except ValueError:
                continue
            if best is None or t > best:
                best = t
    return best


def _pass_too_recent(cfg: Config, deps: Deps, reports: List[Dict[str, Any]]) -> bool:
    """Scheduled runs set TRADE_MIN_GAP_S so a slot the chain (or an earlier run) just covered is not run twice."""
    if cfg.min_gap_s <= 0:
        return False
    last = _last_run_ts(reports)
    if last is None:
        return False
    age = (deps.now() - last).total_seconds()
    if age < cfg.min_gap_s:
        print("Last worker pass finished %d s ago (< %d s); this slot is already covered." % (age, cfg.min_gap_s))
        return True
    return False


def _warn_if_passes_were_missed(deps: Deps, log: RunLog, reports: List[Dict[str, Any]]) -> None:
    """Missed-run handling: a run cannot see a run that never started, but the next one can say so on the record."""
    last = _last_run_ts(reports)
    if last is None or et_date(last) != et_date(deps.now()):
        return  # first pass of the day (or no history): nothing was missed yet
    age_min = (deps.now() - last).total_seconds() / 60
    if age_min > MISSED_PASS_WARN_MIN:
        log.report("warn", "worker passes were missed: the previous pass finished %d minutes ago" % age_min,
                   {"minutes_since_last_run": round(age_min)}, level="warn")


def run_report(cfg: Config, deps: Deps, force: bool = False) -> int:
    log = RunLog(deps.sheets, new_id(), cfg.secrets(), deps.now, deps.sleep)
    ok, state = log.step("read_sheets", lambda: {t.lower(): deps.sheets.read(t) for t in
                                                 ("Trades", "Decisions", "Reports", "Costs")})
    if not ok:
        return 0
    settings = commands.latest_settings(state["reports"])
    now = deps.now()
    if not force and now.hour != settings["report_hour_utc"]:
        print("Not the configured report hour (%d UTC); nothing to send." % settings["report_hour_utc"])
        return 0
    today = et_date(now)
    ok, sessions = log.step("alpaca_calendar", lambda: deps.alpaca.sessions(today - timedelta(days=10), today))
    if not ok or not sessions:
        return 0
    now_et = now.astimezone(ET)
    done = [s for s in sessions if s < today or (s == today and now_et.hour >= 16)]
    rdate = str(max(done))
    if any(r.get("kind") == "daily" and _payload(r).get("report_date") == rdate for r in state["reports"]):
        print("Report for %s already sent." % rdate)
        return 0

    on_day = lambda rows: [r for r in rows if r.get("date_et") == rdate]  # noqa: E731
    trades = on_day(state["trades"])
    snaps = [r for r in state["reports"] if r.get("kind") == "snapshot"]
    snap = _payload(snaps[-1]) if snaps else {}
    decisions = on_day(state["decisions"])
    skipped = [(r["symbol"], r.get("outcome", "").replace("rejected: ", "") + " | " + str(r.get("reason", ""))[:90])
               for r in decisions if r.get("symbol") and r.get("action") == "buy"
               and not str(r.get("outcome", "")).startswith(("ordered", "dry_run"))]
    quiet_reasons = list(dict.fromkeys(r["reason"] for r in decisions if r.get("action") == "no_trade"))
    subject, body = build_report({
        "report_date": rdate,
        "buys": [t for t in trades if t.get("side") == "buy"],
        "sells": [t for t in trades if t.get("side") == "sell"],
        "open_positions": snap.get("positions", []),
        "equity": snap.get("equity", 100000),
        "completed": sum(1 for t in state["trades"] if t.get("side") == "sell" and t.get("exit_reason") != "missing_at_broker"),
        "cost": sum(to_float(c.get("cost_usd")) for c in on_day(state["costs"])),
        "skipped": skipped, "quiet_reasons": quiet_reasons, "paused": settings["paused"],
    })
    ok, _ = log.step("smtp_report", lambda: deps.mail_send(cfg.report_to, subject, body))
    if ok:
        log.report("daily", subject, {"report_date": rdate, "body": body})
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] not in ("trade", "report"):
        print("usage: python -m anchorline.main trade|report [--force]", file=sys.stderr)
        return 2
    try:
        cfg = load_config()
    except (ConfigError, GuardrailError) as exc:
        print("Configuration error: %s" % exc, file=sys.stderr)
        return 2
    try:
        deps = build_deps(cfg)
        if args[0] == "trade":
            return run_trade(cfg, deps)
        return run_report(cfg, deps, force="--force" in args)
    except Exception as exc:  # last resort: log and exit cleanly, no order is placed here
        msg = redact("unexpected %s: %s" % (type(exc).__name__, exc), cfg.secrets())
        print(msg, file=sys.stderr)
        try:
            RunLog(SheetsClient(cfg.apps_script_url, cfg.apps_script_token), new_id(), cfg.secrets()).report(
                "error", msg, {"step": "top_level"}, level="error")
        except Exception:
            pass
        return 0


if __name__ == "__main__":
    sys.exit(main())
