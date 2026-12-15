import { test } from "node:test";
import assert from "node:assert/strict";
import { buildCtx } from "../lib/ctx";
import { DEMO_NOW, DEMO_TABS } from "../lib/demo";
import { MIN_RATIO_TRADES, filterRecs, filterTrades, sortRows } from "../lib/derive";
import { analyze } from "../lib/insights";
import { makeHref, parseQuery, resolveView } from "../lib/query";
import { FAMILIES, START_VALUE } from "../lib/compute";
import type { Tabs } from "../lib/data";

const q0 = parseQuery({});
const s = { ...analyze(DEMO_TABS, DEMO_NOW), demo: true };
const c = buildCtx(DEMO_TABS, s, DEMO_NOW, true, q0, null);
const empty: Tabs = { trades: [], decisions: [], reports: [], costs: [], sources: [] };
const now = new Date("2026-12-15T15:00:00Z");
const se = analyze(empty, now);
const ce = buildCtx(empty, se, now, false, q0, 1);

test("traceability: every placed order links to its trade, and every trade links back to its decision", () => {
  const placed = c.recs.filter((r) => r.kind === "executed");
  assert.equal(placed.length, 5);
  for (const r of placed) {
    assert.ok(r.tradeId, r.symbol);
    const t = c.trades.find((x) => x.id === r.tradeId);
    assert.ok(t, `trade ${r.tradeId}`);
    assert.equal(t!.decisionId, r.id);
    assert.equal(t!.symbol, r.symbol);
    assert.equal(t!.url, r.url);
  }
  assert.equal(c.trades.length, 5);
  assert.ok(c.trades.every((t) => t.decisionId), "no orphan trade");
  assert.equal(new Set(c.recs.map((r) => r.id)).size, c.recs.length, "decision ids are unique");
});

test("guardrail checklist: rejections name the failing rule, never invent the others", () => {
  const byOutcome = (frag: string) => c.recs.find((r) => r.outcome.includes(frag))!;
  const lowconf = byOutcome("confidence 0.55");
  assert.equal(lowconf.checks.find((k) => k.state === "fail")!.id, "conf");
  assert.equal(byOutcome("daily entry limit").checks.find((k) => k.state === "fail")!.id, "entries");
  assert.equal(byOutcome("already open").checks.find((k) => k.state === "fail")!.id, "dup");
  for (const r of c.recs.filter((x) => x.kind === "blocked" || x.kind === "lowconf")) {
    assert.equal(r.checks.filter((k) => k.state === "fail").length, 1);
    assert.equal(r.checks.filter((k) => k.state === "pass").length, 1, "only the long-only rule is knowable"); // buy side
    assert.ok(r.checks.filter((k) => k.state === "unknown").length >= 8);
  }
  for (const r of c.recs.filter((x) => x.kind === "executed")) assert.ok(r.checks.every((k) => k.state === "pass"));
  for (const r of c.recs.filter((x) => x.kind === "notbuy")) assert.ok(r.checks.every((k) => k.state === "na"));
});

test("the confidence threshold shown is the one in force at decision time", () => {
  assert.equal(c.recs.find((r) => r.symbol === "GE")!.threshold, 0.6);
  assert.equal(c.recs.find((r) => r.symbol === "ORCL")!.threshold, 0.65);
});

test("performance: small samples show raw counts and never ratios", () => {
  assert.equal(c.perf.n, 2);
  assert.ok(c.perf.n < MIN_RATIO_TRADES);
  assert.equal(c.perf.winRate, null);
  assert.equal(c.perf.avgWin, null);
  assert.equal(c.perf.avgLoss, null);
  assert.equal(c.perf.wins, 1);
  assert.equal(c.perf.losses, 1);
  assert.equal(c.perf.series.length, 2);
  assert.equal(c.perf.series[1].value, Math.round(s.realised * 100) / 100);
  assert.ok(c.perf.avgHold !== null && c.perf.avgHold > 0);
  assert.equal(c.perf.realised, s.realised);
});

test("operations: never claims a verified scheduled run or generic OK", () => {
  const sched = c.ops.find((o) => o.key === "schedule")!;
  assert.equal(sched.state, "unknown");
  const live = ce.ops.find((o) => o.key === "sheets")!;
  assert.equal(live.state, "evidence");
  for (const o of ce.ops.filter((x) => x.key !== "sheets" && x.key !== "schedule")) assert.equal(o.state, "unknown", `${o.key}: nothing recorded, so unknown`);
  assert.equal(c.ops.find((o) => o.key === "sheets")!.state, "unknown", "demo does not claim a sheet read");
  assert.ok(c.ops.every((o) => !/\bOK\b/.test(o.summary)));
});

test("empty live data stays honestly empty: no fabricated records, state no_run", () => {
  assert.equal(se.state, "no_run");
  assert.equal(ce.recs.length + ce.news.length + ce.trades.length, 0);
  assert.equal(ce.perf.n, 0);
  assert.equal(se.equity, START_VALUE);
  assert.ok(ce.alerts.some((a) => /No worker run is recorded/.test(a.text)));
});

test("derived headline numbers equal analyze(): the redesign adds no new portfolio maths", () => {
  assert.equal(c.s.equity, s.equity);
  assert.equal(c.perf.realised, s.realised);
  assert.equal(c.perf.unrealised, s.positionViews.reduce((a, p) => a + p.unrealisedPl, 0));
  assert.equal(s.equity / FAMILIES * FAMILIES, s.equity);
});

test("filters and sorting", () => {
  assert.deepEqual(filterRecs(c.recs, parseQuery({ symbol: "ORCL" })).map((r) => r.symbol), ["ORCL"]);
  assert.equal(filterRecs(c.recs, parseQuery({ outcome: "rejected" })).length, 3);
  assert.equal(filterRecs(c.recs, parseQuery({ outcome: "executed" })).length, 5);
  assert.equal(filterRecs(c.recs, parseQuery({ outcome: "notbuy" })).length, 2);
  assert.ok(filterRecs(c.recs, parseQuery({ q: "buyback" })).every((r) => /buyback/i.test(r.reason)));
  assert.equal(filterRecs(c.recs, parseQuery({ from: "2026-12-09", to: "2026-12-09" })).length, 4);
  assert.equal(filterRecs(c.recs, parseQuery({ symbol: "ZZZ" })).length, 0);
  assert.equal(filterTrades(c.trades, parseQuery({ tab: "open" })).length, 3);
  assert.equal(filterTrades(c.trades, parseQuery({ tab: "closed" })).length, 2);
  const asc = sortRows(c.recs, parseQuery({ sort: "symbol", dir: "asc" }), { symbol: (r) => r.symbol }, "symbol").map((r) => r.symbol);
  assert.deepEqual(asc, [...asc].sort());
  const desc = sortRows(c.recs, parseQuery({ sort: "symbol", dir: "desc" }), { symbol: (r) => r.symbol }, "symbol").map((r) => r.symbol);
  assert.deepEqual(desc, [...asc].reverse());
});

test("query parsing is strict and links keep demo mode", () => {
  const q = parseQuery({ symbol: "aapl<script>", source: "../x", outcome: "evil", from: "12/1/2026", sort: "a b", dir: "sideways", tab: "zzz", d: "../../x", q: "  hi\u0000there  " });
  assert.equal(q.symbol, ""); assert.equal(q.source, ""); assert.equal(q.outcome, "all"); assert.equal(q.from, ""); assert.equal(q.sort, "");
  assert.equal(q.dir, "desc"); assert.equal(q.tab, "all"); assert.equal(q.d, ""); assert.equal(q.q, "hithere");
  assert.equal(resolveView("summary"), "overview"); assert.equal(resolveView("full"), "full"); assert.equal(resolveView("bogus"), "overview"); assert.equal(resolveView("family"), "family");
  assert.equal(resolveView("trade-book"), "trades"); assert.equal(resolveView("trades"), "trades");
  assert.match(makeHref("trades", true, { t: "d1" }), /mode=demo/);
  assert.doesNotMatch(makeHref("trades", false, { t: "d1" }), /mode/);
  assert.equal(makeHref("overview", false, { q: "" }), "?view=overview");
});
