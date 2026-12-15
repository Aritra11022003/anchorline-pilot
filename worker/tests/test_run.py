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
    def __init__(self, is_open=True, fill_status="filled", fill_ratio=1.0):
        self.is_open, self.orders, self.cancelled = is_open, [], []
        self.fill_status, self.fill_ratio = fill_status, fill_ratio

    def cancel_order(self, order_id):
        self.cancelled.append(order_id)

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
        return {"id": "o1", "status": self.fill_status, "filled_avg_price": fill,
                "filled_qty": str(int(qty * self.fill_ratio))}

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


def run_once(llm_text=BUY, alpaca=None, mails=None, deps_patch=None):
    cfg = load_config(ENV)
    sheets, alpaca = FakeSheets(), alpaca or FakeAlpaca()
    deps, sent = make_deps(sheets, alpaca, llm_text, mails=mails)
    if deps_patch:
        deps_patch(deps)
    app.run_trade(cfg, deps)
    return sheets, alpaca, sent


def test_resume_and_hard_rule_email_from_other_sender_ignored():
    sheets, alpaca, sent = run_once(mails=[
        mail("attacker@evil.com", "RESUME", mid="<r>"),
        mail("attacker@evil.com", "Change", "max entries per day: 9\nuse leverage", mid="<h>")])
    assert sent == [] and not any(r["kind"] == "setting" for r in sheets.tabs["Reports"])


def test_hard_rule_change_by_squad_1_is_rejected_and_logged():
    sheets, alpaca, sent = run_once(llm_text='{"decisions": []}', mails=[
        mail("squad_1@pg27.mesaschool.co", "Change", "max entries per day: 9\nplease use leverage", mid="<h>")])
    assert not any(r["kind"] == "setting" for r in sheets.tabs["Reports"])
    assert "Not applied" in sent[0][2]


def test_guardrail_hit_sends_alert_and_places_no_order():
    def cheap(deps):
        deps.alpaca.account = lambda: {"equity": "100000", "cash": "21000"}  # buying would break the $20k reserve
    sheets, alpaca, sent = run_once(alpaca=FakeAlpaca(), deps_patch=cheap)
    assert alpaca.orders == []
    assert any("guardrail alert" in a[1] for a in sent)
    assert any("reserve" in r["outcome"] for r in sheets.tabs["Decisions"])


def test_unfilled_order_is_cancelled_and_not_recorded():
    sheets, alpaca, _ = run_once(alpaca=FakeAlpaca(fill_status="new", fill_ratio=0.0))
    assert alpaca.cancelled == ["o1"] and sheets.tabs["Trades"] == []


def test_partial_fill_records_only_filled_quantity():
    sheets, alpaca, _ = run_once(alpaca=FakeAlpaca(fill_status="partially_filled", fill_ratio=0.4))
    assert alpaca.cancelled == ["o1"]
    assert sheets.tabs["Trades"][0]["qty"] == "10"  # 40% of 25


def test_gemini_error_and_alpaca_error_exit_cleanly_without_orders():
    def boom(prompt):
        raise RuntimeError("503 overloaded")
    sheets, alpaca, _ = run_once(deps_patch=lambda d: setattr(d, "llm", boom))
    assert alpaca.orders == [] and any(r["kind"] == "error" for r in sheets.tabs["Reports"])

    def bad_clock():
        raise RuntimeError("500")
    alp = FakeAlpaca()
    alp.clock = bad_clock
    sheets, alpaca, _ = run_once(alpaca=alp)
    assert alpaca.orders == []


def test_news_failure_and_empty_news_do_not_trade():
    def no_news(d):
        d.news = lambda *a: []
    sheets, alpaca, _ = run_once(deps_patch=no_news)
    assert alpaca.orders == [] and any("no new qualifying" in r["reason"] for r in sheets.tabs["Decisions"])

    def broken_news(d):
        def f(*a):
            raise RuntimeError("edgar down")
        d.news = f
    sheets, alpaca, _ = run_once(deps_patch=broken_news)
    assert alpaca.orders == [] and any(r["kind"] == "error" for r in sheets.tabs["Reports"])


def test_apps_script_failure_places_no_order():
    class DownSheets(FakeSheets):
        def read(self, tab):
            raise RuntimeError("Apps Script down")
    cfg = load_config(ENV)
    alpaca = FakeAlpaca()
    deps, _ = make_deps(DownSheets(), alpaca, BUY)
    assert app.run_trade(cfg, deps) == 0 and alpaca.orders == []


def test_imap_failure_does_not_block_trading_logic_or_crash():
    def bad_fetch(d):
        def f():
            raise RuntimeError("IMAP login failed")
        d.mail_fetch = f
    sheets, alpaca, _ = run_once(deps_patch=bad_fetch)
    assert any(r["kind"] == "error" for r in sheets.tabs["Reports"])


def test_symbol_not_on_watchlist_rejected():
    sheets, alpaca, _ = run_once(llm_text=BUY.replace('"AAPL"', '"ZZZZ"'))
    assert alpaca.orders == [] and any("watchlist" in r["outcome"] for r in sheets.tabs["Decisions"])


def test_unfilled_sell_keeps_position_open():
    sheets, alpaca = FakeSheets(), FakeAlpaca(fill_status="new", fill_ratio=0.0)
    sheets.append("Trades", {"trade_id": "t1", "symbol": "AAPL", "side": "buy", "date_et": "2026-12-14",
                             "qty": 25, "price": 200, "source": "s", "news_url": URL, "reason": "x"})
    alpaca.positions = lambda: [{"symbol": "AAPL", "qty": "25", "avg_entry_price": "200",
                                 "current_price": "180", "market_value": "4500"}]  # -10%: stop-loss
    deps, _ = make_deps(sheets, alpaca, '{"decisions": []}')
    deps.news = lambda *a: []
    app.run_trade(load_config(ENV), deps)
    assert alpaca.orders == [("AAPL", 25, "sell")] and alpaca.cancelled == ["o1"]
    assert not [t for t in sheets.tabs["Trades"] if t["side"] == "sell"]


def test_stop_loss_exit_runs_day_one():
    sheets, alpaca = FakeSheets(), FakeAlpaca()
    sheets.append("Trades", {"trade_id": "t1", "symbol": "AAPL", "side": "buy", "date_et": "2026-12-15",
                             "qty": 25, "price": 200, "source": "s", "news_url": URL, "reason": "x"})
    alpaca.positions = lambda: [{"symbol": "AAPL", "qty": "25", "avg_entry_price": "200",
                                 "current_price": "183", "market_value": "4575"}]
    deps, _ = make_deps(sheets, alpaca, '{"decisions": []}')
    deps.news = lambda *a: []
    app.run_trade(load_config(ENV), deps)
    assert ("AAPL", 25, "sell") in alpaca.orders
    assert [t for t in sheets.tabs["Trades"] if t["side"] == "sell"][0]["exit_reason"] == "stop_loss"
