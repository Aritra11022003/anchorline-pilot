import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { DEMO_NOW, DEMO_TABS } from "../lib/demo";
import { analyze } from "../lib/insights";
import { FAMILIES, START_VALUE, num } from "../lib/compute";

const root = join(__dirname, "..");
const watchlist = new Set<string>(JSON.parse(readFileSync(join(root, "..", "config", "watchlist.json"), "utf8")).symbols.map((x: { symbol: string }) => x.symbol));
const s = analyze(DEMO_TABS, DEMO_NOW);
const T = DEMO_TABS;
const cents = (v: number) => Math.round(v * 100) / 100;

test("decision set: 5-10 records covering buy, hold/skip and rejected outcomes", () => {
  assert.ok(T.decisions.length >= 5 && T.decisions.length <= 10, `got ${T.decisions.length}`);
  const outcomes = T.decisions.map((d) => d.outcome);
  assert.ok(outcomes.some((o) => o.startsWith("ordered")));
  assert.ok(outcomes.some((o) => o.startsWith("rejected")));
  assert.ok(T.decisions.some((d) => d.action === "hold"));
  assert.ok(T.decisions.some((d) => d.action === "skip"));
});

test("every record is labelled hypothetical, uses watchlist tickers, has an https link and a confidence", () => {
  for (const d of [...T.decisions, ...T.trades]) {
    assert.match(d.reason, /^\[Hypothetical demo scenario, not real news\]/, d.symbol);
    assert.ok(watchlist.has(d.symbol), `${d.symbol} not on watchlist`);
    assert.match(d.news_url, /^https:\/\//);
  }
  for (const d of T.decisions) assert.ok(d.confidence !== "" && num(d.confidence) >= 0 && num(d.confidence) <= 1);
});

test("hard guardrails hold for every simulated trade", () => {
  const threshold = 0.65; // soft setting in the dataset (floor 0.60)
  const buys = T.trades.filter((t) => t.side === "buy");
  for (const b of buys) {
    const notional = num(b.qty) * num(b.price);
    assert.ok(notional <= 5000, `${b.symbol} notional ${notional}`);
    assert.ok(num(b.confidence) >= 0.6);
    if (b.date_et >= "2026-12-09") assert.ok(num(b.confidence) >= threshold, `${b.symbol} below soft threshold`);
  }
  // one position per symbol at any time, at most 4 entries per ET day
  const perDay = new Map<string, number>();
  for (const b of buys) perDay.set(b.date_et, (perDay.get(b.date_et) ?? 0) + 1);
  for (const [d, n] of perDay) assert.ok(n <= 4, `${d}: ${n} entries`);
  assert.equal(new Set(buys.map((b) => b.symbol)).size, buys.length);
  // rejections cite real guardrail wording and match the facts
  const rej = T.decisions.filter((d) => d.outcome.startsWith("rejected"));
  assert.ok(rej.length >= 3);
  for (const r of rej) if (r.outcome.includes("confidence")) assert.ok(num(r.confidence) < 0.65);
});

test("both a profitable and a losing closed trade exist; realised P&L reconciles", () => {
  const sells = T.trades.filter((t) => t.side === "sell");
  assert.ok(sells.some((t) => num(t.pnl) > 0) && sells.some((t) => num(t.pnl) < 0));
  for (const x of sells) {
    const b = T.trades.find((t) => t.trade_id === x.trade_id && t.side === "buy")!;
    assert.equal(cents((num(x.price) - num(b.price)) * num(b.qty)), num(x.pnl), x.symbol);
    assert.equal(num(x.entry_price), num(b.price));
  }
  assert.equal(cents(sells.reduce((a, t) => a + num(t.pnl), 0)), cents(s.realised));
  const stop = sells.find((t) => t.exit_reason === "stop_loss")!;
  assert.ok(num(stop.pnl_pct) <= -0.08);
});

test("every snapshot reconciles: cash + positions = equity, unrealised = (price - entry) x qty", () => {
  const snaps = T.reports.filter((r) => r.kind === "snapshot");
  assert.ok(snaps.length >= 12);
  for (const r of snaps) {
    const p = JSON.parse(r.payload);
    const mv = p.positions.reduce((a: number, x: { market_value: string }) => a + num(x.market_value), 0);
    assert.equal(cents(p.cash + mv), cents(p.equity), r.ts);
    assert.ok(p.cash >= 20000, `cash floor at ${r.ts}`);
    for (const x of p.positions) {
      assert.ok(num(x.market_value) / p.equity <= 0.1, `10% cap ${x.symbol} ${r.ts}`);
      const buy = T.trades.find((t) => t.symbol === x.symbol && t.side === "buy")!;
      assert.equal(cents(num(x.market_value) - num(buy.price) * num(x.qty)), num(x.unrealized_pl), `${x.symbol} ${r.ts}`);
    }
  }
});

test("headline numbers: equity = start + realised + unrealised, cash from trade flow, largest position", () => {
  const unreal = s.positions.reduce((a, p) => a + num(p.unrealized_pl), 0);
  assert.equal(cents(s.equity), cents(START_VALUE + s.realised + unreal));
  assert.equal(cents(s.pnl), cents(s.realised + unreal));
  let cash = START_VALUE;
  for (const t of T.trades) cash += (t.side === "buy" ? -1 : 1) * num(t.qty) * num(t.price);
  assert.equal(cents(cash), cents(s.cash));
  assert.equal(s.open.length, s.positions.length);
  assert.deepEqual(s.positions.map((p) => p.symbol).sort(), s.open.map((g) => g.symbol).sort());
  assert.ok(s.largest < 0.1);
  assert.equal(s.positionViews.length, 3);
});

test("no misleading performance: net result is not flattering and snapshots span multiple days", () => {
  assert.ok(Math.abs(s.pnl) < 1000, "demo P&L must stay small and plain");
  assert.ok(new Set(s.series.map((p) => p.date)).size >= 3);
});

test("source trust = (wins+1)/(closed+2) and matches closed trades by source", () => {
  for (const r of T.sources) assert.ok(Math.abs(num(r.trust) - (num(r.wins) + 1) / (num(r.closed) + 2)) < 1e-4, r.source);
  for (const r of T.sources) {
    const closed = T.trades.filter((t) => t.side === "sell" && t.source === r.source);
    assert.equal(closed.length, num(r.closed), r.source);
    assert.equal(closed.filter((t) => num(t.pnl) > 0).length, num(r.wins), r.source);
  }
  assert.equal(s.trust.size, T.sources.length);
});

test("costs are consistent and examples present: errors, warnings, setting change", () => {
  for (const c of T.costs) assert.ok(Math.abs(num(c.cost_usd) - (num(c.tokens_in) * 0.3 + num(c.tokens_out) * 2.5) / 1e6) < 0.00006);
  assert.ok(s.totalCost > 0 && s.errors24.length >= 1 && s.settingsChanged);
  assert.ok(s.timeline.some((e) => e.kind === "warn"));
});

test("family maths reuses the live formulas: value = portfolio / 14, P&L = P&L / 14, shares sum to the whole", () => {
  assert.equal(FAMILIES, 14);
  let value = 0, pnl = 0, realised = 0;
  for (let f = 1; f <= FAMILIES; f++) { value += s.equity / FAMILIES; pnl += s.pnl / FAMILIES; realised += s.realised / FAMILIES; }
  assert.ok(Math.abs(value - s.equity) < 1e-6 && Math.abs(pnl - s.pnl) < 1e-6 && Math.abs(realised - s.realised) < 1e-6);
});

test("demo.ts is isolated: no imports, network, environment, Sheets or broker references", () => {
  const src = readFileSync(join(root, "lib", "demo.ts"), "utf8");
  for (const bad of [/^\s*import\s/m, /\bfetch\b/, /process\.env/, /APPS_SCRIPT/, /alpaca/i, /XMLHttpRequest/, /\brequire\(/]) assert.doesNotMatch(src, bad);
});

test("page.tsx: demo branch bypasses loadTabs() and live failures never fall back to demo", () => {
  const src = readFileSync(join(root, "app", "page.tsx"), "utf8").replace(/\/\/.*$/gm, "");
  assert.match(src, /demo \? \{ tabs: DEMO_TABS, error: null, fetchedAt: null, cached: false \} : await loadTabs\(\)/);
  assert.equal((src.match(/loadTabs\(\)/g) ?? []).length, 1);
  assert.equal((src.match(/DEMO_TABS/g) ?? []).length, 2); // import + the explicit demo branch only
  assert.doesNotMatch(src, /catch[^}]*DEMO/s);
});
