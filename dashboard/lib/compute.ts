import type { Row, Tabs } from "./data";

export const START_VALUE = 100000;
export const TARGET_TRADES = 20;
export const FAMILIES = 14;

export type Position = { symbol: string; qty: string; unrealized_pl?: string; market_value?: string };
export type TradeGroup = { id: string; symbol: string; buy?: Row; sell?: Row };

const num = (v: string | undefined) => {
  const n = Number(v);
  return Number.isFinite(n) ? n : 0;
};

export const etToday = () =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York" }).format(new Date());

function parse(payload: string | undefined): Record<string, unknown> {
  try {
    return JSON.parse(payload || "{}");
  } catch {
    return {};
  }
}

export function summarize(t: Tabs) {
  const snaps = t.reports.filter((r) => r.kind === "snapshot");
  const snap = snaps.length ? parse(snaps[snaps.length - 1].payload) : {};
  const equity = typeof snap.equity === "number" ? snap.equity : START_VALUE;
  const cash = typeof snap.cash === "number" ? snap.cash : START_VALUE;
  const positions = (Array.isArray(snap.positions) ? snap.positions : []) as Position[];

  const groups = new Map<string, TradeGroup>();
  for (const r of t.trades) {
    const g = groups.get(r.trade_id) ?? { id: r.trade_id, symbol: r.symbol };
    if (r.side === "buy") g.buy = r;
    if (r.side === "sell") g.sell = r;
    groups.set(r.trade_id, g);
  }
  const all = [...groups.values()].reverse();
  const completed = all.filter((g) => g.sell && g.sell.exit_reason !== "missing_at_broker");
  const open = all.filter((g) => g.buy && !g.sell);
  const realised = completed.reduce((s, g) => s + num(g.sell?.pnl), 0);

  const costByDay = new Map<string, number>();
  for (const c of t.costs) costByDay.set(c.date_et, (costByDay.get(c.date_et) ?? 0) + num(c.cost_usd));
  const dailyCost = [...costByDay.entries()].sort().reverse().map(([date, cost]) => ({ date, cost }));

  const buyDays = new Set(t.trades.filter((r) => r.side === "buy").map((r) => r.date_et));
  const days = [...new Set([...t.decisions, ...t.reports].map((r) => r.date_et).filter(Boolean))].sort().reverse();
  const quiet = days
    .filter((d) => !buyDays.has(d))
    .slice(0, 7)
    .map((date) => {
      const reasons = t.decisions.filter((r) => r.date_et === date && r.action === "no_trade").map((r) => r.reason);
      const rejected = t.decisions
        .filter((r) => r.date_et === date && r.action === "buy" && r.outcome?.startsWith("rejected"))
        .map((r) => `${r.symbol} ${r.outcome.replace("rejected: ", "")}`);
      const why = [...new Set([...reasons.slice(-2), ...rejected.slice(-2)])];
      return { date, reason: why.length ? why.join("; ") : "no news item passed the rules" };
    });

  return {
    equity,
    cash,
    pnl: equity - START_VALUE,
    realised,
    positions,
    open,
    completed,
    all,
    opened: all.filter((g) => g.buy).length,
    dailyCost,
    quiet,
    lastUpdate: snaps.length ? snaps[snaps.length - 1].ts : null,
  };
}

export const money = (v: number) => `${v < 0 ? "-" : ""}$${Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
export const pct = (v: number) => `${(v * 100).toFixed(1)}%`;
export { num };
