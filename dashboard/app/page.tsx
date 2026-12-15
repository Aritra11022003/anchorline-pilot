import { Family, Full, Summary } from "../components/Views";
import { summarize } from "../lib/compute";
import { loadTabs } from "../lib/data";

export const dynamic = "force-dynamic";

const VIEWS = [
  { key: "summary", label: "Summary" },
  { key: "full", label: "Full" },
  { key: "family", label: "Family" },
] as const;

export default async function Page({ searchParams }: { searchParams: Promise<{ view?: string; family?: string }> }) {
  const sp = await searchParams;
  const view = VIEWS.some((v) => v.key === sp.view) ? sp.view! : "summary";
  const family = Math.min(14, Math.max(1, parseInt(sp.family ?? "1", 10) || 1));
  const { tabs, error } = await loadTabs();
  let body: React.ReactNode;
  let renderError = error;
  if (tabs) {
    try {
      const s = summarize(tabs);
      body = view === "full" ? <Full s={s} /> : view === "family" ? <Family s={s} family={family} /> : <Summary s={s} />;
    } catch (e) {
      renderError = e instanceof Error ? e.message : "Could not read the data.";
    }
  }
  return (
    <main>
      <header>
        <h1>Anchorline Capital: news-driven paper-trading pilot</h1>
        <p className="sub">Paper trading only, no real money. Not investment advice. Window 14-18 Dec 2026.</p>
        <nav>
          {VIEWS.map((v) => (
            <a key={v.key} href={`?view=${v.key}`} className={v.key === view ? "active" : ""}>{v.label}</a>
          ))}
        </nav>
      </header>
      {renderError && (
        <div className="error" role="alert">
          Data is temporarily unavailable: {renderError} Showing an empty state; this page retries on every refresh.
        </div>
      )}
      {body ?? <p className="empty">No data to show yet.</p>}
    </main>
  );
}
