"""Daily evening report: plain text, one screen."""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

TARGET_TRADES = 20


def _money(v: float) -> str:
    return ("-$%s" if v < 0 else "$%s") % format(abs(v), ",.2f")


def build_report(d: Dict[str, Any]) -> Tuple[str, str]:
    """d: report_date, buys, sells, open_positions, equity, completed, cost, skipped, quiet_reasons, paused."""
    buys: List[Dict[str, Any]] = d["buys"]
    sells: List[Dict[str, Any]] = d["sells"]
    L = []
    quiet = not buys and not sells
    L.append("Anchorline pilot report for US trading day %s (paper trading, not investment advice)" % d["report_date"])
    L.append("")
    if quiet:
        L.append("No trades today.")
    L.append("TRADES PLACED" if buys else "NEW ENTRIES: none")
    for b in buys:
        L.append("- BUY %s x%s @ %s | %s" % (b["symbol"], b["qty"], _money(float(b["price"])), b["reason"]))
        L.append("  news: %s" % b["news_url"])
    if not buys:
        why = d["quiet_reasons"] or ["no item passed the rules"]
        if d.get("paused"):
            why = ["new entries are paused"] + why
        L.append("  Why: " + "; ".join(why[:4]))
    L.append("")
    L.append("EXITS" if sells else "EXITS: none")
    for s in sells:
        pnl = float(s.get("pnl") or 0)
        L.append("- SELL %s x%s @ %s (%s) P&L %s (%.1f%%)" % (
            s["symbol"], s["qty"], _money(float(s["price"])), s.get("exit_reason", ""), _money(pnl),
            float(s.get("pnl_pct") or 0) * 100))
    L.append("")
    L.append("OPEN POSITIONS" if d["open_positions"] else "OPEN POSITIONS: none")
    for p in d["open_positions"]:
        L.append("- %s x%s, unrealised %s" % (p["symbol"], p["qty"], _money(float(p.get("unrealized_pl", 0)))))
    L.append("")
    equity = float(d["equity"])
    L.append("Portfolio value: %s (%s vs $100,000 start)" % (_money(equity), _money(equity - 100000)))
    L.append("Completed trades: %d of %d target" % (d["completed"], TARGET_TRADES))
    L.append("Cost of the day: %s" % _money(float(d["cost"])))
    if d["skipped"]:
        L.append("")
        L.append("SKIPPED ITEMS")
        for sym, reason in d["skipped"][:8]:
            L.append("- %s: %s" % (sym, reason))
    subject = "Anchorline report %s: %s" % (
        d["report_date"], "No trades today" if quiet else "%d bought, %d sold" % (len(buys), len(sells)))
    return subject, "\n".join(L)
