import { START_VALUE, money, pct } from "../lib/compute";
import { ist } from "../lib/format";
import type { SnapPoint } from "../lib/insights";

const W = 820, H = 270, L = 70, R = 18, T = 16, B = 30;

/** Portfolio value from the worker's 30-minute snapshots. X is snapshot order; faint lines mark each ET trading day. */
export function EquityCurve({ series }: { series: SnapPoint[] }) {
  if (series.length < 2) {
    return (
      <div className="chart-empty">
        Equity curve appears once two snapshots exist ({series.length} so far). Snapshots are saved on every market-hours run.
      </div>
    );
  }
  const step = Math.ceil(series.length / 240);
  const pts = series.filter((_, i) => i % step === 0 || i === series.length - 1);
  const vals = pts.map((p) => p.equity).concat(START_VALUE);
  let lo = Math.min(...vals), hi = Math.max(...vals);
  const pad = Math.max((hi - lo) * 0.15, 250);
  lo -= pad; hi += pad;
  const x = (i: number) => L + (i / (pts.length - 1)) * (W - L - R);
  const y = (v: number) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const line = pts.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.equity).toFixed(1)}`).join(" ");
  const last = pts[pts.length - 1];
  const up = last.equity >= START_VALUE;
  const ticks = [lo + pad, (lo + hi) / 2, hi - pad];
  const days: { i: number; d: string }[] = [];
  pts.forEach((p, i) => { if (i === 0 || p.date !== pts[i - 1].date) days.push({ i, d: p.date }); });
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="chart" role="img" aria-label={`Portfolio value over time, latest ${money(last.equity)}`}>
      {ticks.map((v) => (
        <g key={v}>
          <line x1={L} x2={W - R} y1={y(v)} y2={y(v)} className="grid" />
          <text x={L - 8} y={y(v) + 4} textAnchor="end" className="axis">${Math.round(v).toLocaleString("en-US")}</text>
        </g>
      ))}
      {days.map((d) => (
        <g key={d.d}>
          {d.i > 0 && <line x1={x(d.i)} x2={x(d.i)} y1={T} y2={H - B} className="daysep" />}
          <text x={x(d.i) + 4} y={H - 10} className="axis">{d.d.slice(5)} ET</text>
        </g>
      ))}
      <line x1={L} x2={W - R} y1={y(START_VALUE)} y2={y(START_VALUE)} className="base" />
      <text x={W - R} y={y(START_VALUE) - 6} textAnchor="end" className="axis">Start ${START_VALUE.toLocaleString("en-US")}</text>
      <path d={`${line} L${x(pts.length - 1)},${H - B} L${x(0)},${H - B} Z`} className={up ? "area up" : "area down"} />
      <path d={line} className={up ? "ln up" : "ln down"} />
      {pts.length <= 120 && pts.map((p, i) => (
        <circle key={p.ts} cx={x(i)} cy={y(p.equity)} r={3} className={up ? "dot up" : "dot down"}>
          <title>{`${ist(p.ts)}: ${money(p.equity)} (cash ${money(p.cash)})`}</title>
        </circle>
      ))}
      <circle cx={x(pts.length - 1)} cy={y(last.equity)} r={5} className={up ? "dot up" : "dot down"} />
    </svg>
  );
}

const PALETTE = ["#5b9cf6", "#2dd4bf", "#a78bfa", "#f59e0b", "#f472b6", "#84cc16", "#38bdf8", "#fb7185"];

/** Share of portfolio value: each open position plus cash. */
export function Allocation({ equity, cash, items }: { equity: number; cash: number; items: { symbol: string; value: number }[] }) {
  const parts = [...items.filter((i) => i.value > 0).map((i, k) => ({ label: i.symbol, value: i.value, color: PALETTE[k % PALETTE.length] })),
    { label: "Cash", value: cash, color: "#3b4658" }];
  const total = equity > 0 ? equity : parts.reduce((s, p) => s + p.value, 0);
  return (
    <div>
      <div className="alloc" role="img" aria-label="Portfolio allocation">
        {parts.map((p) => (
          <div key={p.label} style={{ width: `${Math.max(0, (p.value / total) * 100)}%`, background: p.color }} title={`${p.label} ${pct(p.value / total)}`} />
        ))}
      </div>
      <ul className="legend">
        {parts.map((p) => (
          <li key={p.label}><i style={{ background: p.color }} />{p.label}<b>{money(p.value)}</b><span>{pct(p.value / total)}</span></li>
        ))}
      </ul>
    </div>
  );
}

export type Tone = "ok" | "warn" | "bad" | "idle";

/** A limit meter: filled bar = current value, tick = the hard limit. */
export function LimitBar({ label, valueText, limitText, value, max, marker, tone, note }: {
  label: string; valueText: string; limitText: string; value: number; max: number; marker?: number; tone: Tone; note?: string;
}) {
  const w = Math.min(100, Math.max(0, (value / max) * 100));
  return (
    <div className="limit">
      <div className="limit-top"><span>{label}</span><b className={`t-${tone}`}>{valueText}</b></div>
      <div className="meter">
        <div className={`fill f-${tone}`} style={{ width: `${w}%` }} />
        {marker !== undefined && <div className="tick" style={{ left: `${Math.min(100, (marker / max) * 100)}%` }} />}
      </div>
      <div className="limit-bot"><span>{limitText}</span>{note && <span>{note}</span>}</div>
    </div>
  );
}

/** Realised P&L for each closed trade. */
export function PnlBars({ rows }: { rows: { symbol: string; pnl: number }[] }) {
  const max = Math.max(...rows.map((r) => Math.abs(r.pnl)), 1);
  return (
    <ul className="pnl">
      {rows.map((r, i) => (
        <li key={`${r.symbol}-${i}`}>
          <span>{r.symbol}</span>
          <div className="pnl-track"><div className={r.pnl >= 0 ? "pos-bg" : "neg-bg"} style={{ width: `${(Math.abs(r.pnl) / max) * 100}%` }} /></div>
          <b className={r.pnl >= 0 ? "pos" : "neg"}>{r.pnl >= 0 ? "+" : ""}{money(r.pnl)}</b>
        </li>
      ))}
    </ul>
  );
}
