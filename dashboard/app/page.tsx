import { AutoRefresh } from "../components/Client";
import { Family, Full, Summary } from "../components/Views";
import { ago, ist } from "../lib/format";
import { analyze, type Insights } from "../lib/insights";
import { loadTabs } from "../lib/data";

export const dynamic = "force-dynamic";

const VIEWS = [
  { key: "summary", label: "Summary", who: "Mr Anand" },
  { key: "full", label: "Full", who: "Karthik" },
  { key: "family", label: "Family", who: "Clients" },
] as const;

const STATE_CHIP: Record<Insights["state"], [string, string]> = {
  live: ["Live", "ok"], stale: ["Stale data", "bad"], market_closed: ["Market closed", "idle"], no_run: ["No run yet", "idle"],
};

export default async function Page({ searchParams }: { searchParams: Promise<{ view?: string; family?: string }> }) {
  const sp = await searchParams;
  const view = VIEWS.some((v) => v.key === sp.view) ? sp.view! : "summary";
  const family = Math.min(14, Math.max(1, parseInt(sp.family ?? "1", 10) || 1));
  // UI_SAMPLE_NOW only works together with UI_SAMPLE_DATA=1 (local layout testing); never set in deployments.
  const sampleNow = process.env.UI_SAMPLE_DATA === "1" ? process.env.UI_SAMPLE_NOW : undefined;
  const now = sampleNow ? new Date(sampleNow) : new Date();
  const { tabs, error } = await loadTabs();
  let s: Insights | null = null;
  let renderError = error;
  if (tabs) {
    try {
      s = analyze(tabs, now);
    } catch (e) {
      renderError = e instanceof Error ? e.message : "Could not read the data.";
    }
  }
  return (
    <div className="shell">
      <AutoRefresh />
      {process.env.UI_SAMPLE_DATA === "1" && <div className="sample">SAMPLE DATA for layout testing only. Not real portfolio performance.</div>}
      <header className="top">
        <div className="brand">
          <div className="logo" aria-hidden>A</div>
          <div>
            <h1>Anchorline Capital</h1>
            <p>News-driven paper-trading pilot · 14–18 Dec 2026 · not investment advice</p>
          </div>
        </div>
        <div className="chips">
          <span className="chip c-info">Paper trading</span>
          {s && s.dryRun !== null && <span className={`chip c-${s.dryRun ? "warn" : "ok"}`}>{s.dryRun ? "Dry run: no orders" : "Orders enabled"}</span>}
          {s ? <span className={`chip c-${STATE_CHIP[s.state][1]}`}>{STATE_CHIP[s.state][0]}</span> : <span className="chip c-bad">Data unavailable</span>}
        </div>
      </header>
      <nav className="tabs" aria-label="Views">
        {VIEWS.map((v) => (
          <a key={v.key} href={`?view=${v.key}`} className={v.key === view ? "active" : ""} aria-current={v.key === view ? "page" : undefined}>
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
        Data as of {ist(now.toISOString())}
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
      <footer>Paper-trading pilot. Figures come from the Anchorline pilot sheet written by the trading worker. Nothing here is investment advice.</footer>
    </div>
  );
}
