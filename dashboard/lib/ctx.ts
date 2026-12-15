import type { Tabs } from "./data";
import { buildAlerts, buildNews, buildOps, buildPerf, buildRecs, buildTrades, type Alert, type NewsItem, type OpsItem, type Perf, type Rec, type TradeRec } from "./derive";
import type { Insights } from "./insights";
import type { Query } from "./query";

export type Ctx = {
  s: Insights; recs: Rec[]; news: NewsItem[]; trades: TradeRec[]; perf: Perf; alerts: Alert[]; ops: OpsItem[];
  demo: boolean; now: Date; q: Query; fetchedAt: number | null;
};

/** One pass over the already-analysed data. Reuses analyze(); adds no new calculation of portfolio value, cash or P&L. */
export function buildCtx(t: Tabs, s: Insights, now: Date, demo: boolean, q: Query, fetchedAt: number | null): Ctx {
  const recs = buildRecs(t, s);
  const trades = buildTrades(s, recs);
  return {
    s, recs, news: buildNews(recs), trades, perf: buildPerf(s, trades, recs), alerts: buildAlerts(s, recs, trades),
    ops: buildOps(t, s, now, !demo), demo, now, q, fetchedAt,
  };
}
