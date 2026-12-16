import type { Metadata } from "next";
import { AutoRefresh } from "../components/Client";
import { Decisions, Intelligence } from "../components/sections/Decisions";
import { Operations } from "../components/sections/Operations";
import { Overview } from "../components/sections/Overview";
import { Performance } from "../components/sections/Performance";
import { Risk } from "../components/sections/Risk";
import { Trades } from "../components/sections/Trades";
import { PageHead } from "../components/ui";
import { Family, Full } from "../components/Views";
import { buildCtx, type Ctx } from "../lib/ctx";
import { loadTabs } from "../lib/data";
import { DEMO_NOW, DEMO_TABS } from "../lib/demo";
import { ago, ist } from "../lib/format";
import { analyze, type Insights } from "../lib/insights";
import { isDemoMode } from "../lib/mode";
import { sampleSettings } from "../lib/sample";
import { makeHref, parseQuery, resolveView, type ViewKey } from "../lib/query";

export const dynamic = "force-dynamic";

export async function generateMetadata({ searchParams }: { searchParams: Promise<{ mode?: string }> }): Promise<Metadata> {
  if (!isDemoMode((await searchParams).mode)) return {};
  return { title: "DEMO (fictional data) - Anchorline Capital", robots: { index: false, follow: false } };
}

const NAV: { view: ViewKey; label: string; hint: string }[] = [
  { view: "overview", label: "Overview", hint: "What is happening" },
  { view: "intelligence", label: "Intelligence", hint: "News and sources" },
  { view: "decisions", label: "Decisions", hint: "AI decision centre" },
  { view: "trades", label: "Trade book", hint: "Positions and exits" },
  { view: "risk", label: "Risk", hint: "Limits and headroom" },
  { view: "performance", label: "Performance", hint: "Analytics" },
  { view: "operations", label: "Operations", hint: "System health" },
  { view: "family", label: "Family", hint: "14-family view" },
];

const HEAD: Record<ViewKey, [string, string]> = {
  overview: ["Overview", "Portfolio, today’s activity, AI decisions, risks and system status at a glance."],
  intelligence: ["Market intelligence", "News items the worker fetched, their sources and how the model used them."],
  decisions: ["AI decision centre", "Every BUY, HOLD and rejection with evidence, guardrail results and traceability."],
  trades: ["Trade book", "Open and closed positions with entry, exit, P&L, holding period and linked decisions. Read only."],
  risk: ["Risk centre", "The fixed rules, how close each one is, and what happens when one is hit."],
  performance: ["Performance analytics", "Equity, realised and unrealised P&L, outcomes and source credibility. Small samples are labelled."],
  operations: ["System operations", "What the recorded data proves about the worker, and what it cannot."],
  family: ["Family view", "Each family’s equal 1/14 allocation of the overall paper portfolio."],
  full: ["Full report", "The original all-in-one page: every section on a single screen."],
};

const STATE_CHIP: Record<Insights["state"], [string, string]> = {
  live: ["Live", "ok"], stale: ["Stale data", "bad"], market_closed: ["Market closed", "idle"], no_run: ["No run yet", "idle"],
};

export default async function Page({ searchParams }: { searchParams: Promise<Record<string, string | undefined>> }) {
  const sp = await searchParams;
  const demo = isDemoMode(sp.mode);
  const view = resolveView(sp.view);
  const q = parseQuery(sp);
  const family = Math.min(14, Math.max(1, parseInt(sp.family ?? "1", 10) || 1));
  // Sample switches are honoured only in development/test builds (lib/sample.ts); production Live never uses them.
  const sample = demo ? { on: false } : sampleSettings();
  const sampleNow = sample.on ? sample.now : undefined;
  const now = demo ? DEMO_NOW : sampleNow ? new Date(sampleNow) : new Date();
  // Demo mode never calls loadTabs(), so it never reads the sheet credentials. Live errors never fall back to demo data.
  const { tabs, error, fetchedAt, cached } = demo ? { tabs: DEMO_TABS, error: null, fetchedAt: null, cached: false } : await loadTabs();
  let s: Insights | null = null;
  let c: Ctx | null = null;
  let renderError = error;
  if (tabs) {
    try {
      s = demo ? { ...analyze(tabs, now), demo: true } : analyze(tabs, now);
      c = buildCtx(tabs, s, now, demo, q, fetchedAt);
    } catch (e) {
      renderError = e instanceof Error ? e.message : "Could not read the data.";
    }
  }
  const h = (v: string, p?: Record<string, string>) => makeHref(v, demo, p);
  const famParam = view === "family" ? { family: String(family) } : {};
  const [title, sub] = HEAD[view];
  const badge: Partial<Record<ViewKey, string>> = c ? {
    decisions: String(c.recs.length), trades: String(c.trades.length), intelligence: String(c.news.length),
    operations: s && s.errors24.length ? String(s.errors24.length) : "",
  } : {};
  return (
    <div className="app">
      <a className="skip" href="#content">Skip to content</a>
      {!demo && <AutoRefresh />}
      <nav className="side" aria-label="Sections">
        <a className="brand" href={h("overview")}>
          <span className="logo" aria-hidden>A</span>
          <span><b>Anchorline Capital</b><small>{demo ? "Demo mode" : "Paper-trading pilot"}</small></span>
        </a>
        <ul>
          {NAV.map((n) => (
            <li key={n.view}>
              <a href={h(n.view)} className={n.view === view ? "active" : ""} aria-current={n.view === view ? "page" : undefined}>
                <span>{n.label}<small>{n.hint}</small></span>
                {badge[n.view] ? <i className={n.view === "operations" ? "bad" : ""}>{badge[n.view]}</i> : null}
              </a>
            </li>
          ))}
        </ul>
        <div className="side-foot">
          <a href={h("full")} className={view === "full" ? "active" : ""}>Full report</a>
          {demo ? <a href={makeHref(view, false, famParam)}>Back to Live</a> : <a href={makeHref(view, true, famParam)}>View the demo</a>}
        </div>
      </nav>
      <div className="main">
        {demo && (
          <div className="demo-banner" role="status">
            <b>DEMO MODE · SAMPLE DATA</b>
            <span>Fictional, hypothetical scenarios with simulated orders. Not real news, not real trades, not actual or expected performance, not investment advice.</span>
            <a href={makeHref(view, false, famParam)}>Back to Live</a>
          </div>
        )}
        {sample.on && <div className="sample">SAMPLE DATA for layout testing only. Not real portfolio performance.</div>}
        <header className="topbar">
          <div className="chips">
            {demo ? <span className="chip c-demo">Demo · fictional</span> : <span className="chip c-info">Paper trading</span>}
            {!demo && s && s.dryRun !== null && <span className={`chip c-${s.dryRun ? "warn" : "ok"}`}>{s.dryRun ? "Dry run: no orders" : "Orders enabled"}</span>}
            {demo ? <span className="chip c-demo">Simulated orders</span> : s ? <span className={`chip c-${STATE_CHIP[s.state][1]}`}>{STATE_CHIP[s.state][0]}</span> : <span className="chip c-bad">Data unavailable</span>}
          </div>
          <p className="asof">
            {demo ? `Fictional demo clock ${ist(now.toISOString())}` : fetchedAt ? `Sheet read ${ist(new Date(fetchedAt).toISOString())}${cached ? " (served from the 30 s cache)" : ""}` : `Rendered ${ist(now.toISOString())}`}
            {s?.lastSnap ? ` · last snapshot ${ist(s.lastSnap.ts)} (${ago(s.lastSnap.ts, now)})` : ""}
            {!demo && s?.lastRun?.run_id ? <> · worker run <code data-testid="worker-run-id">{s.lastRun.run_id}</code> ({ist(s.lastRun.ts)})</> : null} · trading dates in ET, times in IST
          </p>
        </header>
        {renderError && (
          <div className="note n-bad" role="alert">
            <b>Data unavailable.</b> {renderError} Nothing below is shown as a result; this page retries automatically and on every refresh.
          </div>
        )}
        <PageHead title={title} sub={sub} />
        <main id="content" tabIndex={-1}>
          {s && c ? (
            view === "overview" ? <Overview c={c} />
            : view === "intelligence" ? <Intelligence c={c} />
            : view === "decisions" ? <Decisions c={c} />
            : view === "trades" ? <Trades c={c} />
            : view === "risk" ? <Risk c={c} />
            : view === "performance" ? <Performance c={c} />
            : view === "operations" ? <Operations c={c} />
            : view === "family" ? <Family s={s} family={family} now={now} />
            : <Full s={s} now={now} />
          ) : <p className="empty">No data to show yet.</p>}
        </main>
        <footer>{demo ? "DEMO MODE: all content is fictional and illustrative, generated by hand, never read from or written to any sheet or broker. It is not actual or expected performance and not investment advice." : "Paper-trading pilot. Figures come from the Anchorline pilot sheet written by the trading worker. Nothing here is investment advice."}</footer>
      </div>
    </div>
  );
}
