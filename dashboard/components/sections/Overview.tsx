import { START_VALUE, TARGET_TRADES, money, pct } from "../../lib/compute";
import type { Ctx } from "../../lib/ctx";
import { todayActivity } from "../../lib/derive";
import { ago, ist } from "../../lib/format";
import { makeHref } from "../../lib/query";
import { Allocation } from "../Charts";
import { HoverChart } from "../HoverChart";
import { StatusNote, Positions } from "../Views";
import { Chip, Empty, Kpi, Panel, StageChip, arrow, cls, sign } from "../ui";

export function equityPoints(c: Ctx) {
  const series = c.s.series;
  const step = Math.ceil(series.length / 240);
  return series.filter((_, i) => i % step === 0 || i === series.length - 1)
    .map((p) => ({ value: p.equity, group: p.date, tip: `${ist(p.ts)}: ${money(p.equity)} (cash ${money(p.cash)})` }));
}

export function Overview({ c }: { c: Ctx }) {
  const { s, demo } = c;
  const h = (v: string, p?: Record<string, string>) => makeHref(v, demo, p);
  const invested = s.positionViews.reduce((a, p) => a + p.marketValue, 0) / (s.equity || 1);
  const unreal = c.perf.unrealised;
  const act = todayActivity(s, c.recs);
  const stateText = demo ? "Demo data" : { live: "Live", stale: "Stale", market_closed: "Market closed", no_run: "No run yet" }[s.state];
  const noRun = !demo && s.state === "no_run";
  return (
    <>
      <StatusNote s={s} now={c.now} />
      <div className="kpis">
        <Kpi href={h("performance")} label="Portfolio value" value={money(s.equity)} tone={cls(s.pnl)}
          sub={<><span className={cls(s.pnl)}>{arrow(s.pnl)} {sign(s.pnl)}{money(s.pnl)} ({sign(s.pnl)}{pct(s.pnl / START_VALUE)})</span> since {money(START_VALUE)} start</>} />
        <Kpi href={h("risk")} label="Cash" value={money(s.cash)} tone={s.cash < 20000 ? "neg" : ""}
          sub={s.cash >= 20000 ? `${money(s.cash - 20000)} above the $20,000 reserve` : `${money(20000 - s.cash)} below the $20,000 reserve`} />
        <Kpi href={h("trades", { tab: "open" })} label="Open positions" value={String(s.open.length)} sub={`${pct(invested)} invested, largest ${pct(s.largest)}`} />
        <Kpi href={h("performance")} label="P&L split" value={<><span className={cls(s.realised)}>{sign(s.realised)}{money(s.realised)}</span> <small className="inl">realised</small></>}
          sub={<><span className={cls(unreal)}>{sign(unreal)}{money(unreal)}</span> unrealised</>} />
        <Kpi href={h("trades", { tab: "closed" })} label="Trade target" value={`${s.completed.length} / ${TARGET_TRADES}`} sub={`${s.opened} opened, ${Math.max(0, TARGET_TRADES - s.completed.length)} completions to go`} />
        <Kpi href={h("operations")} label="System" value={stateText}
          sub={s.lastRun ? `Last run ${ago(s.lastRun.ts, c.now)}` : "No run logged yet"} />
      </div>

      {noRun && (
        <Panel title="Waiting for the first market-hours run">
          <Empty title="Nothing has been recorded yet, and that is expected before the first run.">
            Once the worker completes a run during US market hours, this page fills in with the equity curve, positions, AI decisions with their evidence, and guardrail results. Until then every figure is the $100,000 starting balance.
          </Empty>
          <p className="empty-links">
            <a href={h("operations")}>Check system operations</a><a href={h("risk")}>See the risk rules</a><a href={h("intelligence")}>How news is recorded</a>
            <a href={makeHref("overview", true)}>Explore the demo with fictional data</a>
          </p>
        </Panel>
      )}

      <div className="grid2 wide-left">
        <Panel title="Needs attention" sub="derived from recorded data">
          {c.alerts.length ? (
            <ul className="alerts">
              {c.alerts.map((a) => (
                <li key={a.text} className={`al-${a.tone}`}><Chip tone={a.tone === "info" ? "info" : a.tone}>{a.tone === "bad" ? "Action" : a.tone === "warn" ? "Watch" : "Info"}</Chip><span>{a.text}</span><a href={h(a.page, a.params)}>Open</a></li>
              ))}
            </ul>
          ) : <Empty>Nothing needs attention: no limit is near, no errors are logged and data is current.</Empty>}
        </Panel>
        <Panel title="Today" sub={`trading date ${s.today} ET`}>
          <ul className="today">
            <li><a href={h("decisions", { from: s.today, to: s.today })}><b>{act.evaluated}</b>news items evaluated</a></li>
            <li><a href={h("decisions", { from: s.today, to: s.today, outcome: "executed" })}><b>{act.orders}</b>{demo ? "simulated orders" : "paper orders placed"}</a></li>
            {act.dry > 0 && <li><a href={h("decisions", { from: s.today, to: s.today, outcome: "dry" })}><b>{act.dry}</b>dry-run approvals (no order)</a></li>}
            <li><a href={h("decisions", { from: s.today, to: s.today, outcome: "rejected" })}><b>{act.rejected}</b>rejected by rules</a></li>
            <li><a href={h("trades", { tab: "closed" })}><b>{act.exits}</b>exits</a></li>
            <li><a href={h("operations")}><b>{act.errors}</b>errors (24 h)</a></li>
          </ul>
        </Panel>
      </div>

      <div className="grid2 wide-left">
        <Panel title="Portfolio value over time" sub="30-minute snapshots, hover for detail">
          <div className="chart-wrap">
            <HoverChart points={equityPoints(c)} baseline={START_VALUE} baselineLabel="Start $100,000" label="Portfolio value over time"
              empty={`The equity curve appears once two snapshots exist (${s.series.length} so far). Snapshots are saved on every market-hours run.`} />
          </div>
        </Panel>
        <Panel title="Allocation" sub="share of portfolio value">
          <Allocation equity={s.equity} cash={s.cash} items={s.positionViews.map((p) => ({ symbol: p.symbol, value: p.marketValue }))} />
        </Panel>
      </div>

      <Panel title="Open positions" sub="with distance to the −8% stop" action={<a className="more" href={h("trades", { tab: "open" })}>Open trade book</a>}><Positions s={s} /></Panel>

      <Panel title="Recent AI decisions" sub="select one for evidence, guardrails and traceability" action={<a className="more" href={h("decisions")}>All decisions</a>}>
        {c.recs.length ? (
          <ul className="recent">
            {c.recs.slice(0, 5).map((r) => (
              <li key={r.id}>
                <a href={h("decisions", { d: r.id })}><b>{r.symbol}</b><span className="act">{r.action.toUpperCase()}</span></a>
                <StageChip stage={r.stage} />
                <span className="why-s">{r.reason}</span>
                <span className="conf-s">{r.confidence !== null ? `${Math.round(r.confidence * 100)}%` : ""}</span>
                <time>{ist(r.ts)}</time>
              </li>
            ))}
          </ul>
        ) : <Empty>No evaluated news items yet. Decisions appear here after the first market-hours run reaches Gemini.</Empty>}
      </Panel>
    </>
  );
}
