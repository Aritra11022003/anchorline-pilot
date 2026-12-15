import { money, pct } from "../../lib/compute";
import type { Ctx } from "../../lib/ctx";
import { ist } from "../../lib/format";
import { makeHref } from "../../lib/query";
import { LimitBar, type Tone } from "../Charts";
import { Chip, Empty, Panel } from "../ui";

type Rule = { name: string; tone: Tone; status: string; now: string; room: string; means: string };

export function riskRules(c: Ctx): Rule[] {
  const { s } = c;
  const set = s.settings;
  const buys = c.trades;
  const maxBuy = Math.round(buys.reduce((m, t) => Math.max(m, t.notional), 0) * 100) / 100;
  const driftBy = Math.round((maxBuy - 5000) * 100) / 100;
  const sizeRejected = c.recs.filter((r) => r.checks.some((k) => k.id === "size" && k.state === "fail")).length;
  const slots = Math.max(0, Math.floor((s.cash - 20000) / 5000));
  const nearest = s.positionViews.filter((p) => p.stopGapPp !== undefined).sort((a, b) => a.stopGapPp! - b.stopGapPp!)[0];
  const dupOpen = new Set(s.positionViews.map((p) => p.symbol)).size !== s.positionViews.length;
  const sellsWithoutBuy = s.all.filter((g) => g.sell && !g.buy).length;
  const lowConf = c.recs.filter((r) => r.kind === "lowconf").length;
  return [
    { name: "Cash reserve ≥ $20,000", tone: s.cash < 20000 ? "bad" : s.cash < 25000 ? "warn" : "ok", status: s.cash < 20000 ? "Breached" : s.cash < 25000 ? "Close" : "Healthy",
      now: money(s.cash), room: s.cash >= 20000 ? `${money(s.cash - 20000)} headroom, room for ${slots} more $5,000 buy(s)` : `${money(20000 - s.cash)} short`,
      means: "A buy that would take cash below $20,000 is rejected. When headroom is under $5,000 the system cannot open new positions until an exit frees cash." },
    { name: "Maximum buy $5,000", tone: maxBuy > 5000 ? "warn" : "ok", status: maxBuy > 5000 ? "Fill above $5,000" : "Fills within limit",
      now: buys.length ? `Largest actual fill ${money(maxBuy)}` : "No fills yet",
      room: maxBuy > 5000 ? `${money(driftBy)} above the limit. Fill drift after pre-trade approval, reported separately from guardrail breaches; the pre-trade estimate was not recorded` : `${sizeRejected} proposed buy(s) rejected pre-trade for size`,
      means: "The limit is applied to the worker’s pre-trade estimate. The broker fill can come in slightly higher, so actual fills are listed here as facts, never as proof the limit held." },
    { name: "Single stock ≤ 10% of portfolio", tone: s.largest > 0.1 ? "bad" : s.largest >= 0.08 ? "warn" : "ok", status: s.largest > 0.1 ? "Breached" : s.largest >= 0.08 ? "Close" : "Healthy",
      now: `Largest ${pct(s.largest)}`, room: `${pct(Math.max(0, 0.1 - s.largest))} of the portfolio before the cap`,
      means: "A buy that would take one symbol above 10% of portfolio value is rejected." },
    { name: "New entries per day ≤ 4", tone: s.entriesToday >= s.entryLimit ? "warn" : "ok", status: s.entriesToday >= s.entryLimit ? "Limit reached" : "Within limit",
      now: `${s.entriesToday} of ${s.entryLimit} today (ET)`, room: `${Math.max(0, s.entryLimit - s.entriesToday)} entries left today${set.max_entries_per_day < 4 ? `; email lowered the limit to ${set.max_entries_per_day}` : ""}`,
      means: "Once the limit is reached, further model buys are rejected until the next US trading day." },
    { name: "Long only", tone: sellsWithoutBuy ? "bad" : "ok", status: sellsWithoutBuy ? "Anomaly" : "Within limit",
      now: sellsWithoutBuy ? `${sellsWithoutBuy} sell(s) without a buy` : "Every recorded sell closes an earlier buy", room: "Short selling is not possible",
      means: "The model can only propose buys. Sells happen only as exits (3rd trading day or −8% stop)." },
    { name: "One open position per symbol", tone: dupOpen ? "bad" : "ok", status: dupOpen ? "Anomaly" : "Within limit",
      now: `${s.positionViews.length} open symbol(s), ${dupOpen ? "duplicates found" : "no duplicates"}`, room: "A second buy in an open symbol is rejected",
      means: "Prevents stacking exposure in a stock by repeating the same news." },
    { name: "Confidence threshold", tone: "ok", status: `Set to ${set.confidence_threshold.toFixed(2)}`,
      now: `${lowConf} buy(s) rejected for low confidence`, room: "Hard floor 0.60; email can only raise it",
      means: "Buys below the threshold are rejected, however attractive the story reads." },
    { name: "New entries", tone: set.paused ? "warn" : "ok", status: set.paused ? "Paused" : "Active",
      now: set.paused ? "PAUSED by email command" : "Active", room: "Exits keep running while paused", means: "A PAUSE email stops new buys without touching open positions." },
    { name: "Exit rules", tone: nearest && nearest.stopGapPp! < 3 ? "warn" : "ok", status: nearest && nearest.stopGapPp! < 3 ? "A stop is close" : "Normal",
      now: nearest ? `${nearest.symbol} is ${nearest.stopGapPp!.toFixed(1)} points above its −8% stop` : "No open positions", room: "Exit on the 3rd trading day or at −8%",
      means: "Positions are sold automatically. Stops are checked at each run (every 30 minutes), so a fast move can overshoot −8% before the sell." },
  ];
}

export function Risk({ c }: { c: Ctx }) {
  const { s, demo } = c;
  const rules = riskRules(c);
  const rej = c.recs.filter((r) => r.kind === "blocked" || r.kind === "lowconf");
  const warns = s.timeline.filter((e) => e.level === "warn" || e.level === "error");
  return (
    <>
      <div className="note n-idle"><b>Fixed rules, enforced in code.</b> The worker enforces these limits before any order. Email can only tighten soft settings; it cannot change the hard rules. This page reports what the recorded data shows.</div>
      <div className="rules">
        {rules.map((r) => (
          <article key={r.name} className={`rule r-${r.tone}`}>
            <header><h2>{r.name}</h2><Chip tone={r.tone}>{r.status}</Chip></header>
            <p className="rule-now">{r.now}</p>
            <p className="rule-room">{r.room}</p>
            <p className="fine">{r.means}</p>
          </article>
        ))}
      </div>
      <div className="grid2">
        <Panel title="Live exposure" sub="current usage against the limits">
          <LimitBar label="Cash vs $20,000 reserve" valueText={money(s.cash)} limitText="Floor $20,000" value={s.cash} max={Math.max(s.equity, s.cash, 1)} marker={20000} tone={s.cash < 20000 ? "bad" : s.cash < 25000 ? "warn" : "ok"} />
          <LimitBar label="Largest position vs 10% cap" valueText={pct(s.largest)} limitText="Cap 10%" value={s.largest} max={0.12} marker={0.1} tone={s.largest > 0.1 ? "bad" : s.largest >= 0.08 ? "warn" : "ok"} />
          <LimitBar label="Entries today" valueText={`${s.entriesToday} / ${s.entryLimit}`} limitText="Max 4 per US trading day" value={s.entriesToday} max={Math.max(s.entryLimit, 1)} tone={s.entriesToday >= s.entryLimit ? "warn" : "ok"} />
        </Panel>
        <Panel title="Warnings and errors" sub="from the worker log">
          {warns.length ? (
            <ul className="tl">{warns.slice(0, 8).map((e, i) => <li key={`${e.ts}-${i}`} className={`lv-${e.level}`}><time>{ist(e.ts)}</time><span>{e.text}</span></li>)}</ul>
          ) : <Empty>No warnings or errors are logged.</Empty>}
        </Panel>
      </div>
      <Panel title="Guardrail rejections" sub={`${rej.length} proposed buy(s) stopped`}>
        {rej.length ? (
          <ul className="rej2">
            {rej.map((r) => (
              <li key={r.id}><time>{ist(r.ts)}</time><b>{r.symbol}</b><span>{r.verdict}</span><a href={makeHref("decisions", demo, { d: r.id })}>Why</a></li>
            ))}
          </ul>
        ) : <Empty>No proposed buy has been blocked.</Empty>}
      </Panel>
    </>
  );
}
