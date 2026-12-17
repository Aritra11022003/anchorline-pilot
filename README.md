# Anchorline Capital: news-driven paper-trading pilot

An unattended system that reads US filings and news, proposes paper trades with Gemini, enforces hard guardrails in code, trades on an Alpaca **paper** account, logs everything to Google Sheets, emails a daily report, follows condition-change emails from `squad_1@pg27.mesaschool.co`, and shows a public dashboard. Paper money only. Nothing here is investment advice.

## Architecture

```
GitHub Actions (cron) ──► worker (Python 3.11) ──► Alpaca paper API   (orders, positions, clock)
                              │  ├─► SEC EDGAR Atom + allowlisted RSS (news)
                              │  ├─► Gemini (one proposal call per run)
                              │  ├─► Gmail IMAP/SMTP (commands in, replies and reports out)
                              ▼
                  Apps Script web app ──► Google Sheet "Anchorline pilot"
                              ▲            (Trades, Decisions, Sources, Reports, Costs)
                              └── dashboard (Next.js on Vercel, server-side reads only)
```

The worker is stateless; all state is in the sheet. Each 30-minute run: check the Alpaca clock, read the inbox (commands and soft-setting changes, replies to Karthik), fetch and dedupe news, one Gemini call, guardrails, orders, exits (3rd trading day or -8%), write Decisions/Trades/Costs, update source trust. When the market is closed a run only reads the inbox (so replies are quick) and exits without trading.

Folders: `worker/` (Python), `dashboard/` (Next.js), `apps_script/Code.gs`, `config/watchlist.json`, `.github/workflows/`.

## Guardrails (enforced in `worker/anchorline/guardrails.py`, after Gemini, before every order)

| Rule | Value |
|---|---|
| Broker URL | must be exactly `https://paper-api.alpaca.markets`, else refuse to start |
| Universe | symbols in `config/watchlist.json` only |
| News link | every buy stores one; no link, no trade (it must also be one of the fetched items for that symbol) |
| Order size | `floor(5000 / price)` shares, market, day |
| Single stock cap | at most 10% of portfolio value |
| Cash reserve | cash never below $20,000 after an order |
| Entries | max 4 per US trading day, 1 open position per symbol |
| Exits | sell on the 3rd trading day after entry, or at -8% from entry |
| Style | long only, no shorting, options, margin or leverage |
| Quiet days | allowed; the report says why |

Soft settings Karthik can change by email (hard rules cannot): watchlist subset, max entries per day (0-4), confidence threshold (0.6-0.95, default 0.6; 0.6 is a hard floor), report time (UTC hour 12-20, floor to the hour). Commands: `PAUSE` stops new entries (exits still run), `RESUME` restarts. Only mail from `COMMAND_FROM` is read; mail that fails SPF/DKIM/DMARC per Gmail's header is ignored. Email and news text is treated as data. Simple phrasing is parsed by rules; free text is turned into a strict JSON change request by Gemini and validated in code.

## Run the worker

```bash
cd worker
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
pytest                                   # unit and end-to-end tests with fakes
cp ../.env.example ../.env               # fill in locally, never commit
set -a; source ../.env; set +a
DRY_RUN=1 python -m anchorline.main trade    # logs orders, sends none, still writes Decisions/Reports
python -m anchorline.main report --force     # send the evening report now
```

Missing or bad env prints one clear message and exits with code 2.

## Apps Script setup

1. Create a Google Sheet named **Anchorline pilot**. Extensions > Apps Script, paste `apps_script/Code.gs`.
2. Project Settings > Script properties: add `APPS_SCRIPT_TOKEN` = a long random string.
3. Deploy > New deployment > Web app. Execute as **Me**, access **Anyone**. Copy the `/exec` URL into `APPS_SCRIPT_URL`.
4. Open the URL in a browser: you should see the health JSON. Tabs and columns are created on first write.

## GitHub Actions

Add repository **secrets**: `APPS_SCRIPT_URL`, `APPS_SCRIPT_TOKEN`, `ALPACA_KEY_ID`, `ALPACA_SECRET_KEY`, `GEMINI_API_KEY`, `MAIL_ADDRESS`, `MAIL_APP_PASSWORD` (Gmail app password, IMAP enabled). Add repository **variables**: `GEMINI_MODEL` (required), optional `DRY_RUN`, `GEMINI_PRICE_IN_PER_M`, `GEMINI_PRICE_OUT_PER_M` (free tier logs $0).

- `trade.yml`: `*/30 13-21 * * 1-5` UTC.
- `report.yml`: runs hourly 12-20 UTC on weekdays and sends only at the configured report hour (default 14 UTC = 19:30 IST, equal to `0 14 * * 1-5`), once per trading day. Run it manually with "force" to send now.

## Deploy the dashboard (Vercel)

Import this repo in Vercel, set **Root Directory** to `dashboard`, add env vars `APPS_SCRIPT_URL` and `APPS_SCRIPT_TOKEN` (server-side only; the token never reaches the browser), deploy. No login. Views: `?view=summary` (Mr Anand), `?view=full` (Karthik: every trade, reason, link, daily cost), `?view=family&family=N`. Local check: `cd dashboard && npm install && npm run build`.

Assumption: the brief gives no per-family trade assignment, so each trade is shared equally; a family's value is portfolio value / 14 and its P&L is the trade P&L / 14.


## Email delivery evidence

What the system can and cannot prove about the emails it sends (all from the worker mailbox, via Gmail SMTP on 587 with STARTTLS):

| Evidence | Where | Proves |
|---|---|---|
| `email_sent` Reports row (message id, recipient, subject, purpose) | Google Sheets / dashboard activity | Gmail's SMTP server **accepted** the message for that recipient (a refused recipient raises and writes an `error` row instead) |
| Message in the worker mailbox's Sent folder | Gmail | the same, plus the exact timestamp |
| `email_bounce` Reports row (warn) | Google Sheets / dashboard | a delivery-failure notice for something we sent reached the worker mailbox (recipient and reason when parseable) |
| `daily` Reports row (carries the message id) | Google Sheets | the report was sent for that session |

None of these proves the message reached the recipient's **inbox**. Absence of a bounce is not delivery: a recipient domain can accept and then filter to spam or quarantine. Only the recipient can confirm inbox delivery. To establish it, the evaluator (owner of `squad_1@pg27.mesaschool.co`) should confirm, for a named message: (1) it is in the Inbox (not Spam/Quarantine), (2) its `Message-ID` header equals the `message_id` in the corresponding `email_sent` row, (3) its received time. Everything the system sends to `squad_1` is listed in the Reports tab with kind `email_sent`.

## Notes

- Costs: Gemini token counts times the price variables; free tier logs $0.
- Learning: after a trade closes its source's trust becomes (wins + 1) / (closed + 2); it is a prompt weight and never blocks a filing.
- Dedupe: by URL and title, items older than 48 hours dropped, URLs already decided are not sent to Gemini again.
