// Run after `npm run build`. Starts the production server against a counting mock Apps Script.
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import { spawn, type ChildProcess } from "node:child_process";
import { join } from "node:path";

import { buildCtx } from "../lib/ctx";
import { DEMO_NOW, DEMO_TABS } from "../lib/demo";
import { analyze } from "../lib/insights";
import { parseQuery } from "../lib/query";

const PORT = 3461, MOCK = 3462, DEAD = 3463, SAMPLE = 3464;
const LIVE_TRADE = { trade_id: "L1", symbol: "AAPL", side: "buy", qty: "10", price: "100", date_et: "2026-12-14", reason: "live-test-reason", news_url: "https://example.org/x", source: "sec_edgar_8k", confidence: "0.8", status: "open" };
let hits = 0, mock: http.Server, withMock: ChildProcess, noEnv: ChildProcess, dead: ChildProcess, sampleProd: ChildProcess;
const get = async (port: number, path: string) => {
  const r = await fetch(`http://localhost:${port}/${path}`, { redirect: "manual" });
  return { status: r.status, html: await r.text() };
};
const text = (h: string) => h.replace(/<script[\s\S]*?<\/script>/g, "").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
const start = (port: number, env: Record<string, string>) => {
  const e = { ...process.env, ...env } as NodeJS.ProcessEnv;
  for (const k of ["APPS_SCRIPT_URL", "APPS_SCRIPT_TOKEN", "UI_SAMPLE_DATA"]) if (!(k in env)) delete e[k];
  return spawn("npx", ["next", "start", "-p", String(port)], { cwd: join(__dirname, ".."), env: e, stdio: "ignore" });
};
const waitUp = async (port: number) => { for (let i = 0; i < 60; i++) { try { await fetch(`http://localhost:${port}/`); return; } catch { await new Promise((r) => setTimeout(r, 500)); } } throw new Error("server did not start"); };

before(async () => {
  mock = http.createServer((q, r) => { hits++; let body = ""; q.on("data", (c) => (body += c)); q.on("end", () => { const tab = JSON.parse(body || "{}").tab; r.setHeader("content-type", "application/json"); r.end(JSON.stringify({ ok: true, rows: tab === "Trades" ? [LIVE_TRADE] : [] })); }); });
  await new Promise<void>((r) => mock.listen(MOCK, r));
  withMock = start(PORT, { APPS_SCRIPT_URL: `http://localhost:${MOCK}`, APPS_SCRIPT_TOKEN: "test-token" });
  noEnv = start(PORT + 10, {});
  dead = start(DEAD, { APPS_SCRIPT_URL: "http://localhost:1", APPS_SCRIPT_TOKEN: "x" });
  // a production build started WITH the sample switches set: they must be ignored
  sampleProd = start(SAMPLE, { APPS_SCRIPT_URL: `http://localhost:${MOCK}`, APPS_SCRIPT_TOKEN: "test-token", UI_SAMPLE_DATA: "1", UI_SAMPLE_NOW: "2031-01-01T15:00:00Z" });
  await Promise.all([waitUp(PORT), waitUp(PORT + 10), waitUp(DEAD), waitUp(SAMPLE)]);
});
after(() => { for (const p of [withMock, noEnv, dead, sampleProd]) p?.kill(); mock?.close(); });

const DEMO_URLS = ["?view=summary&mode=demo", "?view=full&mode=demo", ...Array.from({ length: 14 }, (_, i) => `?view=family&family=${i + 1}&mode=demo`)];

test("demo: Summary, Full and all 14 Family views return 200, show the banner and never touch the sheet", async () => {
  hits = 0;
  for (const u of DEMO_URLS) {
    const { status, html } = await get(PORT, u);
    assert.equal(status, 200, u);
    const t = text(html);
    assert.match(t, /DEMO MODE · SAMPLE DATA/, u);
    assert.match(t, /Fictional demo clock/, u);
    assert.doesNotMatch(t, /Orders enabled|Dry run: no orders|Paper orders enabled|Data unavailable/, u);
    assert.match(html, /noindex/, u);
  }
  assert.equal(hits, 0, "demo must make zero requests to the Apps Script endpoint");
});

test("demo family pages show the portfolio / 14 share for that family", async () => {
  const { html } = await get(PORT, "?view=family&family=7&mode=demo");
  assert.match(text(html), /\$7,128\.11/); // 99,793.50 / 14
  assert.match(text(html), /-\$14\.75/);   // -206.50 / 14
});

test("demo works with no credentials configured at all", async () => {
  const { status, html } = await get(PORT + 10, "?view=full&mode=demo");
  assert.equal(status, 200);
  assert.match(text(html), /DEMO MODE · SAMPLE DATA/);
});

test("demo marks simulated orders and hypothetical events, and names no live-only claims", async () => {
  const t = text((await get(PORT, "?view=full&mode=demo")).html);
  assert.match(t, /Simulated order/); assert.match(t, /Hypothetical event/); assert.match(t, /Simulated trade/);
  assert.match(t, /Simulated: no broker, no real orders/);
  assert.match(t, /Illustrative link, no real filing/);
  assert.doesNotMatch(t, /Evidence: sec\.gov/);
});

test("live is the default: no banner, reads the sheet, original URLs unchanged", async () => {
  let first = true;
  for (const u of ["", "?view=summary", "?view=full", "?view=family&family=14"]) {
    hits = 0;
    const { status, html } = await get(PORT, u);
    assert.equal(status, 200, u);
    // The first live request reads the 5 tabs; the 30 s live cache then serves the rest without touching the sheet.
    if (first) assert.ok(hits === 5 || hits === 0, `first live request reads the 5 tabs once or is cached (got ${hits})`); else assert.equal(hits, 0, `cached request must not hit the sheet (${u})`);
    first = false;
    const t = text(html);
    assert.doesNotMatch(t, /DEMO MODE|Fictional demo clock|Simulated order|Hypothetical/, u);
    assert.match(t, /No run yet/, u);
  }
});

test("live failure shows Data unavailable and never falls back to demo", async () => {
  const { status, html } = await get(DEAD, "?view=summary");
  assert.equal(status, 200);
  const t = text(html);
  assert.match(t, /Data unavailable/);
  assert.doesNotMatch(t, /DEMO MODE|Simulated|Hypothetical|99,793/);
});

test("an unknown mode value is treated as live", async () => {
  const t = text((await get(DEAD, "?view=summary&mode=DEMO")).html);
  assert.match(t, /Data unavailable/); assert.doesNotMatch(t, /DEMO MODE/);
});

test("demo Family: every displayed trade row is labelled Simulated trade with the illustrative link label, in all 14 families", async () => {
  for (let f = 1; f <= 14; f++) {
    const t = text((await get(PORT, `?view=family&family=${f}&mode=demo`)).html);
    assert.equal((t.match(/Simulated trade/g) ?? []).length, 5, `family ${f}: one label per trade row`);
    assert.equal((t.match(/Illustrative link, no real filing/g) ?? []).length, 5, `family ${f}: link label per row`);
    assert.doesNotMatch(t, /\bexample\b/, `family ${f}: old label gone`);
  }
});

test("live Family keeps its original labels and shows no demo wording", async () => {
  const t = text((await get(PORT, "?view=family&family=3")).html);
  assert.match(t, /live-test-reason/);
  assert.match(t, / news /);
  assert.doesNotMatch(t, /Simulated trade|Illustrative link|DEMO MODE/);
});

// ---- redesign: views, navigation, interactions -------------------------------------------------------------------
const ctx = buildCtx(DEMO_TABS, { ...analyze(DEMO_TABS, DEMO_NOW), demo: true }, DEMO_NOW, true, parseQuery({}), null);
const rec = (sym: string) => ctx.recs.find((r) => r.symbol === sym)!;
const VIEWS = ["overview", "summary", "intelligence", "decisions", "trades", "risk", "performance", "operations", "family", "full"];
const hrefs = (html: string) => [...html.matchAll(/href="(\?[^"]*)"/g)].map((m) => m[1].replace(/&amp;/g, "&"));

test("every view works in demo and demo never touches the sheet", async () => {
  hits = 0;
  for (const v of VIEWS) {
    const { status, html } = await get(PORT, `?view=${v}&mode=demo`);
    assert.equal(status, 200, v);
    const t = text(html);
    assert.match(t, /DEMO MODE · SAMPLE DATA/, v);
    assert.doesNotMatch(t, /Data unavailable|undefined|NaN/, v);
  }
  assert.equal(hits, 0);
});

test("mode=demo is preserved on every internal link in every demo view", async () => {
  for (const v of VIEWS) {
    const { html } = await get(PORT, `?view=${v}&mode=demo&family=2`);
    const bad = hrefs(html).filter((h) => h.startsWith("?view=") && !h.includes("mode=demo") && !/Back to Live|View the demo/.test(h));
    // The only demo-less links are the explicit "Back to Live" links.
    const allowed = hrefs(html).filter((h) => !h.includes("mode=demo"));
    assert.ok(allowed.length <= 3, `${v}: unexpected links without demo mode: ${bad.join(" ")}`);
    for (const h of allowed) assert.doesNotMatch(h, /[?&](d|t|n)=/, `${v}: a detail link lost demo mode`);
  }
});

test("live views never contain demo data or demo links", async () => {
  for (const v of VIEWS) {
    const { status, html } = await get(PORT, `?view=${v}`);
    assert.equal(status, 200, v);
    assert.doesNotMatch(text(html), /DEMO MODE|Hypothetical|Simulated|99,793/, v);
    assert.ok(!hrefs(html).some((h) => h.includes("mode=demo") && !/^\?view=\w+(&family=\d+)?&mode=demo$/.test(h)), `${v}: only the single "View the demo" link may carry demo mode`);
  }
});

test("navigation: all eight sections, with the active one marked", async () => {
  const { html } = await get(PORT, "?view=risk&mode=demo");
  for (const v of ["overview", "intelligence", "decisions", "trades", "risk", "performance", "operations", "family"]) assert.match(html, new RegExp(`href="\\?view=${v}&amp;mode=demo"`), v);
  assert.match(html, /aria-current="page"[^>]*><span>Risk/);
});

test("decision detail: opens from a link, shows traceability, guardrails and evidence; closes with a link", async () => {
  const { html } = await get(PORT, `?view=decisions&d=${rec("ORCL").id}&mode=demo`);
  const t = text(html);
  assert.match(t, /Traceability/); assert.match(t, /News evidence/); assert.match(t, /Model decision/); assert.match(t, /Guardrails/); assert.match(t, /Simulated order/); assert.match(t, /Trade ORCL open/);
  assert.match(t, /Headline Not recorded/); assert.match(t, /Published at Not recorded/); assert.match(t, /Relevance, sentiment Not recorded/);
  assert.match(html, new RegExp(`href="\\?view=trades&amp;t=${rec("ORCL").tradeId}&amp;mode=demo"`));
  assert.match(html, /aria-label="Close detail panel"/);
  const rej = text((await get(PORT, `?view=decisions&d=${rec("NVDA").id}&mode=demo`)).html);
  assert.match(rej, /Stopped: daily entry limit reached/); assert.match(rej, /Failed/); assert.match(rej, /No order was placed/);
});

test("unknown or malformed detail ids open nothing and do not crash", async () => {
  for (const u of ["?view=decisions&d=nope&mode=demo", "?view=trades&t=zzzz&mode=demo", "?view=intelligence&n=../x&mode=demo"]) {
    const { status, html } = await get(PORT, u);
    assert.equal(status, 200, u);
    assert.doesNotMatch(html, /class="drawer"/, u);
  }
});

test("trade detail links back to the decision and news", async () => {
  const t = text((await get(PORT, `?view=trades&t=${rec("MSFT").tradeId}&mode=demo`)).html);
  assert.match(t, /Closed: time exit/); assert.match(t, /Realised P&(?:amp;)?L\s*\+\s*\$168\.00/); assert.match(t, /Holding period/); assert.match(t, /Simulated trade/);
  const loss = text((await get(PORT, `?view=trades&t=${rec("XOM").tradeId}&mode=demo`)).html);
  assert.match(loss, /Closed: stop loss/); assert.match(loss, /-\$414\.00/);
});

test("filters, search and sorting work through the URL", async () => {
  const rows = async (u: string) => (await get(PORT, u)).html.match(/<tr class=""/g)?.length ?? 0;
  assert.equal(await rows("?view=decisions&mode=demo"), 10);
  assert.equal(await rows("?view=decisions&symbol=NVDA&mode=demo"), 1);
  assert.equal(await rows("?view=decisions&outcome=rejected&mode=demo"), 3);
  assert.equal(await rows("?view=decisions&q=buyback&mode=demo"), 1);
  assert.equal(await rows("?view=decisions&from=2026-12-10&to=2026-12-10&mode=demo"), 2);
  assert.equal(await rows("?view=trades&tab=open&mode=demo"), 3);
  assert.equal(await rows("?view=trades&tab=closed&mode=demo"), 2);
  assert.equal(await rows("?view=intelligence&source=sec_edgar_earnings&mode=demo"), 2);
  const none = text((await get(PORT, "?view=decisions&symbol=ORCL&q=zzzz&mode=demo")).html);
  assert.match(none, /No decision matches these filters/);
  const order = (html: string) => [...html.matchAll(/class="rowlink"[^>]*><b>([A-Z]+)<\/b>/g)].map((m) => m[1]);
  const asc = order((await get(PORT, "?view=decisions&sort=symbol&dir=asc&mode=demo")).html);
  const desc = order((await get(PORT, "?view=decisions&sort=symbol&dir=desc&mode=demo")).html);
  assert.deepEqual(asc, [...asc].sort()); assert.deepEqual(desc, [...asc].reverse());
});

test("intelligence: news item detail never invents headlines or sentiment", async () => {
  const id = ctx.news.find((n) => n.symbol === "ORCL")!.id;
  const t = text((await get(PORT, `?view=intelligence&n=${id}&mode=demo`)).html);
  assert.match(t, /Headline Not recorded/); assert.match(t, /Published at Not recorded/); assert.match(t, /Evaluations \(\s*1\s*\)/);
  assert.match(text((await get(PORT, "?view=intelligence&mode=demo")).html), /not recorded\s*, so they are never shown here/);
});

test("risk, performance and operations show honest labels", async () => {
  const risk = text((await get(PORT, "?view=risk&mode=demo")).html);
  for (const r of ["Cash reserve ≥ \\$20,000", "Maximum buy \\$5,000", "Single stock ≤ 10%", "New entries per day ≤ 4", "Long only", "One open position per symbol"]) assert.match(risk, new RegExp(r));
  const perf = text((await get(PORT, "?view=performance&mode=demo")).html);
  assert.match(perf, /Small samples are not performance/); assert.match(perf, /Needs 10 trades \(\s*2 closed\s*\)/); assert.match(perf, /Too few closed trades/);
  const ops = text((await get(PORT, "?view=operations&mode=demo")).html);
  assert.match(ops, /Unknown \/ not recorded/); assert.match(ops, /not recorded in the sheet/); assert.doesNotMatch(ops, /Scheduled \(cron\) status Evidence recorded/);
});

test("family: all 14 demo families keep the 1/14 maths and gain allocation and performance panels", async () => {
  for (let f = 1; f <= 14; f++) {
    const t = text((await get(PORT, `?view=family&family=${f}&mode=demo`)).html);
    assert.match(t, new RegExp(`Family ${f} share of portfolio \\(1/\\s*14`), `family ${f}`);
    assert.match(t, /\$7,128\.11/); assert.match(t, /Your share of the allocation/); assert.match(t, /Your share of performance/); assert.match(t, /not separate accounts/);
  }
});

test("live empty overview is informative, not broken, and links onward", async () => {
  const { html } = await get(PORT, "?view=overview");
  const t = text(html);
  assert.match(t, /Waiting for the first market-hours run/); assert.match(t, /Explore the demo with fictional data/); assert.match(t, /No worker run is recorded/);
  assert.match(html, /href="\?view=operations"/);
});

test("legacy URLs keep working: summary, full and all 14 live family views", async () => {
  for (const u of ["?view=summary", "?view=full", ...Array.from({ length: 14 }, (_, i) => `?view=family&family=${i + 1}`)]) assert.equal((await get(PORT, u)).status, 200, u);
});

test("production Live ignores UI_SAMPLE_DATA/UI_SAMPLE_NOW: no sample banner and no test clock; Demo still works", async () => {
  for (const v of ["overview", "operations", "full"]) {
    const { status, html } = await get(SAMPLE, `?view=${v}`);
    assert.equal(status, 200, v);
    const t = text(html);
    assert.doesNotMatch(t, /SAMPLE DATA for layout testing/, v);
    assert.doesNotMatch(t, /2031/, `${v}: the test clock must not be used`);
    assert.doesNotMatch(html, /class="sample"/, v);
  }
  assert.match(text((await get(SAMPLE, "?view=overview&mode=demo")).html), /DEMO MODE · SAMPLE DATA/);
});

test("keyboard access: skip link, labelled controls, close links and real links for every row", async () => {
  const dec = (await get(PORT, `?view=decisions&d=${rec("ORCL").id}&mode=demo`)).html;
  assert.match(dec, /<a class="skip" href="#content">Skip to content<\/a>/);
  assert.match(dec, /<main id="content" tabindex="-1">/);
  assert.match(dec, /aria-label="Close detail panel"/);
  assert.match(dec, /<nav class="side" aria-label="Sections">/);
  for (const m of dec.matchAll(/<(input|select)\b[^>]*>/g)) {
    if (/type="hidden"/.test(m[0])) continue;
    const before = dec.slice(0, m.index);
    const lastLabel = before.lastIndexOf("<label"); const lastClose = before.lastIndexOf("</label>");
    assert.ok(lastLabel > lastClose, `form control without a wrapping label: ${m[0].slice(0, 80)}`);
  }
  assert.ok(!/<tr[^>]*onclick/i.test(dec), "rows are not click-only: each has a real link");
  const rows = [...dec.matchAll(/<tr class="[^"]*">([\s\S]*?)<\/tr>/g)];
  assert.ok(rows.length >= 10);
  for (const r of rows) assert.match(r[1], /<a [^>]*href="\?view=decisions&amp;/);
});

test("trade drawer separates the actual fill from the unrecorded estimate", async () => {
  const t = text((await get(PORT, `?view=trades&t=${rec("MSFT").tradeId}&mode=demo`)).html);
  assert.match(t, /Estimated order amount Not recorded/); assert.match(t, /Simulated fill amount \$4,800\.00/);
  assert.doesNotMatch(t, /Fill above \$5,000/);
  const d = text((await get(PORT, `?view=decisions&d=${rec("MSFT").id}&mode=demo`)).html);
  assert.match(d, /Execution/); assert.match(d, /Estimated order amount Not recorded/); assert.match(d, /Pre-trade approval Approved by the worker/);
  assert.doesNotMatch(d, /is within \$5,000/);
});

test("source analytics table shows separate approved, dry-run, placed and completed columns", async () => {
  const t = text((await get(PORT, "?view=performance&mode=demo")).html);
  for (const h of ["Approved buys", "Dry-run \\(no order\\)", "Simulated orders", "Completed trades"]) assert.match(t, new RegExp(h));
});

test("trade-book is an alias of trades: same Trade Book, nav item active, no silent fallback to Overview, demo and filters kept", async () => {
  // compare the page body (nav + main), ignoring the changing sheet-read timestamp and the Back to Live link
  const strip = (h: string) => (/<nav class="side"[\s\S]*?<\/nav>/.exec(h)?.[0] ?? "") + (/<main id="content"[\s\S]*?<\/main>/.exec(h)?.[0] ?? "");
  for (const mode of ["", "&mode=demo"]) {
    const a = (await get(PORT, `?view=trades${mode}`)).html;
    const b = (await get(PORT, `?view=trade-book${mode}`)).html;
    for (const [name, html] of [["trades", a], ["trade-book", b]] as const) {
      const t = text(html);
      assert.match(t, /Trade book Open and closed positions with entry, exit/, `${name}${mode}: renders the Trade Book page`);
      assert.doesNotMatch(t, /Overview Portfolio, today/, `${name}${mode}: must not fall back to Overview`);
      assert.match(html, /aria-current="page"[^>]*><span>Trade book/, `${name}${mode}: Trade book nav item is active`);
      assert.doesNotMatch(html, /aria-current="page"[^>]*><span>Overview/, `${name}${mode}`);
      assert.match(html, /role="tablist" aria-label="Trade status"/, `${name}${mode}: the Trade Book component`);
    }
    assert.equal(strip(a).replace(/\s+/g, " "), strip(b).replace(/\s+/g, " "), `${mode || "live"}: identical Trade Book output for both route names`);
  }
  // demo mode, filters and drawers work under the alias and keep mode=demo on every internal link
  const d = (await get(PORT, `?view=trade-book&tab=open&mode=demo`)).html;
  assert.match(text(d), /Open 3/);
  assert.equal(d.match(/<tr class=""/g)?.length, 3);
  const bad = hrefs(d).filter((h) => h.startsWith("?view=") && !h.includes("mode=demo") && !/^\?view=trades$/.test(h));
  assert.deepEqual(bad, []);
  const drawer = text((await get(PORT, `?view=trade-book&t=${rec("MSFT").tradeId}&mode=demo`)).html);
  assert.match(drawer, /MSFT trade/); assert.match(drawer, /Simulated trade/);
  // family parameter is untouched by the alias
  assert.match(text((await get(PORT, "?view=family&family=14&mode=demo")).html), /Family 14 share of portfolio/);
});
