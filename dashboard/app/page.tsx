import { AutoRefresh } from "../components/Client";
import { Family, Full, Summary } from "../components/Views";
import { ago, ist } from "../lib/format";
import { analyze, type Insights } from "../lib/insights";
import { loadTabs } from "../lib/data";
import { DEMO_NOW, DEMO_TABS } from "../lib/demo";
import { isDemoMode } from "../lib/mode";
import type { Metadata } from "next";

export const dynamic = "force-dynamic";

const VIEWS = [
  { key: "summary", label: "Summary", who: "Mr Anand" },
  { key: "full", label: "Full", who: "Karthik" },
  { key: "family", label: "Family", who: "Clients" },
] as const;

const STATE_CHIP: Record<Insights["state"], [string, string]> = {
  live: ["Live", "ok"], stale: ["Stale data", "bad"], market_closed: ["Market closed", "idle"], no_run: ["No run yet", "idle"],
};

export async function generateMetadata({ searchParams }: { searchParams: Promise<{ mode?: string }> }): Promise<Metadata> {
  if (!isDemoMode((await searchParams).mode)) return {};
  return { title: "DEMO (fictional data) - Anchorline Capital", robots: { index: false, follow: false } };
}

export default async function Page({ searchParams }: { searchParams: Promise<{ view?: string; family?: string; mode?: string }> }) {
  const sp = await searchParams;
  const demo = isDemoMode(sp.mode);
  const q = demo ? "&mode=demo" : "";
  const view = VIEWS.some((v) => v.key === sp.view) ? sp.view! : "summary";
  const family = Math.min(14, Math.max(1, parseInt(sp.family ?? "1", 10) || 1));
  // UI_SAMPLE_NOW only works together with UI_SAMPLE_DATA=1 (local layout testing); never set in deployments.
  const sampleNow = !demo && process.env.UI_SAMPLE_DATA === "1" ? process.env.UI_SAMPLE_NOW : undefined;
  const now = demo ? DEMO_NOW : sampleNow ? new Date(sampleNow) : new Date();
  // Demo mode never calls loadTabs(), so it never reads the sheet credentials. Live errors never fall back to demo data.
  const { tabs, error } = demo ? { tabs: DEMO_TABS, error: null } : await loadTabs();
  let s: Insights | null = null;
  let renderError = error;
  if (tabs) {
    try {
      s = demo ? { ...analyze(tabs, now), demo: true } : analyze(tabs, now);
    } catch (e) {
      renderError = e instanceof Error ? e.message : "Could not read the data.";
    }
  }
  return (
    <div className="shell">
      {!demo && <AutoRefresh />}
      {demo && (
        <div className="demo-banner" role="status">
          <b>DEMO MODE · SAMPLE DATA</b>
          <span>Fictional, hypothetical scenarios with simulated orders. Not real news, not real trades, not actual or expected performance, not investment advice.</span>
          <a href={`?view=${view}${view === "family" ? `&family=${family}` : ""}`}>Back to Live</a>
        </div>
      )}
      {!demo && process.env.UI_SAMPLE_DATA === "1" && <div className="sample">SAMPLE DATA for layout testing only. Not real portfolio performance.</div>}
      <header className="top">
        <div className="brand">
          <div className="logo" aria-hidden>A</div>
          <div>
            <h1>Anchorline Capital</h1>
            <p>{demo ? "Demo mode · fictional scenarios dated 7–10 Dec 2026 · not investment advice" : "News-driven paper-trading pilot · 14–18 Dec 2026 · not investment advice"}</p>
          </div>
        </div>
        <div className="chips">
          {demo ? <span className="chip c-demo">Demo · fictional</span> : <span className="chip c-info">Paper trading</span>}
          {!demo && s && s.dryRun !== null && <span className={`chip c-${s.dryRun ? "warn" : "ok"}`}>{s.dryRun ? "Dry run: no orders" : "Orders enabled"}</span>}
          {demo ? <span className="chip c-demo">Simulated orders</span> : s ? <span className={`chip c-${STATE_CHIP[s.state][1]}`}>{STATE_CHIP[s.state][0]}</span> : <span className="chip c-bad">Data unavailable</span>}
        </div>
      </header>
      <nav className="tabs" aria-label="Views">
        {VIEWS.map((v) => (
          <a key={v.key} href={`?view=${v.key}${q}`} className={v.key === view ? "active" : ""} aria-current={v.key === view ? "page" : undefined}>
            {v.label}<small>{v.who}</small>
          </a>
        ))}
        {view === "full" && (
          <span className="jump">
            <a href="#decisions">Decisions</a><a href="#trades">Trades</a><a href="#risk">Risk</a><a href="#system">System</a>
          </span>
        )}
      </nav>
      <p className="asof">
        {demo ? "Fictional demo clock" : "Data as of"} {ist(now.toISOString())}
        {s?.lastSnap ? ` · last snapshot ${ist(s.lastSnap.ts)} (${ago(s.lastSnap.ts, now)})` : ""} · trading dates in ET, times in IST
      </p>
      {renderError && (
        <div className="note n-bad" role="alert">
          <b>Data unavailable.</b> {renderError} Nothing below is shown as a result; this page retries automatically and on every refresh.
        </div>
      )}
      <main>
        {s ? (view === "full" ? <Full s={s} now={now} /> : view === "family" ? <Family s={s} family={family} now={now} /> : <Summary s={s} now={now} />)
          : <p className="empty">No data to show yet.</p>}
      </main>
      <footer>{demo ? "DEMO MODE: all content is fictional and illustrative, generated by hand, never read from or written to any sheet or broker. It is not actual or expected performance and not investment advice." : "Paper-trading pilot. Figures come from the Anchorline pilot sheet written by the trading worker. Nothing here is investment advice."}</footer>
    </div>
  );
}
