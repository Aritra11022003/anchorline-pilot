export type Row = Record<string, string>;
export type Tabs = { trades: Row[]; decisions: Row[]; reports: Row[]; costs: Row[]; sources: Row[] };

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
  let data: { ok?: boolean; rows?: Row[]; error?: string };
  try {
    data = await res.json();
  } catch {
    throw new Error("Sheet service did not return JSON (check the Apps Script deployment access).");
  }
  if (!data.ok) throw new Error(`Sheet service error for ${tab}: ${data.error ?? "unknown"}`);
  return data.rows ?? [];
}

export async function loadTabs(): Promise<{ tabs: Tabs | null; error: string | null }> {
  try {
    const [trades, decisions, reports, costs, sources] = await Promise.all(
      ["Trades", "Decisions", "Reports", "Costs", "Sources"].map(readTab),
    );
    return { tabs: { trades, decisions, reports, costs, sources }, error: null };
  } catch (e) {
    return { tabs: null, error: e instanceof Error ? e.message : "Unknown error while loading data." };
  }
}
