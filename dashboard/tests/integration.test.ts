// Run after `npm run build`. Starts the production server against a counting mock Apps Script.
import { test, before, after } from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import { spawn, type ChildProcess } from "node:child_process";
import { join } from "node:path";

const PORT = 3461, MOCK = 3462, DEAD = 3463;
const LIVE_TRADE = { trade_id: "L1", symbol: "AAPL", side: "buy", qty: "10", price: "100", date_et: "2026-12-14", reason: "live-test-reason", news_url: "https://example.org/x", source: "sec_edgar_8k", confidence: "0.8", status: "open" };
let hits = 0, mock: http.Server, withMock: ChildProcess, noEnv: ChildProcess, dead: ChildProcess;
const get = async (port: number, path: string) => {
  const r = await fetch(`http://localhost:${port}/${path}`, { redirect: "manual" });
  return { status: r.status, html: await r.text() };
};
const text = (h: string) => h.replace(/<script[\s\S]*?<\/script>/g, "").replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");
const start = (port: number, env: Record<string, string>) => {
  const e = { ...process.env, ...env } as Record<string, string>;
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
  await Promise.all([waitUp(PORT), waitUp(PORT + 10), waitUp(DEAD)]);
});
after(() => { for (const p of [withMock, noEnv, dead]) p?.kill(); mock?.close(); });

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
  for (const u of ["", "?view=summary", "?view=full", "?view=family&family=14"]) {
    hits = 0;
    const { status, html } = await get(PORT, u);
    assert.equal(status, 200, u);
    assert.ok(hits >= 5, `live must read 5 tabs (got ${hits}) for ${u}`);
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
