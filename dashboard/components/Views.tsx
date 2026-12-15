import { FAMILIES, START_VALUE, TARGET_TRADES, money, num, pct, type TradeGroup } from "../lib/compute";
import { ago, hostOf, ist, isHttp } from "../lib/format";
import type { DecisionView, Insights, PositionView } from "../lib/insights";
import { Allocation, EquityCurve, LimitBar, PnlBars, type Tone } from "./Charts";
import { FamilyPicker } from "./Client";

const sign = (v: number) => (v > 0 ? "+" : "");
const cls = (v: number) => (v > 0 ? "pos" : v < 0 ? "neg" : "");
const arrow = (v: number) => (v > 0 ? "▲" : v < 0 ? "▼" : "–");

function Card({ title, sub, children, id, wide }: { title: string; sub?: string; children: React.ReactNode; id?: string; wide?: boolean }) {
  return (
    <section className={`card${wide ? " wide" : ""}`} id={id}>
      <header className="card-h"><h2>{title}</h2>{sub && <span>{sub}</span>}</header>
      {children}
    </section>
  );
}

function Empty({ children }: { children: React.ReactNode }) {
  return <p className="empty">{children}</p>;
}

/* ------------------------------------------------------------------ status */

export function StatusNote({ s, now }: { s: Insights; now: Date }) {
  if (s.demo)
    return <div className="note n-demo"><b>Demo mode.</b> Every event, order, position and number on this page is fictional and illustrative. Nothing here is real news, a real filing, a real order or real performance.</div>;
  const quiet = s.quiet.find((q) => q.date === s.today);
  const noTradesToday = s.entriesToday === 0 && !s.completed.some((g) => g.sell?.date_et === s.today);
  if (s.state === "no_run")
    return <div className="note n-idle"><b>No run recorded yet.</b> Nothing has been written to the sheet, so every figure below is the $100,000 starting balance, not a result.</div>;
  if (s.state === "stale")
    return <div className="note n-bad"><b>Data may be stale.</b> The last snapshot was {ago(s.lastSnap?.ts, now)} ({ist(s.lastSnap?.ts)}) but the US market should be open and the worker runs every 30 minutes. Check the system timeline.</div>;
  if (s.state === "market_closed")
    return <div className="note n-idle"><b>US market closed.</b> Showing the last recorded state{s.lastSnap ? `, snapshot ${ist(s.lastSnap.ts)}` : ""}.{noTradesToday && quiet ? ` No trades today, reason: ${quiet.reason}.` : ""}</div>;
  if (noTradesToday)
    return <div className="note n-idle"><b>No trades today, reason:</b> {quiet ? quiet.reason : "no run has recorded a decision yet today"}.</div>;
  return null;
}

/* ------------------------------------------------------------------ hero */

function tones(s: Insights) {
  const cash: Tone = s.cash < 20000 ? "bad" : s.cash < 25000 ? "warn" : "ok";
  const exp: Tone = s.largest > 0.1 ? "bad" : s.largest >= 0.08 ? "warn" : "ok";
  const ent: Tone = s.entriesToday >= s.entryLimit ? "warn" : "ok";
  return { cash, exp, ent };
}

export function Hero({ s }: { s: Insights }) {
  const t = tones(s);
  return (
    <div className="hero">
      <div className="hero-main">
        <div className="eyebrow">{s.demo ? "Portfolio value (fictional demo)" : "Portfolio value (paper)"}</div>
        <div className="hero-num">{money(s.equity)}</div>
        <div className={`hero-pnl ${cls(s.pnl)}`}>
          {arrow(s.pnl)} {sign(s.pnl)}{money(s.pnl)} <span>({sign(s.pnl)}{pct(s.pnl / START_VALUE)}) vs {money(START_VALUE)} start</span>
        </div>
        <div className="hero-sub">
          <span>Cash {money(s.cash)}</span>
          <span>Realised {sign(s.realised)}{money(s.realised)}</span>
          <span>{s.open.length} open</span>
          <span>{s.completed.length}/{TARGET_TRADES} completed</span>
        </div>
        <div className="bar"><div style={{ width: `${Math.min(100, (s.completed.length / TARGET_TRADES) * 100)}%` }} /></div>
        <div className="bar-l">{s.completed.length} of {TARGET_TRADES} target trades completed, {s.opened} opened</div>
      </div>
      <div className="hero-risk">
        <div className="eyebrow">Risk position</div>
        <LimitBar label="Cash vs $20,000 reserve" valueText={money(s.cash)} limitText="Floor $20,000" value={s.cash} max={Math.max(s.equity, s.cash, 1)} marker={20000} tone={t.cash}
          note={`headroom ${money(Math.max(0, s.cash - 20000))}`} />
        <LimitBar label="Largest position vs 10% cap" valueText={pct(s.largest)} limitText="Cap 10.0% of portfolio" value={s.largest} max={0.12} marker={0.1} tone={t.exp} />
        <LimitBar label="Entries today vs limit" valueText={`${s.entriesToday} / ${s.entryLimit}`} limitText={`Hard limit 4 per US day${s.settings.max_entries_per_day < 4 ? `, set to ${s.settings.max_entries_per_day} by email` : ""}`}
          value={s.entriesToday} max={Math.max(s.entryLimit, 1)} tone={t.ent} />
      </div>
    </div>
  );
}

/* --------------------------------------------------------------- positions */

export function Positions({ s }: { s: Insights }) {
  const rows = s.positionViews;
  if (!rows.length) return <Empty>No open positions.</Empty>;
  return (
    <div className="scroll">
      <table>
        <thead><tr><th>Symbol</th><th>Qty</th><th>Entry</th><th className="r">Market value</th><th className="r">Unrealised</th><th>Weight</th><th>To −8% stop</th><th>Exit</th></tr></thead>
        <tbody>
          {rows.map((p: PositionView) => (
            <tr key={p.symbol}>
              <td><b>{p.symbol}</b></td>
              <td>{p.qty}</td>
              <td>{p.entry ? money(p.entry) : "-"}</td>
              <td className="r">{p.marketValue ? money(p.marketValue) : "awaiting snapshot"}</td>
              <td className={`r ${cls(p.unrealisedPl)}`}>{p.marketValue ? `${arrow(p.unrealisedPl)} ${sign(p.unrealisedPl)}${money(p.unrealisedPl)}${p.unrealisedPct !== undefined ? ` (${sign(p.unrealisedPct)}${pct(p.unrealisedPct)})` : ""}` : "-"}</td>
              <td className={p.exposure > 0.1 ? "neg" : ""}>{p.marketValue ? `${pct(p.exposure)} of 10%` : "-"}</td>
              <td className={p.stopGapPp !== undefined && p.stopGapPp < 3 ? "neg" : ""}>{p.stopGapPp !== undefined ? `${p.stopGapPp.toFixed(1)} pp above stop` : "-"}</td>
              <td>{p.exitDate ? `Day ${Math.min(p.day ?? 0, 3)} of 3, due ${p.exitDate}` : "-"}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="fine">Exit date counts weekday sessions after entry; exchange holidays are not modelled. The worker sells on the broker calendar.</p>
    </div>
  );
}

/* --------------------------------------------------------- AI decision feed */

const KIND: Record<DecisionView["kind"], { label: string; tone: string }> = {
  executed: { label: "Order placed", tone: "ok" },
  dry: { label: "Dry run, no order", tone: "info" },
  blocked: { label: "Blocked by guardrail", tone: "bad" },
  lowconf: { label: "Below confidence threshold", tone: "warn" },
  notbuy: { label: "Not a buy", tone: "idle" },
};

export function DecisionCard({ d, demo = false }: { d: DecisionView; demo?: boolean }) {
  const k = demo && d.kind === "executed" ? { label: "Simulated order", tone: "ok" } : KIND[d.kind];
  return (
    <article className={`dec k-${k.tone}`}>
      <header>
        <b className="sym">{d.symbol}</b>
        <span className={`chip c-${d.action === "buy" ? "ok" : "idle"}`}>{d.action.toUpperCase()}</span>
        <span className={`chip c-${k.tone}`}>{k.label}</span>
        {demo && <span className="chip c-demo">Hypothetical event</span>}
        <time>{ist(d.ts)}</time>
      </header>
      <p className="why">{d.reason || "No reason recorded."}</p>
      <div className="meta">
        {d.confidence !== null && (
          <span className="conf" title="Model confidence"><i><u style={{ width: `${Math.round(d.confidence * 100)}%` }} /></i>{Math.round(d.confidence * 100)}% confidence</span>
        )}
        <span>Source: {d.source || "unknown"}{d.trust !== null ? ` (trust ${d.trust.toFixed(2)})` : ""}</span>
        {isHttp(d.url) ? <a href={d.url} target="_blank" rel="noreferrer">{demo ? "Illustrative link, no real filing" : `Evidence: ${d.host}`} ↗</a> : <span>No evidence link</span>}
      </div>
      <details>
        <summary>Checks and evidence</summary>
        <dl>
          <dt>Guardrail verdict</dt><dd>{d.verdict}</dd>
          <dt>Recorded outcome</dt><dd>{d.outcome || "-"}</dd>
          <dt>Trading date (ET)</dt><dd>{d.date}</dd>
          <dt>Evidence URL</dt><dd className="url">{d.url || "-"}</dd>
        </dl>
      </details>
    </article>
  );
}

export function DecisionFeed({ s, limit = 12 }: { s: Insights; limit?: number }) {
  if (!s.decisions.length) return <Empty>No evaluated news items yet. Decisions appear here after the first market-hours run reaches Gemini.</Empty>;
  return <div className="feed">{s.decisions.slice(0, limit).map((d, i) => <DecisionCard key={`${d.ts}-${d.symbol}-${i}`} d={d} demo={s.demo} />)}</div>;
}

/* -------------------------------------------------------------- trade cards */

export function TradeCards({ groups, trust, demo = false }: { groups: TradeGroup[]; trust: Insights["trust"]; demo?: boolean }) {
  if (!groups.length) return <Empty>No trades yet.</Empty>;
  return (
    <div className="feed">
      {groups.slice(0, 20).map((g) => {
        const b = g.buy;
        const sold = g.sell && g.sell.exit_reason !== "missing_at_broker" ? g.sell : undefined;
        const tr = b ? trust.get(b.source) : undefined;
        return (
          <article key={g.id} className={`dec k-${sold ? (num(sold.pnl) >= 0 ? "ok" : "bad") : "info"}`}>
            <header>
              <b className="sym">{g.symbol}</b>
              <span className={`chip c-${sold ? "idle" : "info"}`}>{sold ? `Closed: ${(sold.exit_reason || "").replace("_", " ")}` : "Open"}</span>
              {demo && <span className="chip c-demo">Simulated trade</span>}
              {sold && <b className={`pl ${cls(num(sold.pnl))}`}>{arrow(num(sold.pnl))} {sign(num(sold.pnl))}{money(num(sold.pnl))}</b>}
              <time>{b ? `Entered ${b.date_et} ET` : ""}</time>
            </header>
            <p className="why">{b?.reason || "No reason recorded."}</p>
            <div className="meta">
              {b && <span>{b.qty} @ {money(num(b.price))}{sold ? `, exit ${money(num(sold.price))}` : ""}</span>}
              {b?.confidence && <span>{Math.round(num(b.confidence) * 100)}% confidence</span>}
              <span>Source: {b?.source || "unknown"}{tr ? ` (trust ${tr.trust.toFixed(2)})` : ""}</span>
              {b && isHttp(b.news_url) ? <a href={b.news_url} target="_blank" rel="noreferrer">{demo ? "Illustrative link, no real filing" : `Evidence: ${hostOf(b.news_url)}`} ↗</a> : <span>No evidence link</span>}
            </div>
          </article>
        );
      })}
    </div>
  );
}

/* ---------------------------------------------------------------- risk centre */

export function RiskCentre({ s, now }: { s: Insights; now: Date }) {
  const t = tones(s);
  const set = s.settings;
  const hourIst = (() => { const m = set.report_hour_utc * 60 + 330; return `${String(Math.floor(m / 60) % 24).padStart(2, "0")}:${String(m % 60).padStart(2, "0")} IST`; })();
  return (
    <>
      <div className="grid2">
        <Card title="Guardrail usage" sub="hard limits, enforced in code">
          <LimitBar label="Cash reserve" valueText={money(s.cash)} limitText="Never below $20,000" value={s.cash} max={Math.max(s.equity, s.cash, 1)} marker={20000} tone={t.cash} />
          <LimitBar label="Single-stock exposure" valueText={pct(s.largest)} limitText="Max 10% of portfolio" value={s.largest} max={0.12} marker={0.1} tone={t.exp} />
          <LimitBar label="New entries today" valueText={`${s.entriesToday} / ${s.entryLimit}`} limitText="Max 4 per US trading day" value={s.entriesToday} max={Math.max(s.entryLimit, 1)} tone={t.ent} />
          <LimitBar label="Open positions" valueText={String(s.open.length)} limitText="1 per symbol, $5,000 per buy" value={s.open.length} max={Math.max(s.open.length, 4)} tone="idle" />
        </Card>
        <Card title="Current settings" sub={s.settingsChanged ? "changed by email" : "defaults, no email changes"}>
          <dl className="kv">
            <dt>New entries</dt><dd className={set.paused ? "neg" : "pos"}>{set.paused ? "PAUSED (exits still run)" : "Active"}</dd>
            <dt>Max entries per day</dt><dd>{set.max_entries_per_day}</dd>
            <dt>Confidence threshold</dt><dd>{set.confidence_threshold} (floor 0.6)</dd>
            <dt>Report time</dt><dd>{hourIst}</dd>
            <dt>Watchlist</dt><dd>{set.watchlist_subset ? set.watchlist_subset.join(", ") : "Full watchlist (about 50 stocks)"}</dd>
          </dl>
          <p className="fine">Fixed rules: paper only, long only, $5,000 per buy, exit on the 3rd trading day or at −8%. Email cannot change them.</p>
        </Card>
      </div>
      <Card title="Guardrail rejections" sub="buys the model proposed that were stopped">
        {s.rejections.length ? (
          <ul className="rej">
            {s.rejections.slice(0, 10).map((d, i) => (
              <li key={`${d.ts}-${i}`}><time>{ist(d.ts)}</time><b>{d.symbol}</b><span>{d.verdict}</span></li>
            ))}
          </ul>
        ) : <Empty>No proposed buy has been blocked.</Empty>}
      </Card>
    </>
  );
}

/* ------------------------------------------------------------------ system */

export function SystemPanel({ s, now }: { s: Insights; now: Date }) {
  const chip = s.demo ? ["Demo data", "demo"] : { live: ["Live", "ok"], stale: ["Stale", "bad"], market_closed: ["Market closed", "idle"], no_run: ["No run yet", "idle"] }[s.state];
  return (
    <>
      <div className="grid3">
        <div className="kpi"><div className="eyebrow">Data state</div><span className={`chip c-${chip[1]}`}>{chip[0]}</span></div>
        <div className="kpi"><div className="eyebrow">Last market-hours run</div><b>{s.lastRun ? ist(s.lastRun.ts) : "none yet"}</b><small>{s.lastRun ? ago(s.lastRun.ts, now) : ""}</small></div>
        <div className="kpi"><div className="eyebrow">Last snapshot</div><b>{s.lastSnap ? ist(s.lastSnap.ts) : "none yet"}</b><small>{s.lastSnap ? ago(s.lastSnap.ts, now) : ""}</small></div>
        <div className="kpi"><div className="eyebrow">Errors, last 24 h</div><b className={s.errors24.length ? "neg" : "pos"}>{s.errors24.length}</b><small>{s.errors24.length ? "see timeline" : "none logged"}</small></div>
        <div className="kpi"><div className="eyebrow">Mode</div><b>{s.demo ? "Simulated: no broker, no real orders" : s.dryRun === null ? "unknown" : s.dryRun ? "Dry run: no orders sent" : "Paper orders enabled"}</b></div>
        <div className="kpi"><div className="eyebrow">Gemini cost</div><b>${s.totalCost.toFixed(4)}</b><small>{s.tokensIn.toLocaleString()} in / {s.tokensOut.toLocaleString()} out tokens</small></div>
      </div>
      <div className="grid2">
        <Card title="Activity timeline" sub="newest first, IST">
          {s.timeline.length ? (
            <ul className="tl">
              {s.timeline.map((e, i) => (
                <li key={`${e.ts}-${i}`} className={`lv-${e.level}`}><time>{ist(e.ts)}</time><span>{e.text}</span></li>
              ))}
            </ul>
          ) : <Empty>No activity logged yet.</Empty>}
        </Card>
        <div>
          <Card title="Source trust" sub="(wins + 1) ÷ (closed + 2)">
            {s.trust.size ? (
              <ul className="trust">
                {[...s.trust.entries()].map(([name, v]) => (
                  <li key={name}><span>{name}</span><i><u style={{ width: `${v.trust * 100}%` }} /></i><b>{v.trust.toFixed(2)}</b><small>{v.wins}/{v.closed} wins</small></li>
                ))}
              </ul>
            ) : <Empty>No closed trades yet, so every source starts at the neutral 0.50.</Empty>}
          </Card>
          <Card title="Daily cost" sub="Gemini tokens × price; free tier logs $0">
            {s.dailyCost.length ? (
              <table><thead><tr><th>Day (ET)</th><th className="r">Cost (USD)</th></tr></thead>
                <tbody>{s.dailyCost.map((d) => <tr key={d.date}><td>{d.date}</td><td className="r">${d.cost.toFixed(4)}</td></tr>)}</tbody></table>
            ) : <Empty>No cost rows yet.</Empty>}
          </Card>
        </div>
      </div>
    </>
  );
}

/* ------------------------------------------------------------------- views */

function Overview({ s }: { s: Insights }) {
  const closed = s.completed.map((g) => ({ symbol: g.symbol, pnl: num(g.sell?.pnl) }));
  return (
    <>
      <div className="grid2 wide-left">
        <Card title="Portfolio value over time" sub="30-minute snapshots, IST hover">
          <div className="chart-wrap"><EquityCurve series={s.series} /></div>
        </Card>
        <Card title="Allocation" sub="share of portfolio value">
          <Allocation equity={s.equity} cash={s.cash} items={s.positionViews.map((p) => ({ symbol: p.symbol, value: p.marketValue }))} />
          {closed.length > 0 && (<><h3>Realised P&amp;L by closed trade</h3><PnlBars rows={closed} /></>)}
        </Card>
      </div>
      <Card title="Open positions" sub="with risk distance"><Positions s={s} /></Card>
    </>
  );
}

export function Summary({ s, now }: { s: Insights; now: Date }) {
  return (
    <>
      <StatusNote s={s} now={now} />
      <Hero s={s} />
      <Overview s={s} />
      <Card title="Latest AI decisions" sub="what the model considered and why"><DecisionFeed s={s} limit={4} /></Card>
    </>
  );
}

export function Full({ s, now }: { s: Insights; now: Date }) {
  return (
    <>
      <StatusNote s={s} now={now} />
      <Hero s={s} />
      <Overview s={s} />
      <Card title="AI decision feed" sub="every evaluated news item, with evidence and guardrail result" id="decisions" wide><DecisionFeed s={s} limit={30} /></Card>
      <Card title="Trades" sub="reason, evidence and outcome" id="trades" wide><TradeCards groups={s.all} trust={s.trust} demo={s.demo} /></Card>
      <h2 className="sect" id="risk">Risk and guardrail centre</h2>
      <RiskCentre s={s} now={now} />
      <h2 className="sect" id="system">System health</h2>
      <SystemPanel s={s} now={now} />
    </>
  );
}

/* ------------------------------------------------------------------ family */

export function Family({ s, family, now }: { s: Insights; family: number; now: Date }) {
  const share = s.equity / FAMILIES;
  const pnl = s.pnl / FAMILIES;
  return (
    <>
      <StatusNote s={s} now={now} />
      <FamilyPicker family={family} count={FAMILIES} demo={s.demo} />
      <div className="hero">
        <div className="hero-main">
          <div className="eyebrow">Family {family} share of portfolio (1/{FAMILIES})</div>
          <div className="hero-num">{money(share)}</div>
          <div className={`hero-pnl ${cls(pnl)}`}>{arrow(pnl)} {sign(pnl)}{money(pnl)} <span>share of P&amp;L</span></div>
          <div className="hero-sub">
            <span>Realised {sign(s.realised)}{money(s.realised / FAMILIES)}</span>
            <span>{s.open.length} open positions</span>
          </div>
        </div>
        <div className="hero-risk">
          <div className="eyebrow">How this is calculated</div>
          <p className="fine">Every trade is shared equally across the {FAMILIES} families. Family value is portfolio value ÷ {FAMILIES}, and family P&amp;L is trade P&amp;L ÷ {FAMILIES}. These are calculated allocations of the single paper portfolio, not separate accounts.</p>
        </div>
      </div>
      <div className="grid2 wide-left">
        <Card title="Your share of the allocation" sub={`each value ÷ ${FAMILIES}`}>
          <Allocation equity={s.equity / FAMILIES} cash={s.cash / FAMILIES} items={s.positionViews.map((p) => ({ symbol: p.symbol, value: p.marketValue / FAMILIES }))} />
        </Card>
        <Card title="Your share of performance" sub={`each value ÷ ${FAMILIES}`}>
          <dl className="kv">
            <dt>Realised P&amp;L</dt><dd className={cls(s.realised)}>{sign(s.realised)}{money(s.realised / FAMILIES)}</dd>
            <dt>Unrealised P&amp;L</dt><dd className={cls(s.positionViews.reduce((a, p) => a + p.unrealisedPl, 0))}>{sign(s.positionViews.reduce((a, p) => a + p.unrealisedPl, 0))}{money(s.positionViews.reduce((a, p) => a + p.unrealisedPl, 0) / FAMILIES)}</dd>
            <dt>Closed trades</dt><dd>{s.completed.length} ({s.completed.filter((g) => num(g.sell?.pnl) > 0).length} wins, {s.completed.filter((g) => num(g.sell?.pnl) < 0).length} losses)</dd>
            <dt>Open positions</dt><dd>{s.open.length}</dd>
          </dl>
          <p className="fine">Win and loss counts are shared by every family because each family holds the same 1/{FAMILIES} slice of every trade.</p>
        </Card>
      </div>
      <Card title="Trades in your share" sub={`P&L shown ÷ ${FAMILIES}`}>
        {s.all.length ? (
          <div className="scroll">
            <table>
              <thead><tr><th>Date (ET)</th><th>Symbol</th><th>Entry</th><th>Exit</th><th className="r">Your realised P&amp;L</th><th>Reason</th><th>Link</th></tr></thead>
              <tbody>
                {s.all.map((g) => {
                  const b = g.buy ?? g.sell!;
                  const sold = g.sell && g.sell.exit_reason !== "missing_at_broker" ? g.sell : undefined;
                  return (
                    <tr key={g.id}>
                      <td>{b.date_et}</td><td><b>{g.symbol}</b>{s.demo && <> <span className="chip c-demo">Simulated trade</span></>}</td>
                      <td>{g.buy ? `${g.buy.qty} @ ${money(num(g.buy.price))}` : ""}</td>
                      <td>{sold ? `${money(num(sold.price))} (${sold.exit_reason})` : g.sell ? "closed" : "open"}</td>
                      <td className={`r ${sold ? cls(num(sold.pnl)) : ""}`}>{sold ? money(num(sold.pnl) / FAMILIES) : "-"}</td>
                      <td className="reason">{g.buy?.reason}</td>
                      <td>{g.buy && isHttp(g.buy.news_url) ? <a href={g.buy.news_url} target="_blank" rel="noreferrer">{s.demo ? "Illustrative link, no real filing" : "news"}</a> : "-"}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : <Empty>No trades yet.</Empty>}
      </Card>
    </>
  );
}
