// Derived, read-only views for the experience redesign. Pure functions over the same sheet rows (or the demo dataset).
// Nothing here is estimated: where the sheet does not record something it is reported as "not recorded".
import type { Row, Tabs } from "./data";
import { num, START_VALUE, TARGET_TRADES, type TradeGroup } from "./compute";
import { hostOf, sessionsSince, validTs } from "./format";
import type { DecisionView, Insights } from "./insights";
import type { Query } from "./query";

export const MIN_RATIO_TRADES = 10; // win rate and averages are only shown as ratios from this many closed trades
export const NOT_RECORDED = "Not recorded";

const parse = (p?: string): Record<string, unknown> => { try { return JSON.parse(p || "{}"); } catch { return {}; } };
function hash(s: string): string {
  let h = 5381;
  for (let i = 0; i < s.length; i++) h = ((h << 5) + h + s.charCodeAt(i)) >>> 0;
  return h.toString(36);
}

/* --------------------------------------------------------------- guardrails */

export type CheckState = "pass" | "fail" | "unknown" | "na";
export type GuardCheck = { id: string; label: string; state: CheckState; detail: string };

const RULES: { id: string; label: string; match?: RegExp }[] = [
  { id: "conf", label: "Confidence at or above the threshold (hard floor 0.60)", match: /confidence/i },
  { id: "watch", label: "Symbol is on the watchlist", match: /watchlist/i },
  { id: "news", label: "News link present and among the fetched items", match: /news link/i },
  { id: "pause", label: "New entries are not paused", match: /paused/i },
  { id: "price", label: "A valid price is available", match: /no valid price/i },
  { id: "entries", label: "Within the daily entry limit (hard max 4)", match: /daily entry limit/i },
  { id: "dup", label: "No open position in this symbol", match: /already open/i },
  { id: "size", label: "Pre-trade: order estimate fits the $5,000 maximum buy", match: /\$5,000 order/i },
  { id: "cash", label: "Cash stays at or above the $20,000 reserve", match: /below \$20,000/i },
  { id: "exposure", label: "Single stock stays within 10% of the portfolio", match: /10% of portfolio/i },
  { id: "long", label: "Long only (buy side)" },
];

export function guardChecks(kind: DecisionView["kind"], action: string, outcome: string, confidence: number | null, threshold: number, _trade?: TradeGroup): GuardCheck[] {
  const o = outcome.replace(/^rejected: /, "").replace(/^order_failed: ?/, "");
  const allPass = kind === "executed" || kind === "dry";
  const failing = allPass || kind === "notbuy" ? null : RULES.find((r) => r.match?.test(o))?.id ?? "other";
  return RULES.map((r) => {
    if (kind === "notbuy") return { id: r.id, label: r.label, state: "na", detail: "No buy was proposed, so no guardrail was needed." };
    if (r.id === "long") return { id: r.id, label: r.label, state: action === "buy" ? "pass" : "na", detail: action === "buy" ? "Only buys are opened; the system never shorts." : "Not a buy." };
    if (allPass) {
      const detail = r.id === "conf" && confidence !== null ? `Confidence ${confidence.toFixed(2)} is at or above ${threshold.toFixed(2)}.`
        : r.id === "size" ? "The worker outcome indicates this pre-trade check passed; the exact pre-trade order value was not recorded. The actual fill is shown separately under Execution."
        : "The recorded outcome shows every guardrail passed.";
      return { id: r.id, label: r.label, state: "pass", detail };
    }
    if (r.id === failing) return { id: r.id, label: r.label, state: "fail", detail: o };
    return { id: r.id, label: r.label, state: "unknown", detail: "Not individually recorded: the worker stores only the first failing rule." };
  });
}

/* ---------------------------------------------------------------- execution */

export const MAX_BUY = 5000;
const usd = (n: number) => n.toLocaleString("en-US", { style: "currency", currency: "USD" });

/**
 * Pre-trade guardrail approval and the actual post-fill amount are different facts. The worker sizes an order from a
 * price estimate and approves it; the broker fill can come in slightly higher. The sheet stores only the fill (qty x
 * price), never the estimate, so the estimate is reported as not recorded and a high fill is "fill drift", never a
 * guardrail breach and never "within the limit".
 */
export type Execution = {
  state: "filled" | "dry" | "none" | "missing";
  estimate: number | null; // pre-trade order amount: never recorded by the worker
  fillAmount: number | null;
  overLimit: boolean;
  overBy: number;
  note: string;
};

export function executionOf(kind: DecisionView["kind"], fillAmount: number | null, tradeFound = true): Execution {
  const cents = fillAmount === null ? null : Math.round(fillAmount * 100) / 100;
  if (kind === "dry") return { state: "dry", estimate: null, fillAmount: null, overLimit: false, overBy: 0, note: "Dry run: no order was sent and nothing was filled. The worker outcome indicates approval; the exact pre-trade value was not recorded." };
  if (kind !== "executed") return { state: "none", estimate: null, fillAmount: null, overLimit: false, overBy: 0, note: "No order was placed, so there is no fill." };
  if (cents === null || !tradeFound) return { state: "missing", estimate: null, fillAmount: null, overLimit: false, overBy: 0, note: "The worker outcome indicates approval, but the matching trade row was not found, so the actual fill is unknown." };
  const over = Math.round((cents - MAX_BUY) * 100) / 100;
  return {
    state: "filled", estimate: null, fillAmount: cents, overLimit: over > 0, overBy: Math.max(0, over),
    note: over > 0
      ? `Actual fill ${usd(cents)} is ${usd(over)} above the $5,000 maximum buy. This is fill drift after pre-trade approval, kept separate from a guardrail breach. The worker did not record the pre-trade estimate, so the approved amount cannot be shown.`
      : `Actual fill ${usd(cents)} is at or below $5,000. The worker outcome indicates pre-trade approval; the exact pre-trade value was not recorded.`,
  };
}

/**
 * Guardrail evidence for a trade comes only from its linked decision record. A trade existing is never taken as proof
 * that the pre-trade checks passed.
 */
export const NO_GUARD_EVIDENCE = "Pre-trade guardrail evidence not available in this record.";
export function guardrailEvidence(rec?: { outcome: string; checks: GuardCheck[] }): { state: "done" | "stop" | "none"; text: string } {
  if (!rec || !rec.checks.length) return { state: "none", text: NO_GUARD_EVIDENCE };
  const n = (s: CheckState) => rec.checks.filter((k) => k.state === s).length;
  const failed = n("fail");
  const text = `Recorded on the linked decision (outcome "${rec.outcome}"): ${n("pass")} check(s) passed, ${failed} failed, ${n("unknown")} not recorded.`;
  return { state: failed ? "stop" : "done", text };
}

/* ---------------------------------------------------------------- decisions */

export type Stage = { label: string; tone: "ok" | "info" | "bad" | "warn" | "idle" };
export type Rec = {
  id: string; ts: string; date: string; symbol: string; action: string; confidence: number | null; reason: string;
  url: string; host: string; source: string; trust: number | null; outcome: string; kind: DecisionView["kind"]; verdict: string;
  tradeId?: string; threshold: number; checks: GuardCheck[]; stage: Stage; execution: Execution;
};

export function thresholdAt(t: Tabs, ts: string): number {
  let th = 0.6;
  for (const r of t.reports.filter((x) => x.kind === "setting" && validTs(x.ts)).sort((a, b) => Date.parse(a.ts) - Date.parse(b.ts))) {
    if (Date.parse(r.ts) <= Date.parse(ts)) { const v = Number(parse(r.payload).confidence_threshold); if (Number.isFinite(v)) th = v; }
  }
  return th;
}

export function buildRecs(t: Tabs, s: Insights): Rec[] {
  const trades = new Map(s.all.map((g) => [g.id, g]));
  const seen = new Map<string, number>();
  return s.decisions.map((d) => {
    const base = `${d.ts}|${d.symbol}|${d.action}|${d.url}|${d.outcome}`;
    const n = (seen.get(base) ?? 0) + 1; seen.set(base, n);
    const tradeId = /^ordered (\S+)/.exec(d.outcome)?.[1];
    const th = thresholdAt(t, d.ts);
    const stage: Stage = d.kind === "executed" ? { label: s.demo ? "Simulated order" : "Paper order placed", tone: "ok" }
      : d.kind === "dry" ? { label: "Dry run, no order", tone: "info" }
      : d.kind === "blocked" ? { label: "Rejected by guardrail", tone: "bad" }
      : d.kind === "lowconf" ? { label: "Rejected: low confidence", tone: "warn" } : { label: "No action", tone: "idle" };
    return {
      id: hash(base) + (n > 1 ? `x${n}` : ""), ts: d.ts, date: d.date, symbol: d.symbol, action: d.action, confidence: d.confidence, reason: d.reason,
      url: d.url, host: d.host, source: d.source, trust: d.trust, outcome: d.outcome, kind: d.kind, verdict: d.verdict, tradeId, threshold: th,
      checks: guardChecks(d.kind, d.action, d.outcome, d.confidence, th), stage,
      execution: (() => { const b = tradeId ? trades.get(tradeId)?.buy : undefined; return executionOf(d.kind, b ? num(b.qty) * num(b.price) : null, !!b); })(),
    };
  });
}

/* --------------------------------------------------------------------- news */

export type NewsItem = {
  id: string; symbol: string; url: string; host: string; source: string; trust: number | null;
  firstSeen: string; lastSeen: string; times: number; latest: Rec; recs: Rec[];
};

export function buildNews(recs: Rec[]): NewsItem[] {
  const m = new Map<string, Rec[]>();
  for (const r of recs) m.set(`${r.url || r.id}|${r.symbol}`, [...(m.get(`${r.url || r.id}|${r.symbol}`) ?? []), r]);
  return [...m.entries()].map(([k, list]) => {
    const asc = [...list].sort((a, b) => Date.parse(a.ts) - Date.parse(b.ts));
    const latest = asc[asc.length - 1];
    return { id: hash(k), symbol: latest.symbol, url: latest.url, host: latest.host, source: latest.source, trust: latest.trust, firstSeen: asc[0].ts, lastSeen: latest.ts, times: list.length, latest, recs: list };
  }).sort((a, b) => Date.parse(b.lastSeen) - Date.parse(a.lastSeen));
}

/* ------------------------------------------------------------------- trades */

export type TradeRec = {
  id: string; symbol: string; status: "open" | "closed"; entryDate: string; entryPrice: number; qty: number; notional: number;
  exitDate?: string; exitPrice?: number; exitReason?: string; noPnl: boolean; pnl?: number; pnlPct?: number; holdDays: number;
  marketValue?: number; unrealised?: number; unrealisedPct?: number; confidence: number | null; source: string; trust: number | null;
  url: string; host: string; reason: string; decisionId?: string;
};

export function buildTrades(s: Insights, recs: Rec[]): TradeRec[] {
  const pos = new Map(s.positionViews.map((p) => [p.symbol, p]));
  return s.all.filter((g) => g.buy).map((g) => {
    const b = g.buy!;
    const sold = g.sell;
    const noPnl = !!sold && sold.exit_reason === "missing_at_broker";
    const p = !sold ? pos.get(g.symbol) : undefined;
    const rec = recs.find((r) => r.tradeId === g.id);
    const entry = num(b.price), qty = num(b.qty);
    const end = sold ? sold.date_et : s.today;
    return {
      id: g.id, symbol: g.symbol, status: sold ? "closed" : "open", entryDate: b.date_et, entryPrice: entry, qty, notional: entry * qty,
      exitDate: sold?.date_et, exitPrice: sold && !noPnl ? num(sold.price) : undefined, exitReason: sold?.exit_reason, noPnl,
      pnl: sold && !noPnl ? num(sold.pnl) : undefined, pnlPct: sold && !noPnl ? num(sold.pnl_pct) : undefined,
      holdDays: sessionsSince(b.date_et, end),
      marketValue: p?.marketValue || undefined, unrealised: p?.marketValue ? p.unrealisedPl : undefined, unrealisedPct: p?.unrealisedPct,
      confidence: b.confidence ? num(b.confidence) : null, source: b.source, trust: s.trust.get(b.source)?.trust ?? null,
      url: b.news_url, host: hostOf(b.news_url), reason: b.reason, decisionId: rec?.id,
    };
  });
}

/* -------------------------------------------------------------- performance */

export type Perf = {
  n: number; wins: number; losses: number; flat: number; winRate: number | null; avgWin: number | null; avgLoss: number | null;
  avgHold: number | null; best?: TradeRec; worst?: TradeRec; realised: number; unrealised: number;
  series: { label: string; value: number; tip: string; group: string }[];
  bySymbol: { symbol: string; closed: number; wins: number; realised: number; openUnrealised: number }[];
  /** approved = buy decisions that passed every guardrail; dry + placed split what happened to them; completed = closed trades. */
  bySource: { source: string; trust: number | null; evaluated: number; approved: number; dry: number; placed: number; rejected: number; completed: number; wins: number }[];
  target: number; progress: number;
};

export function buildPerf(s: Insights, trades: TradeRec[], recs: Rec[]): Perf {
  const closed = trades.filter((t) => t.status === "closed" && !t.noPnl && t.pnl !== undefined);
  const wins = closed.filter((t) => t.pnl! > 0), losses = closed.filter((t) => t.pnl! < 0);
  const ratio = closed.length >= MIN_RATIO_TRADES;
  const asc = [...closed].sort((a, b) => (a.exitDate! < b.exitDate! ? -1 : a.exitDate! > b.exitDate! ? 1 : 0));
  let cum = 0;
  const series = asc.map((t) => { cum += t.pnl!; return { label: t.exitDate!, value: Math.round(cum * 100) / 100, group: t.exitDate!, tip: `${t.exitDate} ${t.symbol} ${t.pnl! >= 0 ? "+" : ""}${t.pnl!.toFixed(2)}; cumulative ${cum >= 0 ? "+" : ""}${cum.toFixed(2)}` }; });
  const syms = new Set(trades.map((t) => t.symbol));
  const bySymbol = [...syms].map((symbol) => {
    const c = closed.filter((t) => t.symbol === symbol);
    return { symbol, closed: c.length, wins: c.filter((t) => t.pnl! > 0).length, realised: c.reduce((a, t) => a + t.pnl!, 0), openUnrealised: trades.filter((t) => t.symbol === symbol && t.status === "open").reduce((a, t) => a + (t.unrealised ?? 0), 0) };
  }).sort((a, b) => b.realised + b.openUnrealised - (a.realised + a.openUnrealised));
  const sources = new Set([...recs.map((r) => r.source).filter(Boolean), ...s.trust.keys()]);
  const bySource = [...sources].map((source) => {
    const v = s.trust.get(source);
    const rs = recs.filter((r) => r.source === source);
    const dry = rs.filter((r) => r.kind === "dry").length, placed = rs.filter((r) => r.kind === "executed").length;
    return { source, trust: v?.trust ?? null, evaluated: rs.length, approved: dry + placed, dry, placed, rejected: rs.filter((r) => r.kind === "blocked" || r.kind === "lowconf").length, completed: v?.closed ?? 0, wins: v?.wins ?? 0 };
  });
  const unrealised = s.positionViews.reduce((a, p) => a + p.unrealisedPl, 0);
  return {
    n: closed.length, wins: wins.length, losses: losses.length, flat: closed.length - wins.length - losses.length,
    winRate: ratio ? wins.length / closed.length : null,
    avgWin: ratio && wins.length ? wins.reduce((a, t) => a + t.pnl!, 0) / wins.length : null,
    avgLoss: ratio && losses.length ? losses.reduce((a, t) => a + t.pnl!, 0) / losses.length : null,
    avgHold: closed.length ? closed.reduce((a, t) => a + t.holdDays, 0) / closed.length : null,
    best: closed.length ? [...closed].sort((a, b) => b.pnl! - a.pnl!)[0] : undefined,
    worst: closed.length ? [...closed].sort((a, b) => a.pnl! - b.pnl!)[0] : undefined,
    realised: s.realised, unrealised, series, bySymbol, bySource, target: TARGET_TRADES, progress: s.completed.length,
  };
}

/* --------------------------------------------------------------- operations */

export type OpsState = "evidence" | "nofail" | "failed" | "unknown";
export type OpsItem = { key: string; label: string; state: OpsState; summary: string; detail: string };

const STATE_TEXT: Record<OpsState, string> = { evidence: "Evidence recorded", nofail: "No failure logged", failed: "Failure logged", unknown: "Unknown / not recorded" };
export const opsStateText = (s: OpsState) => STATE_TEXT[s];

export function buildOps(t: Tabs, s: Insights, now: Date, liveSheetRead: boolean): OpsItem[] {
  const day = now.getTime() - 86400000;
  const recent = (pred: (r: Row) => boolean) => t.reports.filter((r) => (r.level === "error" || r.level === "warn" || r.kind === "error" || r.kind === "warn") && validTs(r.ts) && Date.parse(r.ts) > day && pred(r));
  const step = (r: Row) => String(parse(r.payload).step ?? "");
  const msg = (r: Row) => (r.message ?? "").toLowerCase();
  const newsF = recent((r) => step(r) === "news" || msg(r).includes("news source"));
  const gemF = recent((r) => step(r).startsWith("gemini") || msg(r).includes("gemini"));
  const alpF = recent((r) => step(r).startsWith("alpaca"));
  const mailF = recent((r) => step(r).startsWith("smtp") || step(r).startsWith("imap"));
  const sheetF = recent((r) => step(r) === "read_sheets");
  const kinds = (k: string) => t.reports.filter((r) => r.kind === k);
  const last = (rows: Row[]) => rows.length ? rows[rows.length - 1].ts : undefined;
  const hasRun = !!s.lastRun;
  const todayRecs = s.decisions.filter((d) => d.date === s.today).length;
  const callsToday = s.callsToday;
  const fail = (rows: Row[], what: string): [OpsState, string] | null => rows.length ? ["failed", `${rows.length} ${what} failure(s) in the last 24 h; the latest is on the timeline.`] : null;
  const item = (key: string, label: string, evidence: boolean, evidenceText: string, fails: [OpsState, string] | null, quietText: string, detail: string): OpsItem => {
    if (fails) return { key, label, state: fails[0], summary: fails[1], detail };
    if (evidence) return { key, label, state: "evidence", summary: evidenceText, detail };
    return { key, label, state: hasRun ? "nofail" : "unknown", summary: hasRun ? quietText : "No worker run is recorded yet, so nothing can be said.", detail };
  };
  return [
    { key: "sheets", label: "Google Sheets connection", state: liveSheetRead ? "evidence" : "unknown",
      summary: liveSheetRead ? "The dashboard read all five tabs when this page loaded." : "Not applicable: this page uses the static demo dataset.",
      detail: sheetF.length ? `The worker logged ${sheetF.length} sheet-read failure(s) in the last 24 h.` : "Worker-side sheet failures: none logged in the last 24 h." },
    { key: "worker", label: "Last worker run", state: hasRun ? "evidence" : "unknown",
      summary: hasRun ? `A run completed and was logged at ${s.lastRun!.ts}.` : "No run has been logged yet.",
      detail: "A run row is written when a market-hours run reaches its end. Runs that exit early are not logged here." },
    { key: "schedule", label: "Scheduled (cron) status", state: "unknown", summary: "Whether a run was scheduled or manual is not recorded in the sheet.",
      detail: "Confirm in GitHub Actions: the trade workflow, trigger type “schedule”. The dashboard cannot verify the cron." },
    item("news", "News ingestion", todayRecs > 0, `${todayRecs} item(s) evaluated today (ET).`, fail(newsF, "news-source"), "No news-source failure logged in the last 24 h.", "Per-run success is not recorded; only failures are."),
    item("gemini", "Gemini decisions", callsToday > 0, `${callsToday} model call(s) with token costs recorded today (ET).`, fail(gemF, "Gemini"), "No Gemini failure logged in the last 24 h.", "Every successful call writes a Costs row; failures are logged as errors."),
    item("alpaca", "Alpaca paper account", !!s.lastSnap, s.lastSnap ? `Account snapshot recorded at ${s.lastSnap.ts}.` : "", fail(alpF, "Alpaca"), "No Alpaca failure logged in the last 24 h.", "The snapshot is the worker’s read of the paper account at that time; the dashboard does not call Alpaca."),
    item("email", "Email processing", kinds("email_seen").length + kinds("email_ignored").length + kinds("daily").length > 0,
      `${kinds("email_seen").length} command mail(s) handled, ${kinds("email_ignored").length} ignore event(s), ${kinds("daily").length} daily report(s) logged.`, fail(mailF, "email"), "No email failure logged in the last 24 h.",
      `Last command handled: ${last(kinds("email_seen")) ?? "none"}. Last daily report: ${last(kinds("daily")) ?? "none"}.`),
  ];
}

/* ------------------------------------------------------------------- alerts */

export type Alert = { tone: "bad" | "warn" | "info"; text: string; page: string; params?: Record<string, string> };

export function buildAlerts(s: Insights, recs: Rec[], trades: TradeRec[]): Alert[] {
  const out: Alert[] = [];
  if (s.state === "no_run") out.push({ tone: "info", text: "No worker run is recorded yet. Every figure is the $100,000 starting balance.", page: "operations" });
  if (s.state === "stale") out.push({ tone: "bad", text: "Data may be stale: no snapshot for over 75 minutes during US market hours.", page: "operations" });
  if (s.errors24.length) out.push({ tone: "warn", text: `${s.errors24.length} worker error(s) logged in the last 24 hours.`, page: "operations" });
  if (s.settings.paused) out.push({ tone: "warn", text: "New entries are paused by email command. Exits still run.", page: "risk" });
  if (s.cash < 20000) out.push({ tone: "bad", text: "Cash is below the $20,000 reserve.", page: "risk" });
  else if (s.cash < 25000) out.push({ tone: "warn", text: "Cash is within $5,000 of the $20,000 reserve.", page: "risk" });
  if (s.largest > 0.1) out.push({ tone: "bad", text: "A position is above the 10% single-stock limit.", page: "risk" });
  else if (s.largest >= 0.08) out.push({ tone: "warn", text: "A position is near the 10% single-stock limit.", page: "risk" });
  const near = s.positionViews.filter((p) => p.stopGapPp !== undefined && p.stopGapPp < 3);
  if (near.length) out.push({ tone: "warn", text: `${near.map((p) => p.symbol).join(", ")} within 3 points of the −8% stop.`, page: "trades", params: { tab: "open" } });
  const due = trades.filter((t) => t.status === "open" && t.holdDays >= 3);
  if (due.length) out.push({ tone: "info", text: `${due.map((t) => t.symbol).join(", ")} reached the 3rd trading day and exit at the next run.`, page: "trades", params: { tab: "open" } });
  const rej = recs.filter((r) => r.date === s.today && (r.kind === "blocked" || r.kind === "lowconf"));
  if (rej.length) out.push({ tone: "info", text: `${rej.length} proposed buy(s) rejected today by guardrails.`, page: "decisions", params: { outcome: "rejected", from: s.today, to: s.today } });
  if (s.entriesToday >= s.entryLimit && s.entryLimit > 0) out.push({ tone: "info", text: `Daily entry limit reached (${s.entriesToday}/${s.entryLimit}).`, page: "risk" });
  const rank = { bad: 0, warn: 1, info: 2 } as const;
  return out.sort((a, b) => rank[a.tone] - rank[b.tone]);
}

export function todayActivity(s: Insights, recs: Rec[]) {
  const today = recs.filter((r) => r.date === s.today);
  return {
    evaluated: today.length,
    approved: today.filter((r) => r.kind === "executed" || r.kind === "dry").length,
    dry: today.filter((r) => r.kind === "dry").length,
    orders: today.filter((r) => r.kind === "executed").length,
    rejected: today.filter((r) => r.kind === "blocked" || r.kind === "lowconf").length,
    noAction: today.filter((r) => r.kind === "notbuy").length,
    exits: s.completed.filter((g) => g.sell?.date_et === s.today).length,
    errors: s.errors24.length,
  };
}

/* ------------------------------------------------------- filter and sorting */

const inRange = (date: string, q: Query) => (!q.from || date >= q.from) && (!q.to || date <= q.to);
const has = (hay: string[], needle: string) => hay.some((h) => h.toLowerCase().includes(needle.toLowerCase()));

export function filterRecs(recs: Rec[], q: Query): Rec[] {
  return recs.filter((r) =>
    (!q.symbol || r.symbol === q.symbol) && (!q.source || r.source === q.source) && inRange(r.date, q)
    && (q.outcome === "all" || (q.outcome === "executed" && r.kind === "executed") || (q.outcome === "dry" && r.kind === "dry")
      || (q.outcome === "rejected" && (r.kind === "blocked" || r.kind === "lowconf")) || (q.outcome === "notbuy" && r.kind === "notbuy"))
    && (!q.q || has([r.symbol, r.reason, r.source, r.outcome, r.host, r.action], q.q)));
}
export function filterNews(items: NewsItem[], q: Query): NewsItem[] {
  return items.filter((n) => (!q.symbol || n.symbol === q.symbol) && (!q.source || n.source === q.source)
    && n.recs.some((r) => inRange(r.date, q)) && (!q.q || has([n.symbol, n.source, n.host, n.url, n.latest.outcome], q.q)));
}
export function filterTrades(trades: TradeRec[], q: Query): TradeRec[] {
  return trades.filter((t) => (q.tab === "all" || t.status === q.tab) && (!q.symbol || t.symbol === q.symbol) && (!q.source || t.source === q.source)
    && inRange(t.entryDate, q) && (!q.q || has([t.symbol, t.reason, t.source, t.exitReason ?? "", t.host], q.q)));
}

export function sortRows<T>(rows: T[], q: Query, keys: Record<string, (r: T) => number | string>, fallback: string): T[] {
  const key = keys[q.sort] ? q.sort : fallback;
  const f = keys[key];
  const sign = (q.sort ? q.dir : "desc") === "asc" ? 1 : -1;
  return [...rows].sort((a, b) => { const x = f(a), y = f(b); return (x < y ? -1 : x > y ? 1 : 0) * sign; });
}

export { START_VALUE };
