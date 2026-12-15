// DEMO DATA: entirely fictional and static. Not real news, filings, trades or performance.
// This module has no imports, no network access and no environment access, by design (tests enforce it).
// Every figure reconciles: cash + positions = equity, realised + unrealised = P&L, trust = (wins+1)/(closed+2).
type Row = Record<string, string>;

export const DEMO_NOW = new Date("2026-12-10T16:10:00Z");

export const DEMO_TABS: { trades: Row[]; decisions: Row[]; reports: Row[]; costs: Row[]; sources: Row[] } = {
 "trades": [
  {
   "ts": "2026-12-07T14:31:00Z",
   "trade_id": "d1",
   "symbol": "MSFT",
   "side": "buy",
   "qty": "12",
   "price": "400.00",
   "notional": "4800.00",
   "date_et": "2026-12-07",
   "reason": "[Hypothetical demo scenario, not real news] Imagined quarterly filing: cloud revenue growth above prior guidance.",
   "news_url": "https://www.sec.gov/edgar/search/",
   "source": "sec_edgar_earnings",
   "confidence": "0.82",
   "status": "open"
  },
  {
   "ts": "2026-12-10T14:31:00Z",
   "trade_id": "d1",
   "symbol": "MSFT",
   "side": "sell",
   "qty": "12",
   "price": "414.00",
   "date_et": "2026-12-10",
   "reason": "[Hypothetical demo scenario, not real news] Imagined quarterly filing: cloud revenue growth above prior guidance.",
   "news_url": "https://www.sec.gov/edgar/search/",
   "source": "sec_edgar_earnings",
   "entry_price": "400.00",
   "exit_reason": "time_exit",
   "pnl": "168.00",
   "pnl_pct": "0.0350",
   "status": "closed"
  },
  {
   "ts": "2026-12-07T14:31:00Z",
   "trade_id": "d2",
   "symbol": "XOM",
   "side": "buy",
   "qty": "45",
   "price": "110.00",
   "notional": "4950.00",
   "date_et": "2026-12-07",
   "reason": "[Hypothetical demo scenario, not real news] Imagined 8-K: a new refinery supply agreement is announced.",
   "news_url": "https://www.sec.gov/edgar/search/",
   "source": "sec_edgar_8k",
   "confidence": "0.71",
   "status": "open"
  },
  {
   "ts": "2026-12-08T16:01:00Z",
   "trade_id": "d2",
   "symbol": "XOM",
   "side": "sell",
   "qty": "45",
   "price": "100.80",
   "date_et": "2026-12-08",
   "reason": "[Hypothetical demo scenario, not real news] Imagined 8-K: a new refinery supply agreement is announced.",
   "news_url": "https://www.sec.gov/edgar/search/",
   "source": "sec_edgar_8k",
   "entry_price": "110.00",
   "exit_reason": "stop_loss",
   "pnl": "-414.00",
   "pnl_pct": "-0.0836",
   "status": "closed"
  },
  {
   "ts": "2026-12-08T14:31:00Z",
   "trade_id": "d3",
   "symbol": "JPM",
   "side": "buy",
   "qty": "19",
   "price": "250.00",
   "notional": "4750.00",
   "date_et": "2026-12-08",
   "reason": "[Hypothetical demo scenario, not real news] Imagined 8-K: a share buyback authorisation is announced.",
   "news_url": "https://www.sec.gov/edgar/search/",
   "source": "sec_edgar_8k",
   "confidence": "0.72",
   "status": "open"
  },
  {
   "ts": "2026-12-09T14:31:00Z",
   "trade_id": "d4",
   "symbol": "ORCL",
   "side": "buy",
   "qty": "33",
   "price": "150.00",
   "notional": "4950.00",
   "date_et": "2026-12-09",
   "reason": "[Hypothetical demo scenario, not real news] Imagined earnings filing: results beat and guidance is raised.",
   "news_url": "https://www.sec.gov/edgar/search/",
   "source": "sec_edgar_earnings",
   "confidence": "0.80",
   "status": "open"
  },
  {
   "ts": "2026-12-09T14:31:00Z",
   "trade_id": "d5",
   "symbol": "AAPL",
   "side": "buy",
   "qty": "24",
   "price": "200.00",
   "notional": "4800.00",
   "date_et": "2026-12-09",
   "reason": "[Hypothetical demo scenario, not real news] Imagined 8-K: a new product line is announced.",
   "news_url": "https://www.sec.gov/edgar/search/",
   "source": "sec_edgar_8k",
   "confidence": "0.68",
   "status": "open"
  }
 ],
 "decisions": [
  {
   "ts": "2026-12-07T14:31:00Z",
   "date_et": "2026-12-07",
   "symbol": "MSFT",
   "action": "buy",
   "confidence": "0.82",
   "reason": "[Hypothetical demo scenario, not real news] Imagined quarterly filing: cloud revenue growth above prior guidance.",
   "news_url": "https://www.sec.gov/edgar/search/",
   "source": "sec_edgar_earnings",
   "outcome": "ordered d1"
  },
  {
   "ts": "2026-12-07T14:31:00Z",
   "date_et": "2026-12-07",
   "symbol": "XOM",
   "action": "buy",
   "confidence": "0.71",
   "reason": "[Hypothetical demo scenario, not real news] Imagined 8-K: a new refinery supply agreement is announced.",
   "news_url": "https://www.sec.gov/edgar/search/",
   "source": "sec_edgar_8k",
   "outcome": "ordered d2"
  },
  {
   "ts": "2026-12-08T14:31:00Z",
   "date_et": "2026-12-08",
   "symbol": "JPM",
   "action": "buy",
   "confidence": "0.72",
   "reason": "[Hypothetical demo scenario, not real news] Imagined 8-K: a share buyback authorisation is announced.",
   "news_url": "https://www.sec.gov/edgar/search/",
   "source": "sec_edgar_8k",
   "outcome": "ordered d3"
  },
  {
   "ts": "2026-12-08T16:01:00Z",
   "date_et": "2026-12-08",
   "symbol": "GE",
   "action": "buy",
   "confidence": "0.55",
   "reason": "[Hypothetical demo scenario, not real news] Imagined 8-K: a small contract win with unclear financial impact.",
   "news_url": "https://www.sec.gov/edgar/search/",
   "source": "sec_edgar_8k",
   "outcome": "rejected: confidence 0.55 below threshold 0.60"
  },
  {
   "ts": "2026-12-09T14:31:00Z",
   "date_et": "2026-12-09",
   "symbol": "ORCL",
   "action": "buy",
   "confidence": "0.80",
   "reason": "[Hypothetical demo scenario, not real news] Imagined earnings filing: results beat and guidance is raised.",
   "news_url": "https://www.sec.gov/edgar/search/",
   "source": "sec_edgar_earnings",
   "outcome": "ordered d4"
  },
  {
   "ts": "2026-12-09T14:31:00Z",
   "date_et": "2026-12-09",
   "symbol": "AAPL",
   "action": "buy",
   "confidence": "0.68",
   "reason": "[Hypothetical demo scenario, not real news] Imagined 8-K: a new product line is announced.",
   "news_url": "https://www.sec.gov/edgar/search/",
   "source": "sec_edgar_8k",
   "outcome": "ordered d5"
  },
  {
   "ts": "2026-12-09T16:01:00Z",
   "date_et": "2026-12-09",
   "symbol": "NVDA",
   "action": "buy",
   "confidence": "0.77",
   "reason": "[Hypothetical demo scenario, not real news] Imagined 8-K: a supply agreement expands data-centre capacity.",
   "news_url": "https://www.sec.gov/edgar/search/",
   "source": "sec_edgar_8k",
   "outcome": "rejected: daily entry limit reached (2)"
  },
  {
   "ts": "2026-12-09T16:01:00Z",
   "date_et": "2026-12-09",
   "symbol": "JPM",
   "action": "buy",
   "confidence": "0.74",
   "reason": "[Hypothetical demo scenario, not real news] Imagined 8-K: a second routine dividend notice for a stock already held.",
   "news_url": "https://www.sec.gov/edgar/search/",
   "source": "sec_edgar_8k",
   "outcome": "rejected: position already open in symbol"
  },
  {
   "ts": "2026-12-10T14:31:00Z",
   "date_et": "2026-12-10",
   "symbol": "KO",
   "action": "skip",
   "confidence": "0.15",
   "reason": "[Hypothetical demo scenario, not real news] Imagined 8-K: a routine director change with no earnings impact.",
   "news_url": "https://www.sec.gov/edgar/search/",
   "source": "sec_edgar_8k",
   "outcome": "not_a_buy"
  },
  {
   "ts": "2026-12-10T16:01:00Z",
   "date_et": "2026-12-10",
   "symbol": "IBM",
   "action": "hold",
   "confidence": "0.45",
   "reason": "[Hypothetical demo scenario, not real news] Imagined 8-K: mixed guidance, no clear direction; the model waits.",
   "news_url": "https://www.sec.gov/edgar/search/",
   "source": "sec_edgar_8k",
   "outcome": "not_a_buy"
  }
 ],
 "reports": [
  {
   "kind": "run",
   "level": "info",
   "ts": "2026-12-07T14:31:20Z",
   "date_et": "2026-12-07",
   "message": "run complete (demo)",
   "payload": "{\"dry_run\": false, \"demo\": true}"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-07T14:40:00Z",
   "date_et": "2026-12-07",
   "message": "",
   "payload": "{\"equity\": 99989.53, \"cash\": 90250.0, \"positions\": [{\"symbol\": \"MSFT\", \"qty\": \"12\", \"unrealized_pl\": \"-12.72\", \"market_value\": \"4787.28\"}, {\"symbol\": \"XOM\", \"qty\": \"45\", \"unrealized_pl\": \"2.25\", \"market_value\": \"4952.25\"}]}"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-07T15:40:00Z",
   "date_et": "2026-12-07",
   "message": "",
   "payload": "{\"equity\": 99943.75, \"cash\": 90250.0, \"positions\": [{\"symbol\": \"MSFT\", \"qty\": \"12\", \"unrealized_pl\": \"-1.80\", \"market_value\": \"4798.20\"}, {\"symbol\": \"XOM\", \"qty\": \"45\", \"unrealized_pl\": \"-54.45\", \"market_value\": \"4895.55\"}]}"
  },
  {
   "kind": "run",
   "level": "info",
   "ts": "2026-12-07T16:01:20Z",
   "date_et": "2026-12-07",
   "message": "run complete (demo)",
   "payload": "{\"dry_run\": false, \"demo\": true}"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-07T16:40:00Z",
   "date_et": "2026-12-07",
   "message": "",
   "payload": "{\"equity\": 99958.12, \"cash\": 90250.0, \"positions\": [{\"symbol\": \"MSFT\", \"qty\": \"12\", \"unrealized_pl\": \"30.12\", \"market_value\": \"4830.12\"}, {\"symbol\": \"XOM\", \"qty\": \"45\", \"unrealized_pl\": \"-72.00\", \"market_value\": \"4878.00\"}]}"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-07T17:40:00Z",
   "date_et": "2026-12-07",
   "message": "",
   "payload": "{\"equity\": 99933.34, \"cash\": 90250.0, \"positions\": [{\"symbol\": \"MSFT\", \"qty\": \"12\", \"unrealized_pl\": \"27.84\", \"market_value\": \"4827.84\"}, {\"symbol\": \"XOM\", \"qty\": \"45\", \"unrealized_pl\": \"-94.50\", \"market_value\": \"4855.50\"}]}"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-07T18:40:00Z",
   "date_et": "2026-12-07",
   "message": "",
   "payload": "{\"equity\": 99858.76, \"cash\": 90250.0, \"positions\": [{\"symbol\": \"MSFT\", \"qty\": \"12\", \"unrealized_pl\": \"13.56\", \"market_value\": \"4813.56\"}, {\"symbol\": \"XOM\", \"qty\": \"45\", \"unrealized_pl\": \"-154.80\", \"market_value\": \"4795.20\"}]}"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-07T19:40:00Z",
   "date_et": "2026-12-07",
   "message": "",
   "payload": "{\"equity\": 99835.66, \"cash\": 90250.0, \"positions\": [{\"symbol\": \"MSFT\", \"qty\": \"12\", \"unrealized_pl\": \"36.36\", \"market_value\": \"4836.36\"}, {\"symbol\": \"XOM\", \"qty\": \"45\", \"unrealized_pl\": \"-200.70\", \"market_value\": \"4749.30\"}]}"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-07T20:40:00Z",
   "date_et": "2026-12-07",
   "message": "",
   "payload": "{\"equity\": 99849.4, \"cash\": 90250.0, \"positions\": [{\"symbol\": \"MSFT\", \"qty\": \"12\", \"unrealized_pl\": \"61.80\", \"market_value\": \"4861.80\"}, {\"symbol\": \"XOM\", \"qty\": \"45\", \"unrealized_pl\": \"-212.40\", \"market_value\": \"4737.60\"}]}"
  },
  {
   "kind": "email_ignored",
   "level": "info",
   "ts": "2026-12-08T13:00:00Z",
   "date_et": "2026-12-08",
   "message": "4 email(s) from other senders ignored"
  },
  {
   "kind": "run",
   "level": "info",
   "ts": "2026-12-08T14:31:20Z",
   "date_et": "2026-12-08",
   "message": "run complete (demo)",
   "payload": "{\"dry_run\": false, \"demo\": true}"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-08T14:40:00Z",
   "date_et": "2026-12-08",
   "message": "",
   "payload": "{\"equity\": 99813.79, \"cash\": 85500.0, \"positions\": [{\"symbol\": \"MSFT\", \"qty\": \"12\", \"unrealized_pl\": \"49.32\", \"market_value\": \"4849.32\"}, {\"symbol\": \"XOM\", \"qty\": \"45\", \"unrealized_pl\": \"-247.50\", \"market_value\": \"4702.50\"}, {\"symbol\": \"JPM\", \"qty\": \"19\", \"unrealized_pl\": \"11.97\", \"market_value\": \"4761.97\"}]}"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-08T15:40:00Z",
   "date_et": "2026-12-08",
   "message": "",
   "payload": "{\"equity\": 99738.11, \"cash\": 85500.0, \"positions\": [{\"symbol\": \"MSFT\", \"qty\": \"12\", \"unrealized_pl\": \"44.04\", \"market_value\": \"4844.04\"}, {\"symbol\": \"XOM\", \"qty\": \"45\", \"unrealized_pl\": \"-297.00\", \"market_value\": \"4653.00\"}, {\"symbol\": \"JPM\", \"qty\": \"19\", \"unrealized_pl\": \"-8.93\", \"market_value\": \"4741.07\"}]}"
  },
  {
   "kind": "run",
   "level": "info",
   "ts": "2026-12-08T16:01:20Z",
   "date_et": "2026-12-08",
   "message": "run complete (demo)",
   "payload": "{\"dry_run\": false, \"demo\": true}"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-08T16:40:00Z",
   "date_et": "2026-12-08",
   "message": "",
   "payload": "{\"equity\": 99659.81, \"cash\": 90036.0, \"positions\": [{\"symbol\": \"MSFT\", \"qty\": \"12\", \"unrealized_pl\": \"74.76\", \"market_value\": \"4874.76\"}, {\"symbol\": \"JPM\", \"qty\": \"19\", \"unrealized_pl\": \"-0.95\", \"market_value\": \"4749.05\"}]}"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-08T17:40:00Z",
   "date_et": "2026-12-08",
   "message": "",
   "payload": "{\"equity\": 99702.02, \"cash\": 90036.0, \"positions\": [{\"symbol\": \"MSFT\", \"qty\": \"12\", \"unrealized_pl\": \"89.04\", \"market_value\": \"4889.04\"}, {\"symbol\": \"JPM\", \"qty\": \"19\", \"unrealized_pl\": \"26.98\", \"market_value\": \"4776.98\"}]}"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-08T18:40:00Z",
   "date_et": "2026-12-08",
   "message": "",
   "payload": "{\"equity\": 99677.85, \"cash\": 90036.0, \"positions\": [{\"symbol\": \"MSFT\", \"qty\": \"12\", \"unrealized_pl\": \"71.52\", \"market_value\": \"4871.52\"}, {\"symbol\": \"JPM\", \"qty\": \"19\", \"unrealized_pl\": \"20.33\", \"market_value\": \"4770.33\"}]}"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-08T19:40:00Z",
   "date_et": "2026-12-08",
   "message": "",
   "payload": "{\"equity\": 99667.95, \"cash\": 90036.0, \"positions\": [{\"symbol\": \"MSFT\", \"qty\": \"12\", \"unrealized_pl\": \"78.72\", \"market_value\": \"4878.72\"}, {\"symbol\": \"JPM\", \"qty\": \"19\", \"unrealized_pl\": \"3.23\", \"market_value\": \"4753.23\"}]}"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-08T20:40:00Z",
   "date_et": "2026-12-08",
   "message": "",
   "payload": "{\"equity\": 99720.35, \"cash\": 90036.0, \"positions\": [{\"symbol\": \"MSFT\", \"qty\": \"12\", \"unrealized_pl\": \"111.36\", \"market_value\": \"4911.36\"}, {\"symbol\": \"JPM\", \"qty\": \"19\", \"unrealized_pl\": \"22.99\", \"market_value\": \"4772.99\"}]}"
  },
  {
   "kind": "setting",
   "level": "info",
   "ts": "2026-12-09T13:00:00Z",
   "date_et": "2026-12-09",
   "message": "max_entries_per_day -> 2; confidence_threshold -> 0.65",
   "payload": "{\"paused\": false, \"max_entries_per_day\": 2, \"confidence_threshold\": 0.65, \"report_hour_utc\": 14, \"watchlist_subset\": null}"
  },
  {
   "kind": "daily",
   "level": "info",
   "ts": "2026-12-09T14:00:00Z",
   "date_et": "2026-12-09",
   "message": "daily report sent (demo)"
  },
  {
   "kind": "run",
   "level": "info",
   "ts": "2026-12-09T14:31:20Z",
   "date_et": "2026-12-09",
   "message": "run complete (demo)",
   "payload": "{\"dry_run\": false, \"demo\": true}"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-09T14:40:00Z",
   "date_et": "2026-12-09",
   "message": "",
   "payload": "{\"equity\": 99758.17, \"cash\": 80286.0, \"positions\": [{\"symbol\": \"MSFT\", \"qty\": \"12\", \"unrealized_pl\": \"112.68\", \"market_value\": \"4912.68\"}, {\"symbol\": \"JPM\", \"qty\": \"19\", \"unrealized_pl\": \"43.89\", \"market_value\": \"4793.89\"}, {\"symbol\": \"ORCL\", \"qty\": \"33\", \"unrealized_pl\": \"7.92\", \"market_value\": \"4957.92\"}, {\"symbol\": \"AAPL\", \"qty\": \"24\", \"unrealized_pl\": \"7.68\", \"market_value\": \"4807.68\"}]}"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-09T15:40:00Z",
   "date_et": "2026-12-09",
   "message": "",
   "payload": "{\"equity\": 99675.56, \"cash\": 80286.0, \"positions\": [{\"symbol\": \"MSFT\", \"qty\": \"12\", \"unrealized_pl\": \"96.72\", \"market_value\": \"4896.72\"}, {\"symbol\": \"JPM\", \"qty\": \"19\", \"unrealized_pl\": \"27.55\", \"market_value\": \"4777.55\"}, {\"symbol\": \"ORCL\", \"qty\": \"33\", \"unrealized_pl\": \"-26.07\", \"market_value\": \"4923.93\"}, {\"symbol\": \"AAPL\", \"qty\": \"24\", \"unrealized_pl\": \"-8.64\", \"market_value\": \"4791.36\"}]}"
  },
  {
   "kind": "run",
   "level": "info",
   "ts": "2026-12-09T16:01:20Z",
   "date_et": "2026-12-09",
   "message": "run complete (demo)",
   "payload": "{\"dry_run\": false, \"demo\": true}"
  },
  {
   "kind": "warn",
   "level": "warn",
   "ts": "2026-12-09T16:01:30Z",
   "date_et": "2026-12-09",
   "message": "retry 1 of 2 succeeded for Gemini call (hypothetical demo event)"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-09T16:40:00Z",
   "date_et": "2026-12-09",
   "message": "",
   "payload": "{\"equity\": 99709.34, \"cash\": 80286.0, \"positions\": [{\"symbol\": \"MSFT\", \"qty\": \"12\", \"unrealized_pl\": \"116.40\", \"market_value\": \"4916.40\"}, {\"symbol\": \"JPM\", \"qty\": \"19\", \"unrealized_pl\": \"19.57\", \"market_value\": \"4769.57\"}, {\"symbol\": \"ORCL\", \"qty\": \"33\", \"unrealized_pl\": \"-23.43\", \"market_value\": \"4926.57\"}, {\"symbol\": \"AAPL\", \"qty\": \"24\", \"unrealized_pl\": \"10.80\", \"market_value\": \"4810.80\"}]}"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-09T17:40:00Z",
   "date_et": "2026-12-09",
   "message": "",
   "payload": "{\"equity\": 99803.03, \"cash\": 80286.0, \"positions\": [{\"symbol\": \"MSFT\", \"qty\": \"12\", \"unrealized_pl\": \"144.24\", \"market_value\": \"4944.24\"}, {\"symbol\": \"JPM\", \"qty\": \"19\", \"unrealized_pl\": \"46.93\", \"market_value\": \"4796.93\"}, {\"symbol\": \"ORCL\", \"qty\": \"33\", \"unrealized_pl\": \"-12.54\", \"market_value\": \"4937.46\"}, {\"symbol\": \"AAPL\", \"qty\": \"24\", \"unrealized_pl\": \"38.40\", \"market_value\": \"4838.40\"}]}"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-09T18:40:00Z",
   "date_et": "2026-12-09",
   "message": "",
   "payload": "{\"equity\": 99764.72, \"cash\": 80286.0, \"positions\": [{\"symbol\": \"MSFT\", \"qty\": \"12\", \"unrealized_pl\": \"134.28\", \"market_value\": \"4934.28\"}, {\"symbol\": \"JPM\", \"qty\": \"19\", \"unrealized_pl\": \"56.62\", \"market_value\": \"4806.62\"}, {\"symbol\": \"ORCL\", \"qty\": \"33\", \"unrealized_pl\": \"-40.26\", \"market_value\": \"4909.74\"}, {\"symbol\": \"AAPL\", \"qty\": \"24\", \"unrealized_pl\": \"28.08\", \"market_value\": \"4828.08\"}]}"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-09T19:40:00Z",
   "date_et": "2026-12-09",
   "message": "",
   "payload": "{\"equity\": 99700.5, \"cash\": 80286.0, \"positions\": [{\"symbol\": \"MSFT\", \"qty\": \"12\", \"unrealized_pl\": \"126.00\", \"market_value\": \"4926.00\"}, {\"symbol\": \"JPM\", \"qty\": \"19\", \"unrealized_pl\": \"35.72\", \"market_value\": \"4785.72\"}, {\"symbol\": \"ORCL\", \"qty\": \"33\", \"unrealized_pl\": \"-66.66\", \"market_value\": \"4883.34\"}, {\"symbol\": \"AAPL\", \"qty\": \"24\", \"unrealized_pl\": \"19.44\", \"market_value\": \"4819.44\"}]}"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-09T20:40:00Z",
   "date_et": "2026-12-09",
   "message": "",
   "payload": "{\"equity\": 99770.21, \"cash\": 80286.0, \"positions\": [{\"symbol\": \"MSFT\", \"qty\": \"12\", \"unrealized_pl\": \"150.00\", \"market_value\": \"4950.00\"}, {\"symbol\": \"JPM\", \"qty\": \"19\", \"unrealized_pl\": \"40.09\", \"market_value\": \"4790.09\"}, {\"symbol\": \"ORCL\", \"qty\": \"33\", \"unrealized_pl\": \"-54.12\", \"market_value\": \"4895.88\"}, {\"symbol\": \"AAPL\", \"qty\": \"24\", \"unrealized_pl\": \"48.24\", \"market_value\": \"4848.24\"}]}"
  },
  {
   "kind": "error",
   "level": "error",
   "ts": "2026-12-10T14:30:12Z",
   "date_et": "2026-12-10",
   "message": "news source edgar:CSCO failed: Read timed out (hypothetical demo event)"
  },
  {
   "kind": "run",
   "level": "info",
   "ts": "2026-12-10T14:31:20Z",
   "date_et": "2026-12-10",
   "message": "run complete (demo)",
   "payload": "{\"dry_run\": false, \"demo\": true}"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-10T14:40:00Z",
   "date_et": "2026-12-10",
   "message": "",
   "payload": "{\"equity\": 99835.08, \"cash\": 85254.0, \"positions\": [{\"symbol\": \"JPM\", \"qty\": \"19\", \"unrealized_pl\": \"68.78\", \"market_value\": \"4818.78\"}, {\"symbol\": \"ORCL\", \"qty\": \"33\", \"unrealized_pl\": \"-53.46\", \"market_value\": \"4896.54\"}, {\"symbol\": \"AAPL\", \"qty\": \"24\", \"unrealized_pl\": \"65.76\", \"market_value\": \"4865.76\"}]}"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-10T15:10:00Z",
   "date_et": "2026-12-10",
   "message": "",
   "payload": "{\"equity\": 99780.02, \"cash\": 85254.0, \"positions\": [{\"symbol\": \"JPM\", \"qty\": \"19\", \"unrealized_pl\": \"65.74\", \"market_value\": \"4815.74\"}, {\"symbol\": \"ORCL\", \"qty\": \"33\", \"unrealized_pl\": \"-88.44\", \"market_value\": \"4861.56\"}, {\"symbol\": \"AAPL\", \"qty\": \"24\", \"unrealized_pl\": \"48.72\", \"market_value\": \"4848.72\"}]}"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-10T15:40:00Z",
   "date_et": "2026-12-10",
   "message": "",
   "payload": "{\"equity\": 99750.28, \"cash\": 85254.0, \"positions\": [{\"symbol\": \"JPM\", \"qty\": \"19\", \"unrealized_pl\": \"46.74\", \"market_value\": \"4796.74\"}, {\"symbol\": \"ORCL\", \"qty\": \"33\", \"unrealized_pl\": \"-102.30\", \"market_value\": \"4847.70\"}, {\"symbol\": \"AAPL\", \"qty\": \"24\", \"unrealized_pl\": \"51.84\", \"market_value\": \"4851.84\"}]}"
  },
  {
   "kind": "run",
   "level": "info",
   "ts": "2026-12-10T16:01:20Z",
   "date_et": "2026-12-10",
   "message": "run complete (demo)",
   "payload": "{\"dry_run\": false, \"demo\": true}"
  },
  {
   "kind": "snapshot",
   "level": "info",
   "ts": "2026-12-10T16:05:00Z",
   "date_et": "2026-12-10",
   "message": "",
   "payload": "{\"equity\": 99793.5, \"cash\": 85254.0, \"positions\": [{\"symbol\": \"JPM\", \"qty\": \"19\", \"unrealized_pl\": \"66.50\", \"market_value\": \"4816.50\"}, {\"symbol\": \"ORCL\", \"qty\": \"33\", \"unrealized_pl\": \"-99.00\", \"market_value\": \"4851.00\"}, {\"symbol\": \"AAPL\", \"qty\": \"24\", \"unrealized_pl\": \"72.00\", \"market_value\": \"4872.00\"}]}"
  }
 ],
 "costs": [
  {
   "date_et": "2026-12-07",
   "tokens_in": "2480",
   "tokens_out": "410",
   "cost_usd": "0.0018"
  },
  {
   "date_et": "2026-12-07",
   "tokens_in": "2610",
   "tokens_out": "435",
   "cost_usd": "0.0019"
  },
  {
   "date_et": "2026-12-08",
   "tokens_in": "2310",
   "tokens_out": "395",
   "cost_usd": "0.0017"
  },
  {
   "date_et": "2026-12-08",
   "tokens_in": "2440",
   "tokens_out": "420",
   "cost_usd": "0.0018"
  },
  {
   "date_et": "2026-12-09",
   "tokens_in": "2790",
   "tokens_out": "455",
   "cost_usd": "0.0020"
  },
  {
   "date_et": "2026-12-09",
   "tokens_in": "2920",
   "tokens_out": "480",
   "cost_usd": "0.0021"
  },
  {
   "date_et": "2026-12-10",
   "tokens_in": "2150",
   "tokens_out": "360",
   "cost_usd": "0.0015"
  },
  {
   "date_et": "2026-12-10",
   "tokens_in": "2280",
   "tokens_out": "385",
   "cost_usd": "0.0016"
  }
 ],
 "sources": [
  {
   "source": "sec_edgar_8k",
   "wins": "0",
   "closed": "1",
   "trust": "0.3333"
  },
  {
   "source": "sec_edgar_earnings",
   "wins": "1",
   "closed": "1",
   "trust": "0.6667"
  }
 ]
};
