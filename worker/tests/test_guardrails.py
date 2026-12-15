from datetime import date

import pytest

from anchorline.config import ConfigError, load_config
from anchorline.guardrails import (BuyContext, GuardrailError, assert_paper_url, evaluate_buy, exit_reason)

WL = {"AAPL", "MSFT", "NVDA", "AMZN", "GOOGL"}
URL = "https://example.com/8k"


def ctx(**kw):
    base = dict(watchlist=set(WL), active=set(WL), open_symbols=set(), entries_today=0, max_entries=4,
                cash=100000.0, portfolio_value=100000.0)
    base.update(kw)
    return BuyContext(**base)


def test_buy_sizing_is_floor_of_5000_over_price():
    v = evaluate_buy("AAPL", 187.3, URL, ctx())
    assert v.ok and v.qty == 26


def test_position_cap_10_percent():
    # existing exposure plus a $5,000 order passes only up to 10% of portfolio value
    ok = evaluate_buy("AAPL", 100.0, URL, ctx(position_values={"AAPL": 4000.0}))
    assert ok.ok
    bad = evaluate_buy("AAPL", 100.0, URL, ctx(position_values={"AAPL": 6000.0}))
    assert not bad.ok and "10%" in bad.reason
    # small portfolio: $5,000 is more than 10% of $40,000
    small = evaluate_buy("AAPL", 100.0, URL, ctx(portfolio_value=40000.0))
    assert not small.ok and "10%" in small.reason


def test_cash_reserve_never_below_20k():
    assert evaluate_buy("AAPL", 100.0, URL, ctx(cash=25000.0)).ok  # leaves exactly 20,000
    v = evaluate_buy("AAPL", 100.0, URL, ctx(cash=24999.0))
    assert not v.ok and "reserve" in v.reason


def test_four_entries_per_day_limit():
    assert evaluate_buy("AAPL", 100.0, URL, ctx(entries_today=3)).ok
    v = evaluate_buy("AAPL", 100.0, URL, ctx(entries_today=4))
    assert not v.ok and "limit" in v.reason


def test_soft_entry_limit_cannot_exceed_hard_limit():
    v = evaluate_buy("AAPL", 100.0, URL, ctx(entries_today=4, max_entries=99))
    assert not v.ok
    assert not evaluate_buy("AAPL", 100.0, URL, ctx(entries_today=2, max_entries=2)).ok


def test_watchlist_enforced():
    v = evaluate_buy("ZZZZ", 100.0, URL, ctx())
    assert not v.ok and "watchlist" in v.reason
    v = evaluate_buy("MSFT", 100.0, URL, ctx(active={"AAPL"}))
    assert not v.ok


def test_news_link_required():
    for link in (None, "", "   "):
        v = evaluate_buy("AAPL", 100.0, link, ctx())
        assert not v.ok and "news link" in v.reason


def test_one_position_per_symbol_and_pause():
    assert not evaluate_buy("AAPL", 100.0, URL, ctx(open_symbols={"AAPL"})).ok
    assert not evaluate_buy("AAPL", 100.0, URL, ctx(paused=True)).ok


def test_three_trading_day_exit():
    entry = date(2026, 12, 14)  # Monday
    sessions = [date(2026, 12, d) for d in (14, 15, 16, 17, 18)]
    assert exit_reason(100, 101, entry, date(2026, 12, 16), sessions) is None
    assert exit_reason(100, 101, entry, date(2026, 12, 17), sessions) == "time_exit"


def test_three_trading_days_skip_weekend():
    entry = date(2026, 12, 17)  # Thursday
    sessions = [date(2026, 12, d) for d in (17, 18, 21, 22)]
    assert exit_reason(100, 100, entry, date(2026, 12, 21), sessions) is None  # only 2 sessions elapsed
    assert exit_reason(100, 100, entry, date(2026, 12, 22), sessions) == "time_exit"


def test_stop_loss_at_minus_8_percent():
    entry, today = date(2026, 12, 14), date(2026, 12, 15)
    sessions = [entry, today]
    assert exit_reason(100, 92.01, entry, today, sessions) is None
    assert exit_reason(100, 92.0, entry, today, sessions) == "stop_loss"
    assert exit_reason(100, 80.0, entry, today, sessions) == "stop_loss"


def test_paper_url_check():
    assert assert_paper_url("https://paper-api.alpaca.markets/") == "https://paper-api.alpaca.markets"
    for bad in ("https://api.alpaca.markets", "http://paper-api.alpaca.markets", "", "https://paper-api.alpaca.markets.evil.com"):
        with pytest.raises(GuardrailError):
            assert_paper_url(bad)


def test_config_refuses_live_url_and_missing_env():
    env = {k: "x" for k in ("APPS_SCRIPT_URL", "APPS_SCRIPT_TOKEN", "ALPACA_KEY_ID", "ALPACA_SECRET_KEY",
                            "GEMINI_API_KEY", "GEMINI_MODEL", "MAIL_ADDRESS", "MAIL_APP_PASSWORD",
                            "REPORT_TO", "COMMAND_FROM")}
    with pytest.raises(ConfigError, match="ALPACA_BASE_URL"):
        load_config(env)
    env["ALPACA_BASE_URL"] = "https://api.alpaca.markets"
    with pytest.raises(ConfigError, match="paper-api"):
        load_config(env)
    env["ALPACA_BASE_URL"] = "https://paper-api.alpaca.markets"
    assert load_config(env).dry_run is False


def test_buy_never_exceeds_5000_dollars():
    for price in (1.0, 7.77, 99.99, 187.3, 333.33, 4999.0, 5000.0):
        v = evaluate_buy("AAPL", price, URL, ctx())
        assert v.ok and v.qty * price <= 5000.0
    assert not evaluate_buy("AAPL", 5000.01, URL, ctx()).ok  # a single share would exceed $5,000


def test_confidence_below_0_6_rejected_even_if_threshold_lowered():
    assert not evaluate_buy("AAPL", 100.0, URL, ctx(), confidence=0.59, threshold=0.5).ok
    assert evaluate_buy("AAPL", 100.0, URL, ctx(), confidence=0.6, threshold=0.5).ok
    assert not evaluate_buy("AAPL", 100.0, URL, ctx(), confidence=0.65, threshold=0.7).ok
