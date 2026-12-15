"use client";

import { useRef, useState } from "react";

export type HoverPoint = { value: number; tip: string; group: string };
const W = 820, H = 270, L = 72, R = 18, T = 16, B = 30;

/** Line chart with a hover crosshair and tooltip. Geometry is computed per render from the given points; the only client state is the hovered index. */
export function HoverChart({ points, baseline, baselineLabel, label, empty }: {
  points: HoverPoint[]; baseline?: number; baselineLabel?: string; label: string; empty: string;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const ref = useRef<SVGSVGElement>(null);
  if (points.length < 2) return <div className="chart-empty">{empty}</div>;
  const vals = points.map((p) => p.value).concat(baseline === undefined ? [] : [baseline]);
  let lo = Math.min(...vals), hi = Math.max(...vals);
  const pad = Math.max((hi - lo) * 0.15, 1);
  lo -= pad; hi += pad;
  const x = (i: number) => L + (i / (points.length - 1)) * (W - L - R);
  const y = (v: number) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const line = points.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.value).toFixed(1)}`).join(" ");
  const last = points[points.length - 1];
  const up = last.value >= (baseline ?? points[0].value);
  const ticks = [lo + pad, (lo + hi) / 2, hi - pad];
  const groups: { i: number; g: string }[] = [];
  points.forEach((p, i) => { if (i === 0 || p.group !== points[i - 1].group) groups.push({ i, g: p.group }); });
  const fmt = (v: number) => `$${Math.round(v).toLocaleString("en-US")}`;
  const move = (e: React.MouseEvent | React.TouchEvent) => {
    const r = ref.current?.getBoundingClientRect();
    if (!r) return;
    const cx = "touches" in e ? e.touches[0].clientX : e.clientX;
    const px = ((cx - r.left) / r.width) * W;
    setHover(Math.max(0, Math.min(points.length - 1, Math.round(((px - L) / (W - L - R)) * (points.length - 1)))));
  };
  const hp = hover === null ? null : points[hover];
  const tipX = hover === null ? 0 : x(hover);
  return (
    <div className="hc" data-testid="hover-chart">
      <svg ref={ref} viewBox={`0 0 ${W} ${H}`} className="chart" role="img" aria-label={label}
        onMouseMove={move} onMouseLeave={() => setHover(null)} onTouchMove={move} onTouchEnd={() => setHover(null)}>
        {ticks.map((v) => (
          <g key={v}><line x1={L} x2={W - R} y1={y(v)} y2={y(v)} className="grid" /><text x={L - 8} y={y(v) + 4} textAnchor="end" className="axis">{fmt(v)}</text></g>
        ))}
        {groups.map((g) => (
          <g key={g.g}>{g.i > 0 && <line x1={x(g.i)} x2={x(g.i)} y1={T} y2={H - B} className="daysep" />}<text x={x(g.i) + 4} y={H - 10} className="axis">{g.g.slice(5)}</text></g>
        ))}
        {baseline !== undefined && (<><line x1={L} x2={W - R} y1={y(baseline)} y2={y(baseline)} className="base" /><text x={W - R} y={y(baseline) - 6} textAnchor="end" className="axis">{baselineLabel}</text></>)}
        <path d={`${line} L${x(points.length - 1)},${H - B} L${x(0)},${H - B} Z`} className={up ? "area up" : "area down"} />
        <path d={line} className={up ? "ln up" : "ln down"} />
        <circle cx={x(points.length - 1)} cy={y(last.value)} r={4.5} className={up ? "dot up" : "dot down"} />
        {hp && (<><line x1={tipX} x2={tipX} y1={T} y2={H - B} className="cross" /><circle cx={tipX} cy={y(hp.value)} r={5} className={up ? "dot up" : "dot down"} /></>)}
      </svg>
      {hp && <div className="tip" style={{ left: `${Math.min(88, Math.max(12, (tipX / W) * 100))}%` }} role="status">{hp.tip}</div>}
    </div>
  );
}
