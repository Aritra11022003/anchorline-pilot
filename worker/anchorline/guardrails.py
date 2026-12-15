"""Hard rules. Pure functions, no I/O. They run after Gemini and before every order.

None of these values can be changed by email or by the model.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from typing import Dict, Iterable, Optional, Set

PAPER_URL = "https://paper-api.alpaca.markets"
TRADE_USD = 5000.0  # 5% of $100,000
MAX_POSITION_PCT = 0.10
MIN_CASH = 20000.0
MAX_ENTRIES_PER_DAY = 4
STOP_LOSS_PCT = -0.08
HOLD_TRADING_DAYS = 3
MIN_CONFIDENCE = 0.6  # floor; email may raise the threshold but never lower it below this


class GuardrailError(Exception):
    pass


def assert_paper_url(url: str) -> str:
    """Refuse anything but the Alpaca paper endpoint."""
    cleaned = (url or "").strip().rstrip("/")
    if cleaned != PAPER_URL:
        raise GuardrailError("ALPACA_BASE_URL must be exactly %s" % PAPER_URL)
    return cleaned


@dataclass
class BuyContext:
    watchlist: Set[str]  # the fixed watchlist file
    active: Set[str]  # soft subset chosen by email (subset of watchlist)
    open_symbols: Set[str]
    entries_today: int
    max_entries: int  # soft setting, capped by MAX_ENTRIES_PER_DAY
    cash: float
    portfolio_value: float
    paused: bool = False
    position_values: Dict[str, float] = field(default_factory=dict)


@dataclass
class Verdict:
    ok: bool
    qty: int = 0
    reason: str = ""


def evaluate_buy(symbol: str, price: float, news_url: Optional[str], ctx: BuyContext,
                 confidence: float = 1.0, threshold: float = MIN_CONFIDENCE) -> Verdict:
    symbol = (symbol or "").upper()
    if confidence < max(threshold, MIN_CONFIDENCE):
        return Verdict(False, reason="confidence %.2f below threshold" % confidence)
    if symbol not in ctx.watchlist:
        return Verdict(False, reason="symbol not on watchlist")
    if symbol not in ctx.active:
        return Verdict(False, reason="symbol excluded by current watchlist setting")
    if not news_url or not str(news_url).strip():
        return Verdict(False, reason="no news link")
    if ctx.paused:
        return Verdict(False, reason="new entries paused")
    if not price or price <= 0:
        return Verdict(False, reason="no valid price")
    limit = min(MAX_ENTRIES_PER_DAY, ctx.max_entries)
    if ctx.entries_today >= limit:
        return Verdict(False, reason="daily entry limit reached (%d)" % limit)
    if symbol in ctx.open_symbols:
        return Verdict(False, reason="position already open in symbol")
    qty = int(math.floor(TRADE_USD / price))
    if qty < 1:
        return Verdict(False, reason="price too high for a $5,000 order")
    notional = qty * price
    if ctx.cash - notional < MIN_CASH:
        return Verdict(False, reason="would take cash below $20,000 reserve")
    exposure = ctx.position_values.get(symbol, 0.0) + notional
    if exposure > MAX_POSITION_PCT * ctx.portfolio_value:
        return Verdict(False, reason="would exceed 10% of portfolio in one stock")
    return Verdict(True, qty=qty)


def sessions_elapsed(entry_date: date, today: date, sessions: Iterable[date]) -> int:
    return sum(1 for d in sessions if entry_date < d <= today)


def exit_reason(
    entry_price: float,
    price: float,
    entry_date: date,
    today: date,
    sessions: Iterable[date],
) -> Optional[str]:
    """Return 'stop_loss', 'time_exit' or None. Stop-loss wins if both apply."""
    if entry_price > 0 and round(price / entry_price - 1.0, 9) <= STOP_LOSS_PCT:
        return "stop_loss"
    if sessions_elapsed(entry_date, today, sessions) >= HOLD_TRADING_DAYS:
        return "time_exit"
    return None
