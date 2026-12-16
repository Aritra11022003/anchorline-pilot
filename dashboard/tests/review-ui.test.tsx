import { test } from "node:test";
import assert from "node:assert/strict";
import { renderToStaticMarkup } from "react-dom/server";
import React, { createElement } from "react";
// tsx compiles TSX with the classic transform here (tsconfig jsx is "preserve" for Next), so expose React for components.
(globalThis as unknown as { React: typeof React }).React = React;
import { buildCtx } from "../lib/ctx";
import { analyze } from "../lib/insights";
import { parseQuery } from "../lib/query";
import { ExecutionBlock } from "../components/sections/Decisions";
import { Risk } from "../components/sections/Risk";
import { Operations } from "../components/sections/Operations";
import type { Tabs } from "../lib/data";

const NOW = new Date("2026-12-16T16:00:00Z");
const row = (o: Record<string, string>) => o;
const tabs: Tabs = {
  trades: [row({ trade_id: "t2", symbol: "ORCL", side: "buy", qty: "49", price: "102.4", date_et: "2026-12-16", reason: "beat", news_url: "https://www.sec.gov/a-index.htm", source: "sec_edgar_earnings", confidence: "0.85", status: "open" })],
  decisions: [row({ ts: "2026-12-16T14:31:00Z", date_et: "2026-12-16", symbol: "ORCL", action: "buy", confidence: "0.85", reason: "beat", news_url: "https://www.sec.gov/a-index.htm", source: "sec_edgar_earnings", outcome: "ordered t2" })],
  reports: [], costs: [], sources: [],
};
const c = buildCtx(tabs, analyze(tabs, NOW), NOW, false, parseQuery({}), 1);
const flat = (n: unknown) => renderToStaticMarkup(n as never).replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

test("decision detail shows the $5,017.60 fill separately from the unrecorded estimate", () => {
  const t = flat(createElement(ExecutionBlock, { c, r: c.recs[0] }));
  assert.match(t, /Pre-trade approval Approved by the worker/);
  assert.match(t, /Estimated order amount Not recorded/);
  assert.match(t, /Actual fill amount \$5,017\.60/);
  assert.match(t, /Fill above \$5,000/);
  assert.match(t, /Above the limit by \$17\.60/);
  assert.match(t, /fill drift/);
  assert.doesNotMatch(t, /within \$5,000|Within limit/i);
});

test("Risk centre never reports a $5,017.60 fill as within the limit", () => {
  const t = flat(createElement(Risk, { c }));
  assert.match(t, /Maximum buy \$5,000 Fill above \$5,000/);
  assert.match(t, /Largest actual fill \$5,017\.60/);
  assert.match(t, /\$17\.60 above the limit\. Fill drift/);
  assert.doesNotMatch(t, /Maximum buy \$5,000 (Within limit|Fills within limit)/);
  assert.doesNotMatch(t, /Breached/);
});

import { Trades } from "../components/sections/Trades";
import { AppRouterContext } from "next/dist/shared/lib/app-router-context.shared-runtime";
const router = { push() {}, replace() {}, back() {}, forward() {}, refresh() {}, prefetch() {} };
const inRouter = (n: unknown) => createElement(AppRouterContext.Provider, { value: router as never }, n as never);
test("trade drawer: shows the recorded check outcome when the decision exists, otherwise says evidence is unavailable", () => {
  const withDec = buildCtx(tabs, analyze(tabs, NOW), NOW, false, parseQuery({ t: "t2" }), 1);
  const a = flat(inRouter(createElement(Trades, { c: withDec })));
  assert.match(a, /Recorded on the linked decision \(outcome (?:"|&quot;)ordered t2(?:"|&quot;)\)/);
  assert.doesNotMatch(a, /the order exists|Pre-trade guardrails approved/);
  assert.match(a, /Actual fill amount \$5,017\.60/, "fill stays separate");
  const noDecTabs = { ...tabs, decisions: [] };
  const noDec = buildCtx(noDecTabs, analyze(noDecTabs, NOW), NOW, false, parseQuery({ t: "t2" }), 1);
  const b = flat(inRouter(createElement(Trades, { c: noDec })));
  assert.match(b, /Pre-trade guardrail evidence not available in this record\./);
  assert.doesNotMatch(b, /guardrails? approved|the order exists/i);
  assert.match(b, /Actual fill amount \$5,017\.60/);
});

test("Operations shows the worker run ID from the run row, says the GitHub run is not recorded, and hides it in Demo", () => {
  const withRun: Tabs = { ...tabs, reports: [row({ ts: "2026-12-16T14:47:19Z", date_et: "2026-12-16", run_id: "abc123def0", kind: "run", level: "info", message: "run complete (DRY_RUN)", payload: "{\"dry_run\": true}" })] };
  const live = buildCtx(withRun, analyze(withRun, NOW), NOW, false, parseQuery({}), 1);
  const t = flat(createElement(Operations, { c: live }));
  assert.match(t, /Worker run ID abc123def0/);
  assert.match(t, /GitHub Actions run number is not recorded by the worker/);
  const none = buildCtx(tabs, analyze(tabs, NOW), NOW, false, parseQuery({}), 1);
  assert.doesNotMatch(flat(createElement(Operations, { c: none })), /Worker run ID/);
  const demo = buildCtx(withRun, analyze(withRun, NOW), NOW, true, parseQuery({}), null);
  assert.doesNotMatch(flat(createElement(Operations, { c: demo })), /Worker run ID/);
});
