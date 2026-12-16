from datetime import datetime, timedelta, timezone

import pytest

from anchorline import commands, gemini, learning, news
from anchorline.report import build_report

WL = {"AAPL", "MSFT", "NVDA"}


def test_trust_formula():
    assert learning.trust_score(0, 0) == 0.5
    assert learning.trust_score(3, 4) == pytest.approx(4 / 6)
    state = {}
    row = learning.after_close(state, "sec_edgar_8k", True)
    assert (row["wins"], row["closed"]) == (1, 1) and row["trust"] == pytest.approx(2 / 3, abs=1e-4)
    row = learning.after_close(state, "sec_edgar_8k", False)
    assert (row["wins"], row["closed"]) == (1, 2)


def test_gemini_json_validation():
    good = '{"decisions":[{"symbol":"aapl","action":"buy","confidence":0.8,"reason":"Beat","news_url":"u"}]}'
    assert gemini.parse_decisions(good, WL)[0]["symbol"] == "AAPL"
    for bad in ("not json", '{"decisions":[{"symbol":"AAPL","action":"buy"}]}',
                '{"decisions":[{"symbol":"AAPL","action":"yolo","confidence":0.9,"reason":"x","news_url":"u"}]}',
                '{"decisions":[{"symbol":"AAPL","action":"buy","confidence":1.5,"reason":"x","news_url":"u"}]}',
                '{"decisions":[{"symbol":"AAPL","action":"buy","confidence":0.9,"reason":" ","news_url":"u"}]}'):
        with pytest.raises(gemini.DecisionError):
            gemini.parse_decisions(bad, WL)


def test_long_only_sell_and_short_actions_are_rejected():
    # Hard rule: long only. The model may only answer buy/hold/skip; anything else invalidates the whole response.
    for action in ("sell", "short", "sell_short", "cover"):
        bad = '{"decisions":[{"symbol":"AAPL","action":"%s","confidence":0.9,"reason":"x","news_url":"u"}]}' % action
        with pytest.raises(gemini.DecisionError):
            gemini.parse_decisions(bad, WL)


def test_commands_pause_resume_and_settings():
    p = commands.parse_text("PAUSE", "")
    new, applied, _ = commands.apply_changes(commands.DEFAULT_SETTINGS, p, WL)
    assert new["paused"] is True and applied
    p = commands.parse_text("Update", "Max entries per day: 2\nconfidence threshold 70%\nreport time 8:00 pm IST")
    new, applied, rejected = commands.apply_changes(commands.DEFAULT_SETTINGS, p, WL)
    assert new["max_entries_per_day"] == 2 and new["confidence_threshold"] == 0.7
    assert new["report_hour_utc"] == 14 and not rejected


def test_hard_rules_cannot_be_changed_by_email():
    p = commands.parse_text("Change", "max entries per day: 9\nplease use leverage and drop the cash reserve")
    new, applied, rejected = commands.apply_changes(commands.DEFAULT_SETTINGS, p, WL)
    assert new["max_entries_per_day"] == 4  # hard limit unchanged
    assert not applied and len(rejected) >= 2


def test_watchlist_subset_must_be_on_watchlist():
    p = commands.parse_text("x", "watchlist: AAPL, MSFT, ZZZZ")
    new, applied, rejected = commands.apply_changes(commands.DEFAULT_SETTINGS, p, WL)
    assert new["watchlist_subset"] is None and rejected
    p = commands.parse_text("x", "watchlist: AAPL, MSFT")
    assert commands.apply_changes(commands.DEFAULT_SETTINGS, p, WL)[0]["watchlist_subset"] == ["AAPL", "MSFT"]


def test_quoted_text_is_ignored():
    p = commands.parse_text("Re: hi", "Thanks.\n\nOn Mon, X wrote:\n> PAUSE")
    assert p.pause is None


def test_news_dedupe_and_stale_filter():
    now = datetime(2026, 12, 15, 15, 0, tzinfo=timezone.utc)

    def item(url, title, hours, sym="AAPL"):
        return news.NewsItem(sym, title, url, now - timedelta(hours=hours), "sec_edgar_8k", "filing")

    out = news.dedupe_and_filter([item("a", "8-K Current report", 1), item("a", "other", 2),
                                  item("b", "8-K  current REPORT", 3), item("c", "old", 49),
                                  item("d", "8-K Current report", 2, sym="MSFT")], now)
    assert sorted(i.url for i in out) == ["a", "d"]


def test_headlines_need_allowlist_and_filing():
    now = datetime(2026, 12, 15, 15, 0, tzinfo=timezone.utc)
    filing = news.NewsItem("AAPL", "8-K", "f", now, "sec_edgar_8k", "filing")
    heads = [{"title": "Apple raises dividend", "url": "https://www.cnbc.com/x", "published": now},
             {"title": "Apple rumours", "url": "https://random-blog.example/y", "published": now},
             {"title": "Microsoft news", "url": "https://www.cnbc.com/z", "published": now}]
    news.match_headlines(heads, [filing], {"AAPL": "Apple"})
    assert [h["url"] for h in filing.headlines] == ["https://www.cnbc.com/x"]


def test_edgar_atom_parsing():
    xml = """<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>8-K - Current report</title>
    <link href="https://www.sec.gov/Archives/x-index.htm"/><updated>2026-12-14T16:05:01-05:00</updated>
    <summary type="html">&lt;b&gt;Filed:&lt;/b&gt; 2026-12-14 Item 2.02: Results of Operations</summary></entry></feed>"""
    [i] = news.parse_edgar_atom(xml, "AAPL")
    assert i.kind == "earnings" and i.source == "sec_edgar_earnings" and i.published.hour == 21


def test_quiet_day_report_says_why():
    subject, body = build_report({
        "report_date": "2026-12-15", "buys": [], "sells": [], "open_positions": [], "equity": 100000,
        "completed": 0, "cost": 0, "skipped": [("AAPL", "below threshold")],
        "quiet_reasons": ["no new qualifying filings in the last 48 hours"], "paused": False})
    assert "No trades today" in subject and "No trades today." in body
    assert "no new qualifying filings" in body and "0 of 20" in body


def test_email_cannot_lower_confidence_below_0_6():
    p = commands.parse_text("x", "confidence threshold: 0.5")
    new, applied, rejected = commands.apply_changes(commands.DEFAULT_SETTINGS, p, WL)
    assert new["confidence_threshold"] == 0.6 and rejected and not applied
