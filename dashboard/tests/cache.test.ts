import { test, beforeEach, afterEach } from "node:test";
import assert from "node:assert/strict";
import { clearLiveCache, loadTabs } from "../lib/data";

const realFetch = globalThis.fetch;
let calls: string[] = [];
let mode: "ok" | "http500" | "notok" | "badrows" | "rowarray" | "notjson" = "ok";

beforeEach(() => {
  clearLiveCache();
  calls = [];
  mode = "ok";
  process.env.APPS_SCRIPT_URL = "http://sheet.invalid/exec";
  process.env.APPS_SCRIPT_TOKEN = "test-token";
  globalThis.fetch = (async (_u: unknown, init?: RequestInit) => {
    const tab = JSON.parse(String(init?.body)).tab as string;
    calls.push(tab);
    const json = (b: unknown, status = 200) => ({ ok: status < 400, status, json: async () => b }) as unknown as Response;
    if (mode === "http500") return json({}, 500);
    if (mode === "notok") return json({ ok: false, error: "unauthorized" });
    if (mode === "badrows") return json({ ok: true, rows: "nope" });
    if (mode === "rowarray") return json({ ok: true, rows: [["a", "b"]] });
    if (mode === "notjson") return { ok: true, status: 200, json: async () => { throw new Error("x"); } } as unknown as Response;
    return json({ ok: true, rows: [{ a: "1" }] });
  }) as typeof fetch;
});
afterEach(() => { globalThis.fetch = realFetch; });

test("a successful read is cached for 30 s and the timestamp stays the time of the actual read", async () => {
  let t = 1_000_000;
  const a = await loadTabs({ now: () => t });
  assert.equal(calls.length, 5);
  assert.equal(a.cached, false);
  t += 29_000;
  const b = await loadTabs({ now: () => t });
  assert.equal(calls.length, 5, "no new request inside the TTL");
  assert.equal(b.cached, true);
  assert.equal(b.fetchedAt, 1_000_000, "cached data keeps its original read time");
  t += 2_000; // 31 s after the read
  const c = await loadTabs({ now: () => t });
  assert.equal(calls.length, 10, "expired: reads the sheet again");
  assert.equal(c.cached, false);
  assert.equal(c.fetchedAt, t);
});

test("failed responses are never cached", async () => {
  for (const m of ["http500", "notok", "notjson"] as const) {
    clearLiveCache(); calls = []; mode = m;
    const bad = await loadTabs({ now: () => 5 });
    assert.ok(bad.error && bad.tabs === null && bad.fetchedAt === null, m);
    mode = "ok";
    const good = await loadTabs({ now: () => 6 });
    assert.equal(good.error, null, `${m}: the next request must retry, not replay the failure`);
    assert.equal(good.cached, false);
  }
});

test("invalid payloads are errors and are never cached", async () => {
  for (const m of ["badrows", "rowarray"] as const) {
    clearLiveCache(); mode = m; calls = [];
    const bad = await loadTabs({ now: () => 1 });
    assert.match(bad.error ?? "", /invalid row list/, m);
    mode = "ok";
    const good = await loadTabs({ now: () => 2 });
    assert.equal(good.error, null);
    assert.equal(good.cached, false, `${m}: nothing invalid was cached`);
  }
});

test("missing credentials is an error and is not cached", async () => {
  delete process.env.APPS_SCRIPT_URL;
  const bad = await loadTabs({ now: () => 1 });
  assert.match(bad.error ?? "", /not configured/);
  assert.equal(calls.length, 0);
});

test("concurrent requests share one read of the five tabs", async () => {
  const [a, b, c] = await Promise.all([loadTabs({ now: () => 9 }), loadTabs({ now: () => 9 }), loadTabs({ now: () => 9 })]);
  assert.equal(calls.length, 5);
  assert.ok(a.tabs && b.tabs && c.tabs);
});
