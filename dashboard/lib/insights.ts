// Derived views built only from real sheet rows. Nothing here is estimated or sample data.
import type { Row, Tabs } from "./data";
import { num, summarize, type TradeGroup } from "./compute";
import { addSessions, hostOf, marketOpenApprox, sessionsSince, validTs } from "./format";

export type Settings = {
  paused: boolean;
  max_entries_per_day: number;
  confidence_threshold: number;
  report_hour_utc: number;
  watchlist_subset: string[] | null;
};
export const DEFAULT_SETTINGS: Settings = {
  paused: false, max_entries_per_day: 4, confidence_threshold: 0.6, report_hour_utc: 14, watchlist_subset: null,
};

export type DataState = "live" | "stale" | "market_closed" | "no_run";
export const STALE_AFTER_MIN = 75; // the worker runs every 30 minutes

const parse = (p?: string): Record<string, unknown> => {
  try {
    return JSON.parse(p || "{}");
  } catch {
    return {};
  }
};

export type SnapPoint = { ts: string; date: string; equity: number; cash: number };
export type PositionView = {
  symbol: string; qty: number; marketValue: number; unrealisedPl: number; exposure: number;
  entry?: number; unrealisedPct?: number; stopGapPp?: number;
  entryDate?: string; day?: number; exitDate?: string; group?: TradeGroup;
};
export type DecisionView = {
  ts: string; date: string; symbol: string; action: string; confidence: number | null; source: string;
  trust: number | null; url: string; host: string; reason: string; outcome: string;
  kind: "executed" | "dry" | "blocked" | "lowconf" | "notbuy";
  verdict: string;
};
export type TimelineEvent = { ts: string; kind: string; level: string; text: string };

export function analyze(t: Tabs, now: Date) {
  const base = summarize(t);
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York" }).format(now);

  // Equity history from the worker's snapshot rows.
  const snapRows = t.reports.filter((r) => r.kind === "snapshot");
  const series: SnapPoint[] = snapRows
    .map((r) => {
      const p = parse(r.payload);
      return { ts: r.ts, date: r.date_et, equity: Number(p.equity), cash: Number(p.cash) };
    })
    .filter((p) => validTs(p.ts) && Number.isFinite(p.equity));
  const lastSnap = series[series.length - 1];
  const runRows = t.reports.filter((r) => r.kind === "run");
  const lastRun = runRows[runRows.length - 1];
  const dryRun = lastRun ? parse(lastRun.payload).dry_run === true : null;

  let state: DataState;
  if (!lastSnap && !lastRun) state = "no_run";
  else if (!marketOpenApprox(now)) state = "market_closed";
  else if (!lastSnap || now.getTime() - Date.parse(lastSnap.ts) > STALE_AFTER_MIN * 60000) state = "stale";
  else state = "live";

  // Settings: latest "setting" row holds the full soft-settings object.
  const settingRows = t.reports.filter((r) => r.kind === "setting");
  const settings: Settings = { ...DEFAULT_SETTINGS, ...(settingRows.length ? (parse(settingRows[settingRows.length - 1].payload) as Partial<Settings>) : {}) };
  const settingsChanged = settingRows.length > 0;

  // Source trust: Sources tab is append-only, latest row per source wins.
  const trust = new Map<string, { wins: number; closed: number; trust: number }>();
  for (const r of t.sources) if (r.source) trust.set(r.source, { wins: num(r.wins), closed: num(r.closed), trust: num(r.trust) });

  // Open positions joined with their entry trade.
  const equity = base.equity;
  const openBySymbol = new Map(base.open.map((g) => [g.symbol, g]));
  const views: PositionView[] = base.positions.map((p) => {
    const g = openBySymbol.get(p.symbol);
    const qty = num(p.qty);
    const mv = num(p.market_value);
    const entry = g?.buy ? num(g.buy.price) : undefined;
    const pct = entry && qty ? mv / qty / entry - 1 : undefined;
    const entryDate = g?.buy?.date_et;
    return {
      symbol: p.symbol, qty, marketValue: mv, unrealisedPl: num(p.unrealized_pl), exposure: equity ? mv / equity : 0,
      entry, unrealisedPct: pct, stopGapPp: pct === undefined ? undefined : (pct + 0.08) * 100,
      entryDate, day: entryDate ? sessionsSince(entryDate, today) : undefined,
      exitDate: entryDate ? addSessions(entryDate, 3) : undefined, group: g,
    };
  });
  for (const g of base.open) {
    if (!views.some((v) => v.symbol === g.symbol) && g.buy) {
      const entryDate = g.buy.date_et;
      views.push({
        symbol: g.symbol, qty: num(g.buy.qty), marketValue: 0, unrealisedPl: 0, exposure: 0, entry: num(g.buy.price),
        entryDate, day: sessionsSince(entryDate, today), exitDate: addSessions(entryDate, 3), group: g,
      });
    }
  }

  // Decision feed: every evaluated item, newest first (no_trade rows are run-level notes, kept separate).
  const decisions: DecisionView[] = t.decisions
    .filter((r) => r.action && r.action !== "no_trade")
    .map((r) => {
      const o = r.outcome ?? "";
      const kind: DecisionView["kind"] = o.startsWith("ordered") ? "executed" : o.startsWith("dry_run") ? "dry"
        : o.startsWith("rejected: confidence") ? "lowconf" : o.startsWith("rejected") || o.startsWith("order_failed") ? "blocked" : "notbuy";
      const tr = trust.get(r.source);
      const verdict = kind === "executed" ? "All hard guardrails passed; order placed."
        : kind === "dry" ? "All hard guardrails passed; dry run, no order sent."
        : kind === "notbuy" ? "Not a buy proposal, so no guardrail was needed."
        : o.replace(/^rejected: /, "").replace(/^order_failed: ?/, "Order failed: ");
      return {
        ts: r.ts, date: r.date_et, symbol: r.symbol, action: r.action, confidence: r.confidence === "" ? null : num(r.confidence),
        source: r.source, trust: tr ? tr.trust : null, url: r.news_url, host: hostOf(r.news_url), reason: r.reason, outcome: o, kind, verdict,
      };
    })
    .reverse();

  const rejections = decisions.filter((d) => d.kind === "blocked" || d.kind === "lowconf");

  // Guardrail usage.
  const entriesToday = t.trades.filter((r) => r.side === "buy" && r.date_et === today).length;
  const entryLimit = Math.min(4, settings.max_entries_per_day);
  const largest = views.reduce((m, v) => Math.max(m, v.exposure), 0);

  // System: timeline, errors, costs.
  const dayAgo = now.getTime() - 86400000;
  const errors24 = t.reports.filter((r) => r.kind === "error" && validTs(r.ts) && Date.parse(r.ts) > dayAgo);
  const label: Record<string, string> = {
    run: "Run completed", error: "Error", warn: "Warning", setting: "Setting changed", email_seen: "Email command handled",
    email_ignored: "Emails ignored (other senders)", daily: "Daily report sent", dry_run: "Dry-run exit logged", email_rejected: "Email not understood",
    paper_test: "Controlled paper-order test",
  };
  const timeline: TimelineEvent[] = t.reports
    .filter((r) => r.kind !== "snapshot" && !String(r.kind).startsWith("lock_") && r.kind !== "paper_test_state" && validTs(r.ts)) // lock and test state-machine rows are plumbing, not activity
    .map((r) => ({ ts: r.ts, kind: r.kind, level: r.level || "info", text: `${label[r.kind] ?? r.kind}${r.message ? `: ${r.message}` : ""}` }))
    .reverse()
    .slice(0, 30);
  const tokensIn = t.costs.reduce((s, c) => s + num(c.tokens_in), 0);
  const tokensOut = t.costs.reduce((s, c) => s + num(c.tokens_out), 0);
  const totalCost = t.costs.reduce((s, c) => s + num(c.cost_usd), 0);

  return {
    ...base, today, state, dryRun, lastRun, lastSnap, series, settings, settingsChanged, trust, positionViews: views, decisions, rejections,
    entriesToday, entryLimit, largest, errors24, timeline, tokensIn, tokensOut, totalCost,
    callsToday: t.costs.filter((c) => c.date_et === today).length,
  };
}

export type Insights = ReturnType<typeof analyze> & { demo?: boolean };
export type { Row };
