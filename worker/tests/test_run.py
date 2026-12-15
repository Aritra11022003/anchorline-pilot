"""End-to-end runs against in-memory fakes (no network)."""
import json
from datetime import date, datetime, timezone
from types import SimpleNamespace

from anchorline import main as app
from anchorline.config import load_config
from anchorline.gemini import GeminiResult
from anchorline.news import NewsItem

ENV = {k: "x" for k in ("APPS_SCRIPT_URL", "APPS_SCRIPT_TOKEN", "ALPACA_KEY_ID", "ALPACA_SECRET_KEY",
                        "GEMINI_API_KEY", "GEMINI_MODEL", "MAIL_ADDRESS", "MAIL_APP_PASSWORD")}
ENV.update(ALPACA_BASE_URL="https://paper-api.alpaca.markets", REPORT_TO="squad_1@pg27.mesaschool.co",
           COMMAND_FROM="squad_1@pg27.mesaschool.co")
NOW = datetime(2026, 12, 15, 15, 0, tzinfo=timezone.utc)  # Tuesday 10:00 ET
URL = "https://www.sec.gov/Archives/aapl-index.htm"


class FakeSheets:
    def __init__(self):
        self.tabs = {t: [] for t in ("Trades", "Decisions", "Sources", "Reports", "Costs")}

    def append(self, tab, row):
        self.tabs[tab].append({k: str(v) for k, v in row.items()})

    def read(self, tab):
        return list(self.tabs[tab])


class FakeAlpaca:
    def __init__(self, is_open=True):
        self.is_open, self.orders = is_open, []

    def clock(self):
        return {"is_open": self.is_open}

    def account(self):
        return {"equity": "100000", "cash": "100000"}

    def positions(self):
        return []

    def sessions(self, start, end):
        return [date(2026, 12, d) for d in range(14, 19)]

    def latest_prices(self, symbols):
        return {s: 200.0 for s in symbols}

    def submit_market_order(self, symbol, qty, side, cid):
        self.orders.append((symbol, qty, side))
        fill = "210" if side == "sell" else "200"
        return {"id": "o1", "status": "filled", "filled_avg_price": fill, "filled_qty": str(qty)}

    def wait_fill(self, order, **kw):
        return order


def make_deps(sheets, alpaca, llm_text, mails=None):
    sent = []
    item = NewsItem("AAPL", "8-K earnings", URL, NOW, "sec_edgar_earnings", "earnings", "Item 2.02")
    deps = app.Deps(
        sheets=sheets, alpaca=alpaca,
        llm=lambda prompt: GeminiResult(llm_text, 100, 20),
        news=lambda syms, now, on_err: [item],
        mail_fetch=lambda: mails or [], mail_mark_seen=lambda uids: None,
        mail_send=lambda *a, **k: sent.append(a), now=lambda: NOW, sleep=lambda s: None)
    return deps, sent


BUY = json.dumps({"decisions": [{"symbol": "AAPL", "action": "buy", "confidence": 0.8,
                                 "reason": "Earnings beat in 8-K", "news_url": URL}]})


def test_dry_run_logs_decision_and_report_without_orders():
    cfg = load_config(dict(ENV, DRY_RUN="1"))
    sheets, alpaca = FakeSheets(), FakeAlpaca()
    deps, _ = make_deps(sheets, alpaca, BUY)
    assert app.run_trade(cfg, deps) == 0
    assert alpaca.orders == [] and sheets.tabs["Trades"] == []
    [d] = [r for r in sheets.tabs["Decisions"] if r["symbol"] == "AAPL"]
    assert d["outcome"].startswith("dry_run") and d["news_url"] == URL
    kinds = [r["kind"] for r in sheets.tabs["Reports"]]
    assert "snapshot" in kinds and "run" in kinds
    assert sheets.tabs["Costs"][0]["tokens_in"] == "100"


def test_live_paper_run_places_order_and_records_trade():
    cfg = load_config(ENV)
    sheets, alpaca = FakeSheets(), FakeAlpaca()
    deps, _ = make_deps(sheets, alpaca, BUY)
    app.run_trade(cfg, deps)
    assert alpaca.orders == [("AAPL", 25, "buy")]  # floor(5000 / 200)
    [t] = sheets.tabs["Trades"]
    assert t["news_url"] == URL and t["reason"] and t["side"] == "buy"


def test_invalid_gemini_json_means_no_trade():
    cfg = load_config(ENV)
    sheets, alpaca = FakeSheets(), FakeAlpaca()
    deps, _ = make_deps(sheets, alpaca, "this is not json")
    app.run_trade(cfg, deps)
    assert alpaca.orders == []
    assert any(r["kind"] == "error" for r in sheets.tabs["Reports"])
    assert any("invalid Gemini" in r["reason"] for r in sheets.tabs["Decisions"])


def test_unknown_link_or_low_confidence_is_rejected():
    cfg = load_config(ENV)
    for text in (BUY.replace(URL, "https://made-up.example/x"), BUY.replace("0.8", "0.5")):
        sheets, alpaca = FakeSheets(), FakeAlpaca()
        deps, _ = make_deps(sheets, alpaca, text)
        app.run_trade(cfg, deps)
        assert alpaca.orders == []


def test_market_closed_exits_without_trading():
    cfg = load_config(ENV)
    sheets, alpaca = FakeSheets(), FakeAlpaca(is_open=False)
    deps, _ = make_deps(sheets, alpaca, BUY)
    app.run_trade(cfg, deps)
    assert alpaca.orders == [] and sheets.tabs["Decisions"] == []


def mail(sender, subject, body="", mid="<1@x>"):
    return SimpleNamespace(uid=b"1", message_id=mid, from_addr=sender, subject=subject, body=body, auth_failed=False)


def test_pause_from_squad_1_stops_entries_and_other_senders_ignored():
    cfg = load_config(ENV)
    sheets, alpaca = FakeSheets(), FakeAlpaca()
    deps, sent = make_deps(sheets, alpaca, BUY, mails=[
        mail("attacker@evil.com", "PAUSE", mid="<a>"), mail("squad_1@pg27.mesaschool.co", "PAUSE", mid="<b>")])
    app.run_trade(cfg, deps)
    assert alpaca.orders == []
    assert len(sent) == 1 and sent[0][0] == "squad_1@pg27.mesaschool.co"  # reply to Karthik only
    assert any(r["kind"] == "setting" for r in sheets.tabs["Reports"])
    assert any("paused" in r["reason"] for r in sheets.tabs["Decisions"])


def test_exit_after_three_sessions_updates_trust():
    cfg = load_config(ENV)
    sheets, alpaca = FakeSheets(), FakeAlpaca()
    sheets.append("Trades", {"trade_id": "t1", "symbol": "AAPL", "side": "buy", "date_et": "2026-12-14",
                             "qty": 25, "price": 200, "source": "sec_edgar_earnings", "news_url": URL,
                             "reason": "x"})
    alpaca.positions = lambda: [{"symbol": "AAPL", "qty": "25", "avg_entry_price": "200",
                                 "current_price": "210", "market_value": "5250"}]
    deps, _ = make_deps(sheets, alpaca, '{"decisions": []}')
    deps.news = lambda *a: []
    import dataclasses
    now = datetime(2026, 12, 17, 15, 0, tzinfo=timezone.utc)  # 3rd session after Dec 14
    deps = dataclasses.replace(deps, now=lambda: now)
    app.run_trade(cfg, deps)
    assert ("AAPL", 25, "sell") in alpaca.orders
    sell = [t for t in sheets.tabs["Trades"] if t["side"] == "sell"][0]
    assert sell["exit_reason"] == "time_exit" and float(sell["pnl"]) == 250.0
    assert sheets.tabs["Sources"][-1]["trust"] == "0.6667"


def test_report_sends_once_and_says_quiet():
    cfg = load_config(ENV)
    sheets, alpaca = FakeSheets(), FakeAlpaca()
    deps, sent = make_deps(sheets, alpaca, BUY)
    assert app.run_report(cfg, deps, force=True) == 0
    assert "No trades today" in sent[0][2]
    app.run_report(cfg, deps, force=True)
    assert len(sent) == 1
