export type Row = Record<string, string>;
export type Tabs = { trades: Row[]; decisions: Row[]; reports: Row[]; costs: Row[]; sources: Row[] };

/** Result of a Live load. `fetchedAt` is when the sheet was actually read (epoch ms), never the render time. */
export type Loaded = { tabs: Tabs | null; error: string | null; fetchedAt: number | null; cached: boolean };

/**
 * Live-data cache: a best-effort, in-memory cache that lives inside ONE server process (one serverless instance or one
 * `next start`). It is NOT a shared or global cache: other instances, cold starts and redeploys each start empty and
 * read the sheet themselves, so a cache hit is never guaranteed (cross-instance hits are not guaranteed). It only trims repeated reads that reach the same warm
 * instance within 30 s. No external cache service is involved.
 * Only successful, valid reads are stored; failures are never cached; concurrent requests share one read; the
 * timestamp reported to the page is when the sheet was actually read.
 */
export const LIVE_CACHE_TTL_MS = 30_000;

// Server-side only: the Apps Script token never reaches the browser.
async function readTab(tab: string): Promise<Row[]> {
  const url = process.env.APPS_SCRIPT_URL;
  const token = process.env.APPS_SCRIPT_TOKEN;
  if (!url || !token) throw new Error("APPS_SCRIPT_URL and APPS_SCRIPT_TOKEN are not configured on the server.");
  const res = await fetch(url, {
    method: "POST",
    body: JSON.stringify({ token, tab, action: "read" }),
    headers: { "Content-Type": "text/plain" },
    cache: "no-store",
    signal: AbortSignal.timeout(20000),
  });
  if (!res.ok) throw new Error(`Sheet service answered HTTP ${res.status} for ${tab}.`);
  let data: { ok?: boolean; rows?: unknown; error?: string };
  try {
    data = await res.json();
  } catch {
    throw new Error("Sheet service did not return JSON (check the Apps Script deployment access).");
  }
  if (!data.ok) throw new Error(`Sheet service error for ${tab}: ${data.error ?? "unknown"}`);
  const rows = data.rows ?? [];
  // Invalid payloads are errors, so they can never be cached or shown as data.
  if (!Array.isArray(rows) || rows.some((r) => r === null || typeof r !== "object" || Array.isArray(r))) {
    throw new Error(`Sheet service returned an invalid row list for ${tab}.`);
  }
  return rows as Row[];
}

async function readAll(): Promise<Tabs> {
  const [trades, decisions, reports, costs, sources] = await Promise.all(["Trades", "Decisions", "Reports", "Costs", "Sources"].map(readTab));
  return { trades, decisions, reports, costs, sources };
}

// Live-only cache: only successful, valid reads are kept, for at most 30 s. Demo mode never reaches this module.
let cache: { at: number; tabs: Tabs } | null = null;
let inflight: Promise<{ at: number; tabs: Tabs }> | null = null;

export function clearLiveCache() {
  cache = null;
  inflight = null;
}

export async function loadTabs(opts: { now?: () => number; ttlMs?: number } = {}): Promise<Loaded> {
  const now = opts.now ?? Date.now;
  const ttl = opts.ttlMs ?? LIVE_CACHE_TTL_MS;
  if (cache && now() - cache.at < ttl) return { tabs: cache.tabs, error: null, fetchedAt: cache.at, cached: true };
  try {
    if (!inflight) {
      inflight = readAll()
        .then((tabs) => ({ at: now(), tabs }))
        .finally(() => { inflight = null; });
    }
    const got = await inflight;
    cache = got; // reached only when readAll resolved with valid data
    return { tabs: got.tabs, error: null, fetchedAt: got.at, cached: false };
  } catch (e) {
    return { tabs: null, error: e instanceof Error ? e.message : "Unknown error while loading data.", fetchedAt: null, cached: false };
  }
}
