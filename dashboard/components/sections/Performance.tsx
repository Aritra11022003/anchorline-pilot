import { START_VALUE, money, pct } from "../../lib/compute";
import type { Ctx } from "../../lib/ctx";
import { MIN_RATIO_TRADES } from "../../lib/derive";
import { makeHref } from "../../lib/query";
import { PnlBars } from "../Charts";
import { HoverChart } from "../HoverChart";
import { Chip, Empty, Panel, cls, sign } from "../ui";
import { equityPoints } from "./Overview";

const Unavailable = ({ need, have }: { need: string; have: string }) => <span className="na" title={`Needs ${need}; have ${have}`}>Needs {need} ({have})</span>;

export function Performance({ c }: { c: Ctx }) {
  const { s, perf, demo } = c;
  const h = (v: string, p?: Record<string, string>) => makeHref(v, demo, p);
  const closedRows = c.trades.filter((t) => t.status === "closed" && t.pnl !== undefined);
  const enough = perf.n >= MIN_RATIO_TRADES;
  const have = `${perf.n} closed`;
  return (
    <>
      <div className="note n-idle">
        <b>Small samples are not performance.</b> Ratios such as win rate and average win or loss are shown only from {MIN_RATIO_TRADES} closed trades. Until then you see the raw counts and individual trades. The pilot target is {perf.target} completed trades.
      </div>
      <div className="kpis">
        <div className="kpi-box"><span className="eyebrow">Realised P&amp;L</span><b className={`kpi-v ${cls(perf.realised)}`}>{sign(perf.realised)}{money(perf.realised)}</b><small>from {perf.n} closed trade(s)</small></div>
        <div className="kpi-box"><span className="eyebrow">Unrealised P&amp;L</span><b className={`kpi-v ${cls(perf.unrealised)}`}>{sign(perf.unrealised)}{money(perf.unrealised)}</b><small>{s.open.length} open position(s), last snapshot</small></div>
        <div className="kpi-box"><span className="eyebrow">Wins / losses</span><b className="kpi-v">{perf.wins} / {perf.losses}</b><small>{perf.flat ? `${perf.flat} flat · ` : ""}win rate {perf.winRate !== null ? pct(perf.winRate) : <Unavailable need={`${MIN_RATIO_TRADES} trades`} have={have} />}</small></div>
        <div className="kpi-box"><span className="eyebrow">Average holding</span><b className="kpi-v">{perf.avgHold !== null ? `${perf.avgHold.toFixed(1)} d` : "n/a"}</b><small>{perf.n ? `across ${perf.n} closed trade(s), trading days` : "no closed trades yet"}</small></div>
        <div className="kpi-box"><span className="eyebrow">Avg win / avg loss</span><b className="kpi-v">{enough && perf.avgWin !== null ? money(perf.avgWin) : "n/a"} / {enough && perf.avgLoss !== null ? money(perf.avgLoss) : "n/a"}</b><small>{enough ? "closed trades only" : <Unavailable need={`${MIN_RATIO_TRADES} trades`} have={have} />}</small></div>
        <a className="kpi-link" href={h("trades", { tab: "closed" })}><span className="eyebrow">Target progress</span><b className="kpi-v">{perf.progress} / {perf.target}</b><small>completed trades</small></a>
      </div>
      <Panel title="Portfolio equity curve" sub="30-minute snapshots, hover for detail">
        <div className="chart-wrap"><HoverChart points={equityPoints(c)} baseline={START_VALUE} baselineLabel="Start $100,000" label="Portfolio equity curve" empty={`The curve appears once two snapshots exist (${s.series.length} so far).`} /></div>
      </Panel>
      <div className="grid2">
        <Panel title="Cumulative realised P&L" sub="by exit date, one point per closed trade">
          <div className="chart-wrap"><HoverChart points={c.perf.series} baseline={0} baselineLabel="Break-even" label="Cumulative realised P&L" empty={`Appears once two trades have closed (${perf.n} so far).`} /></div>
        </Panel>
        <Panel title="Trade outcomes" sub="realised P&L per closed trade">
          {closedRows.length ? <PnlBars rows={closedRows.map((t) => ({ symbol: t.symbol, pnl: t.pnl! }))} /> : <Empty>No trade has closed yet.</Empty>}
          {perf.best && perf.worst && perf.n > 1 && <p className="fine">Best {perf.best.symbol} {sign(perf.best.pnl!)}{money(perf.best.pnl!)} · worst {perf.worst.symbol} {sign(perf.worst.pnl!)}{money(perf.worst.pnl!)}</p>}
        </Panel>
      </div>
      <Panel title="Performance by symbol" sub="closed trades plus open unrealised">
        {perf.bySymbol.length ? (
          <div className="scroll"><table className="dt"><thead><tr><th>Symbol</th><th className="r">Closed</th><th className="r">Wins</th><th className="r">Realised</th><th className="r">Open unrealised</th></tr></thead>
            <tbody>{perf.bySymbol.map((r) => (
              <tr key={r.symbol}><td><a className="rowlink" href={h("trades", { symbol: r.symbol })}><b>{r.symbol}</b></a></td><td className="r">{r.closed}</td><td className="r">{r.wins}</td>
                <td className={`r ${cls(r.realised)}`}>{r.closed ? `${sign(r.realised)}${money(r.realised)}` : "-"}</td><td className={`r ${cls(r.openUnrealised)}`}>{r.openUnrealised ? `${sign(r.openUnrealised)}${money(r.openUnrealised)}` : "-"}</td></tr>
            ))}</tbody></table></div>
        ) : <Empty>No trades yet, so there is nothing to break down.</Empty>}
      </Panel>
      <Panel title="Source credibility and outcomes" sub="trust = (wins + 1) ÷ (completed + 2)">
        {perf.bySource.length ? (
          <div className="scroll"><table className="dt"><thead><tr><th>Source</th><th className="r">Trust</th><th className="r">Evaluated</th><th className="r">Approved buys</th><th className="r">Dry-run (no order)</th><th className="r">{demo ? "Simulated orders" : "Paper orders placed"}</th><th className="r">Rejected</th><th className="r">Completed trades</th><th className="r">Wins</th><th>Sample</th></tr></thead>
            <tbody>{perf.bySource.map((r) => (
              <tr key={r.source}><td><b>{r.source}</b></td><td className="r">{r.trust !== null ? r.trust.toFixed(2) : "0.50 (neutral)"}</td><td className="r">{r.evaluated}</td><td className="r">{r.approved}</td><td className="r">{r.dry}</td><td className="r">{r.placed}</td><td className="r">{r.rejected}</td><td className="r">{r.completed}</td><td className="r">{r.wins}</td>
                <td>{r.completed >= 5 ? <Chip tone="ok">Usable</Chip> : <Chip tone="idle">Too few closed trades</Chip>}</td></tr>
            ))}</tbody></table></div>
        ) : <Empty>No source has been evaluated yet.</Empty>}
        <p className="fine">Approved buys passed every guardrail; they split into dry-run approvals (no order) and orders placed. Only completed (closed) trades move trust, so with few trades it mostly reflects the neutral starting value. Dry-run decisions are never counted as paper buys.</p>
      </Panel>
    </>
  );
}
