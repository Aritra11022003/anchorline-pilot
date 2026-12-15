import { money } from "../../lib/compute";
import type { Ctx } from "../../lib/ctx";
import { NOT_RECORDED, filterNews, filterRecs, sortRows, type NewsItem, type Rec } from "../../lib/derive";
import { ist } from "../../lib/format";
import { keep, makeHref } from "../../lib/query";
import { Chip, Checklist, DataTable, Drawer, Empty, Field, FilterBar, Panel, StageChip, Trace, type Col, type Step } from "../ui";

const uniq = (xs: string[]) => [...new Set(xs.filter(Boolean))].sort();

/** The traceability chain for one decision: news, model decision, guardrails, order, trade. */
export function traceFor(c: Ctx, r: Rec): Step[] {
  const h = (v: string, p?: Record<string, string>) => makeHref(v, c.demo, p);
  const trade = r.tradeId ? c.trades.find((t) => t.id === r.tradeId) : undefined;
  const placed = r.kind === "executed";
  return [
    { label: "News evidence", state: r.url ? "done" : "none", text: r.url ? `${r.host || "link"} via ${r.source || "unknown source"}` : "No link recorded", href: r.url ? h("intelligence", { q: r.symbol }) : undefined },
    { label: "Model decision", state: "done", text: `${r.action.toUpperCase()}${r.confidence !== null ? ` at ${Math.round(r.confidence * 100)}% confidence` : ""}` },
    { label: "Guardrails", state: r.kind === "notbuy" ? "none" : r.kind === "blocked" || r.kind === "lowconf" ? "stop" : "done",
      text: r.kind === "notbuy" ? "Not needed: no buy proposed" : r.kind === "blocked" || r.kind === "lowconf" ? `Stopped: ${r.verdict}` : "Pre-trade guardrails approved (the fill is checked separately)" },
    { label: placed ? (c.demo ? "Simulated order" : "Paper order") : "Order", state: placed || r.kind === "dry" ? "done" : r.kind === "notbuy" ? "none" : "stop",
      text: placed ? (c.demo ? "Simulated, fictional order (no broker)" : "Placed on the Alpaca paper account") : r.kind === "dry" ? "Dry run: no order was sent" : r.kind === "notbuy" ? "No order" : "No order was placed" },
    { label: "Trade", state: trade ? "done" : "none", text: trade ? `${trade.symbol} ${trade.status === "open" ? "open" : "closed"} (id ${trade.id})` : placed ? `Trade ${r.tradeId ?? ""} not found in the Trades tab` : "No trade", href: trade ? h("trades", { t: trade.id }) : undefined },
  ];
}

function EvidenceFields({ url, host, source, trust, ts }: { url: string; host: string; source: string; trust: number | null; ts: string }) {
  return (
    <dl className="kv">
      <Field k="Source">{source || "unknown"}{trust !== null ? ` (trust ${trust.toFixed(2)})` : ""}</Field>
      <Field k="Evidence link">{url ? <a href={url} target="_blank" rel="noreferrer">{host}</a> : "No link recorded"}</Field>
      <Field k="Evaluated at">{ist(ts)}</Field>
      <Field k="Headline">{NOT_RECORDED}</Field>
      <Field k="Published at">{NOT_RECORDED}</Field>
      <Field k="Relevance, sentiment">{NOT_RECORDED}</Field>
    </dl>
  );
}

const usd = (n: number) => money(n);

/** Pre-trade approval and the actual fill are separate facts; the estimate is shown only if recorded (it never is). */
export function ExecutionBlock({ c, r }: { c: Ctx; r: Rec }) {
  const e = r.execution;
  return (
    <>
      <dl className="kv">
        <Field k="Pre-trade approval">{r.kind === "executed" || r.kind === "dry" ? "Approved by the worker" : "Not approved"}</Field>
        <Field k="Estimated order amount">{e.estimate !== null ? usd(e.estimate) : NOT_RECORDED}</Field>
        <Field k={c.demo ? "Simulated fill amount" : "Actual fill amount"}>
          {e.fillAmount !== null ? <>{usd(e.fillAmount)} {e.overLimit && <Chip tone="warn">Fill above $5,000</Chip>}</> : e.state === "dry" ? "No fill (dry run)" : e.state === "none" ? "No order, no fill" : "Unknown"}
        </Field>
        {e.overLimit && <Field k="Above the limit by">{usd(e.overBy)}</Field>}
      </dl>
      <p className={e.overLimit ? "why warn-t" : "fine"}>{e.note}</p>
    </>
  );
}

export function DecisionDrawer({ c, r, closeHref }: { c: Ctx; r: Rec; closeHref: string }) {
  return (
    <Drawer title={`${r.symbol} ${r.action.toUpperCase()}`} sub={`${ist(r.ts)} · trading date ${r.date} ET`} closeHref={closeHref}>
      <p className="stage-row"><StageChip stage={r.stage} />{c.demo && <Chip tone="demo">Hypothetical event</Chip>}</p>
      <h3>Traceability</h3>
      <Trace steps={traceFor(c, r)} />
      <h3>Rationale</h3>
      <p className="why">{r.reason || "No reason recorded."}</p>
      <h3>News evidence</h3>
      <EvidenceFields url={r.url} host={r.host} source={r.source} trust={r.trust} ts={r.ts} />
      <h3>Execution</h3>
      <ExecutionBlock c={c} r={r} />
      <h3>Guardrail evaluation (pre-trade)</h3>
      <Checklist checks={r.checks} />
      <p className="fine">Confidence threshold in force at that time: {r.threshold.toFixed(2)} (hard floor 0.60).</p>
      <h3>Recorded outcome</h3>
      <p className="mono">{r.outcome || "-"}</p>
    </Drawer>
  );
}

export function Decisions({ c }: { c: Ctx }) {
  const { q, demo } = c;
  const rows = sortRows(filterRecs(c.recs, q), q, {
    ts: (r) => r.ts, symbol: (r) => r.symbol, confidence: (r) => r.confidence ?? -1, stage: (r) => r.stage.label,
  }, "ts");
  const sel = q.d ? c.recs.find((r) => r.id === q.d) : undefined;
  const cols: Col<Rec>[] = [
    { key: "ts", label: "Time (IST)", sort: (r) => r.ts, render: (r) => ist(r.ts) },
    { key: "symbol", label: "Symbol", sort: (r) => r.symbol, render: (r) => <b>{r.symbol}</b> },
    { key: "action", label: "Action", render: (r) => <Chip tone={r.action === "buy" ? "ok" : "idle"}>{r.action.toUpperCase()}</Chip> },
    { key: "confidence", label: "Confidence", sort: (r) => r.confidence ?? -1, right: true, render: (r) => (r.confidence !== null ? `${Math.round(r.confidence * 100)}%` : "-") },
    { key: "stage", label: "Result", sort: (r) => r.stage.label, render: (r) => <StageChip stage={r.stage} /> },
    { key: "source", label: "Source", render: (r) => r.source || "-" },
    { key: "reason", label: "Rationale", render: (r) => <span className="clip">{r.reason}</span> },
  ];
  const closeHref = makeHref("decisions", demo, keep(q));
  return (
    <>
      <FilterBar view="decisions" demo={demo} q={q} symbols={uniq(c.recs.map((r) => r.symbol))} sources={uniq(c.recs.map((r) => r.source))} showOutcome />
      <Panel title="Decisions" sub={`${rows.length} of ${c.recs.length} evaluated items`}>
        {rows.length ? (
          <DataTable cols={cols} rows={rows} rowKey={(r) => r.id} view="decisions" demo={demo} q={q} caption="AI decisions"
            rowHref={(r) => makeHref("decisions", demo, keep(q, { d: r.id }))} selected={sel?.id} />
        ) : c.recs.length ? (
          <Empty title="No decision matches these filters." links={[{ href: makeHref("decisions", demo), label: "Clear filters" }]}>Widen the date range or clear the search.</Empty>
        ) : (
          <Empty title="No decisions recorded yet." links={[{ href: makeHref("overview", demo), label: "Back to overview" }, ...(demo ? [] : [{ href: makeHref("decisions", true), label: "Explore the demo" }])]}>
            Every news item the worker evaluates is written to the Decisions tab with the model’s action, confidence, reason and guardrail outcome. They appear here after the first market-hours run reaches Gemini.
          </Empty>
        )}
      </Panel>
      {sel && <DecisionDrawer c={c} r={sel} closeHref={closeHref} />}
    </>
  );
}

/* ------------------------------------------------------------ intelligence */

export function Intelligence({ c }: { c: Ctx }) {
  const { q, demo } = c;
  const rows = sortRows(filterNews(c.news, q), q, {
    last: (n) => n.lastSeen, symbol: (n) => n.symbol, times: (n) => n.times, source: (n) => n.source,
  }, "last");
  const sel = q.n ? c.news.find((n) => n.id === q.n) : undefined;
  const cols: Col<NewsItem>[] = [
    { key: "symbol", label: "Symbol", sort: (n) => n.symbol, render: (n) => <b>{n.symbol}</b> },
    { key: "source", label: "Source (trust)", sort: (n) => n.source, render: (n) => <>{n.source || "unknown"}{n.trust !== null ? <small className="dim"> trust {n.trust.toFixed(2)}</small> : null}</> },
    { key: "outcome", label: "Latest outcome", render: (n) => <StageChip stage={n.latest.stage} /> },
    { key: "first", label: "First seen (IST)", render: (n) => ist(n.firstSeen) },
    { key: "last", label: "Last evaluated (IST)", sort: (n) => n.lastSeen, render: (n) => ist(n.lastSeen) },
    { key: "times", label: "Times", sort: (n) => n.times, right: true, render: (n) => n.times },
    { key: "link", label: "Evidence", render: (n) => (n.url ? <a href={n.url} target="_blank" rel="noreferrer">{n.host || "link"} ↗</a> : "-") },
  ];
  const closeHref = makeHref("intelligence", demo, keep(q));
  return (
    <>
      <div className="note n-idle">
        <b>What the worker records about news.</b> For each fetched item the sheet holds the symbol, source, evidence link, when it was evaluated and what the model did with it. Headlines, publication times, relevance and sentiment are <b>{NOT_RECORDED.toLowerCase()}</b>, so they are never shown here.
      </div>
      <FilterBar view="intelligence" demo={demo} q={q} symbols={uniq(c.news.map((n) => n.symbol))} sources={uniq(c.news.map((n) => n.source))} />
      <Panel title="News and source feed" sub={`${rows.length} of ${c.news.length} items`}>
        {rows.length ? (
          <DataTable cols={cols} rows={rows} rowKey={(n) => n.id} view="intelligence" demo={demo} q={q} caption="News items" rowHref={(n) => makeHref("intelligence", demo, keep(q, { n: n.id }))} selected={sel?.id} />
        ) : c.news.length ? (
          <Empty title="No news item matches these filters." links={[{ href: makeHref("intelligence", demo), label: "Clear filters" }]}>Try another symbol or a wider date range.</Empty>
        ) : (
          <Empty title="No news items recorded yet." links={demo ? [] : [{ href: makeHref("intelligence", true), label: "Explore the demo" }]}>
            Items the worker fetches from SEC EDGAR and allow-listed sources are logged with the model’s verdict. The feed fills after the first market-hours run.
          </Empty>
        )}
      </Panel>
      {sel && (
        <Drawer title={`${sel.symbol}: news item`} sub={`first seen ${ist(sel.firstSeen)}`} closeHref={closeHref}>
          {demo && <p className="stage-row"><Chip tone="demo">Hypothetical event</Chip></p>}
          <h3>Evidence</h3>
          <EvidenceFields url={sel.url} host={sel.host} source={sel.source} trust={sel.trust} ts={sel.lastSeen} />
          <h3>Why it matters: how the system used it</h3>
          <p className="why">{sel.latest.reason || "No reason recorded."}</p>
          <h3>Evaluations ({sel.times})</h3>
          <ul className="evals">
            {sel.recs.map((r) => (
              <li key={r.id}><a href={makeHref("decisions", demo, { d: r.id })}>{ist(r.ts)}</a><Chip tone={r.action === "buy" ? "ok" : "idle"}>{r.action.toUpperCase()}</Chip><StageChip stage={r.stage} /><span>{r.confidence !== null ? `${Math.round(r.confidence * 100)}%` : ""}</span></li>
            ))}
          </ul>
          {sel.recs.some((r) => r.tradeId) && (
            <p className="fine">Linked trade: {sel.recs.filter((r) => r.tradeId).map((r) => <a key={r.id} href={makeHref("trades", demo, { t: r.tradeId })}>{r.tradeId}</a>)}</p>
          )}
          <p className="fine">Position value reference: a single buy is capped at {money(5000)}.</p>
        </Drawer>
      )}
    </>
  );
}
