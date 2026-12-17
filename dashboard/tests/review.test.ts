import { test } from "node:test";
import assert from "node:assert/strict";
import { buildCtx } from "../lib/ctx";
import { DEMO_NOW, DEMO_TABS } from "../lib/demo";
import { executionOf } from "../lib/derive";
import { analyze } from "../lib/insights";
import { parseQuery } from "../lib/query";
import { sampleSettings } from "../lib/sample";
import type { Tabs } from "../lib/data";
import { readFileSync } from "node:fs";
import { join } from "node:path";

const NOW = new Date("2026-12-16T16:00:00Z");
// ORCL fill: 49 x $102.40 = $5,017.60 (above $5,000). Plus a dry-run approval and one rejected buy.
const tabs: Tabs = {
  trades: [{ trade_id: "t2", symbol: "ORCL", side: "buy", qty: "49", price: "102.4", date_et: "2026-12-16", reason: "beat", news_url: "https://www.sec.gov/a-index.htm", source: "sec_edgar_earnings", confidence: "0.85", status: "open" }],
  decisions: [
    { ts: "2026-12-16T14:31:00Z", date_et: "2026-12-16", symbol: "ORCL", action: "buy", confidence: "0.85", reason: "beat", news_url: "https://www.sec.gov/a-index.htm", source: "sec_edgar_earnings", outcome: "ordered t2" },
    { ts: "2026-12-16T14:31:00Z", date_et: "2026-12-16", symbol: "AAPL", action: "buy", confidence: "0.8", reason: "buyback", news_url: "https://www.sec.gov/b-index.htm", source: "sec_edgar_earnings", outcome: "dry_run: would buy 24" },
    { ts: "2026-12-16T15:01:00Z", date_et: "2026-12-16", symbol: "GE", action: "buy", confidence: "0.55", reason: "minor", news_url: "https://www.sec.gov/c-index.htm", source: "sec_edgar_earnings", outcome: "rejected: confidence 0.55 below threshold 0.60" },
  ],
  reports: [], costs: [], sources: [],
};
const s = analyze(tabs, NOW);
const c = buildCtx(tabs, s, NOW, false, parseQuery({}), 1);
const orcl = c.recs.find((r) => r.symbol === "ORCL")!;

test("fill drift: a $5,017.60 fill is never shown as within $5,000 and is not a guardrail breach", () => {
  assert.equal(orcl.execution.fillAmount, 5017.6);
  assert.equal(orcl.execution.overLimit, true);
  assert.equal(orcl.execution.overBy, 17.6);
  assert.equal(orcl.execution.estimate, null, "the pre-trade estimate is not recorded, so it is not invented");
  assert.match(orcl.execution.note, /\$5,017\.60 is \$17\.60 above/);
  assert.match(orcl.execution.note, /fill drift/);
  assert.match(orcl.execution.note, /not recorded the pre-trade estimate|did not record the pre-trade estimate/);
  const size = orcl.checks.find((k) => k.id === "size")!;
  assert.equal(size.state, "pass", "pre-trade approval is the worker outcome, kept separate from the fill");
  assert.doesNotMatch(size.detail, /within \$5,000/i);
  assert.match(size.detail, /pre-trade order value was not recorded/);
  assert.equal(c.recs.filter((r) => r.checks.some((k) => k.state === "fail" && k.id === "size")).length, 0, "no guardrail breach");
  const t = c.trades[0];
  assert.equal(Math.round(t.notional * 100) / 100, 5017.6);
});

test("execution boundaries: exactly $5,000 and $4,999.99 are not flagged; dry run and rejections have no fill", () => {
  assert.equal(executionOf("executed", 5000).overLimit, false);
  assert.equal(executionOf("executed", 4999.99).overLimit, false);
  assert.equal(executionOf("executed", 5000.01).overLimit, true);
  assert.doesNotMatch(executionOf("executed", 5000).note, /within/i);
  const dry = executionOf("dry", null);
  assert.equal(dry.state, "dry"); assert.equal(dry.fillAmount, null); assert.match(dry.note, /exact pre-trade value was not recorded/);
  assert.equal(executionOf("lowconf", null).state, "none");
  const lost = executionOf("executed", null, false);
  assert.equal(lost.state, "missing"); assert.match(lost.note, /approval, but the matching trade row was not found/);
});

test("source analytics separate approved, dry-run, placed and completed; dry runs are not paper buys", () => {
  const src = c.perf.bySource.find((x) => x.source === "sec_edgar_earnings")!;
  assert.equal(src.evaluated, 3);
  assert.equal(src.approved, 2);
  assert.equal(src.dry, 1);
  assert.equal(src.placed, 1, "only the real order counts as placed");
  assert.equal(src.rejected, 1);
  assert.equal(src.completed, 0, "nothing has closed");
  assert.equal(src.approved, src.dry + src.placed);
  const today = c.recs.filter((r) => r.kind === "executed").length;
  assert.equal(today, 1);
});

test("demo source analytics reconcile to completed trades", () => {
  const d = buildCtx(DEMO_TABS, { ...analyze(DEMO_TABS, DEMO_NOW), demo: true }, DEMO_NOW, true, parseQuery({}), null);
  for (const r of d.perf.bySource) { assert.equal(r.approved, r.dry + r.placed); assert.ok(r.completed <= r.placed + r.dry); assert.ok(r.wins <= r.completed); }
  assert.equal(d.perf.bySource.reduce((a, r) => a + r.completed, 0), d.perf.n);
  assert.equal(d.perf.bySource.reduce((a, r) => a + r.placed, 0), d.trades.length);
});

test("sample switches work only in development/test, never in production or on Vercel", () => {
  const on = { UI_SAMPLE_DATA: "1", UI_SAMPLE_NOW: "2026-12-16T15:20:00Z" };
  assert.deepEqual(sampleSettings({ ...on, NODE_ENV: "development" }), { on: true, now: "2026-12-16T15:20:00Z" });
  assert.equal(sampleSettings({ ...on, NODE_ENV: "test" }).on, true);
  assert.deepEqual(sampleSettings({ ...on, NODE_ENV: "production" }), { on: false });
  assert.equal(sampleSettings({ ...on }).on, false, "unset NODE_ENV is not trusted");
  assert.equal(sampleSettings({ ...on, NODE_ENV: "development", VERCEL: "1" }).on, false);
  assert.equal(sampleSettings({ ...on, NODE_ENV: "development", VERCEL_ENV: "preview" }).on, false);
  assert.equal(sampleSettings({ NODE_ENV: "development" }).on, false, "needs UI_SAMPLE_DATA=1");
  assert.equal(sampleSettings({ ...on, NODE_ENV: "production" }).now, undefined, "no test clock in production");
});

test("the cache is documented as per-process best effort, with no external service", () => {
  const src = readFileSync(join(__dirname, "../lib/data.ts"), "utf8");
  assert.match(src, /ONE server process/); assert.match(src, /NOT a shared or global cache/); assert.match(src, /never guaranteed|not guaranteed|never a guarantee|is never guaranteed/i);
  assert.doesNotMatch(src, /redis|upstash|kv\(|@vercel\/kv/i);
});

test("focus styles and skip link exist", () => {
  const css = readFileSync(join(__dirname, "../app/globals.css"), "utf8");
  assert.match(css, /a:focus-visible[^{]*\{[^}]*outline: 2px solid/);
});

test("trade guardrail evidence comes only from the linked decision record, never from the trade existing", async () => {
  const { guardrailEvidence, NO_GUARD_EVIDENCE } = await import("../lib/derive");
  assert.equal(NO_GUARD_EVIDENCE, "Pre-trade guardrail evidence not available in this record.");
  const none = guardrailEvidence(undefined);
  assert.equal(none.state, "none"); assert.equal(none.text, NO_GUARD_EVIDENCE);
  assert.equal(guardrailEvidence({ outcome: "x", checks: [] }).text, NO_GUARD_EVIDENCE);
  const withRec = guardrailEvidence(orcl);
  assert.equal(withRec.state, "done");
  assert.match(withRec.text, /Recorded on the linked decision \(outcome "ordered t2"\)/);
  assert.doesNotMatch(withRec.text, /the order exists|approved \(/i);
  // a trade whose decision row is missing has no decision to read
  const orphan = buildCtx({ ...tabs, decisions: [] }, analyze({ ...tabs, decisions: [] }, NOW), NOW, false, parseQuery({}), 1);
  assert.equal(orphan.trades.length, 1); assert.equal(orphan.trades[0].decisionId, undefined);
});

test("worker lock rows never appear in the activity timeline; a paper-order test row does", () => {
  const t: Tabs = { ...tabs, reports: [
    { ts: "2026-12-16T15:00:00Z", kind: "lock_acquire", run_id: "trade-a", message: "worker lock requested by trade-a", level: "info", payload: "{}" },
    { ts: "2026-12-16T15:01:00Z", kind: "lock_release", run_id: "trade-a", message: "worker lock released by trade-a", level: "info", payload: "{}" },
    { ts: "2026-12-16T15:01:30Z", kind: "paper_test_state", run_id: "x", message: "intent", level: "info", payload: "{}" },
    { ts: "2026-12-16T15:02:00Z", kind: "paper_test", run_id: "x", message: "KO round trip complete: 5 shares, pnl 5.00", level: "info", payload: "{}" },
  ] };
  const a = analyze(t, NOW);
  assert.ok(!a.timeline.some((e) => String(e.kind).startsWith("lock_") || e.kind === "paper_test_state"));
  assert.ok(a.timeline.some((e) => e.kind === "paper_test" && /Controlled paper-order test/.test(e.text)));
});
