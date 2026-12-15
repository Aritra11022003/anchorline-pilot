import { money, pct } from "../../lib/compute";
import type { Ctx } from "../../lib/ctx";
import { executionOf, filterTrades, guardrailEvidence, sortRows, type TradeRec } from "../../lib/derive";
import { keep, makeHref } from "../../lib/query";
import { Chip, DataTable, Drawer, Empty, Field, FilterBar, Panel, Trace, arrow, cls, sign, type Col, type Step } from "../ui";

const uniq = (xs: string[]) => [...new Set(xs.filter(Boolean))].sort();
const exitText = (t: TradeRec) => (t.exitReason ?? "").replace(/_/g, " ");
const pnlOf = (t: TradeRec) => (t.status === "closed" ? t.pnl : t.unrealised);

export function Trades({ c }: { c: Ctx }) {
  const { q, demo } = c;
  const filtered = filterTrades(c.trades, q);
  const rows = sortRows(filtered, q, {
    entry: (t) => t.entryDate, symbol: (t) => t.symbol, pnl: (t) => pnlOf(t) ?? 0, value: (t) => t.marketValue ?? t.notional, hold: (t) => t.holdDays,
  }, "entry");
  const sel = q.t ? c.trades.find((t) => t.id === q.t) : undefined;
  const tabHref = (tab: string) => makeHref("trades", demo, { ...keep(q), tab: tab === "all" ? "" : tab, d: "", t: "" });
  const cols: Col<TradeRec>[] = [
    { key: "symbol", label: "Symbol", sort: (t) => t.symbol, render: (t) => <b>{t.symbol}</b> },
    { key: "status", label: "Status", render: (t) => <>{t.status === "open" ? <Chip tone="info">Open</Chip> : <Chip tone="idle">Closed</Chip>}{demo && <> <Chip tone="demo">Simulated trade</Chip></>}</> },
    { key: "entry", label: "Entry (ET)", sort: (t) => t.entryDate, render: (t) => t.entryDate },
    { key: "qty", label: "Qty", right: true, render: (t) => t.qty },
    { key: "px", label: "Entry price", right: true, render: (t) => money(t.entryPrice) },
    { key: "exit", label: "Exit", render: (t) => (t.status === "open" ? "open" : t.exitPrice !== undefined ? `${money(t.exitPrice)} (${exitText(t)})` : exitText(t) || "closed") },
    { key: "value", label: "Position value", sort: (t) => t.marketValue ?? t.notional, right: true, render: (t) => (t.status === "open" ? (t.marketValue ? money(t.marketValue) : "awaiting snapshot") : money(t.notional)) },
    { key: "pnl", label: "P&L", sort: (t) => pnlOf(t) ?? 0, right: true, render: (t) => {
      const v = pnlOf(t);
      return v === undefined ? "-" : <span className={cls(v)}>{arrow(v)} {sign(v)}{money(v)}{t.status === "open" ? " unrealised" : ""}</span>;
    } },
    { key: "hold", label: "Held", sort: (t) => t.holdDays, right: true, render: (t) => `${t.holdDays} d` },
  ];
  const closedSum = filtered.filter((t) => t.status === "closed" && t.pnl !== undefined).reduce((a, t) => a + t.pnl!, 0);
  const openSum = filtered.filter((t) => t.status === "open").reduce((a, t) => a + (t.unrealised ?? 0), 0);
  const closeHref = makeHref("trades", demo, keep(q));
  return (
    <>
      <div className="tabs2" role="tablist" aria-label="Trade status">
        {(["all", "open", "closed"] as const).map((t) => (
          <a key={t} href={tabHref(t)} className={q.tab === t ? "active" : ""} aria-current={q.tab === t ? "page" : undefined}>
            {t === "all" ? "All" : t === "open" ? "Open" : "Closed"} <small>{t === "all" ? c.trades.length : c.trades.filter((x) => x.status === t).length}</small>
          </a>
        ))}
      </div>
      <FilterBar view="trades" demo={demo} q={q} symbols={uniq(c.trades.map((t) => t.symbol))} sources={uniq(c.trades.map((t) => t.source))} />
      <Panel title="Trade book" sub={`${rows.length} of ${c.trades.length} trades · realised ${sign(closedSum)}${money(closedSum)} · unrealised ${sign(openSum)}${money(openSum)}`}>
        {rows.length ? (
          <DataTable cols={cols} rows={rows} rowKey={(t) => t.id} view="trades" demo={demo} q={q} caption="Trade book" rowHref={(t) => makeHref("trades", demo, keep(q, { t: t.id }))} selected={sel?.id} />
        ) : c.trades.length ? (
          <Empty title="No trade matches these filters." links={[{ href: makeHref("trades", demo), label: "Clear filters" }]}>Switch the status tab or widen the date range.</Empty>
        ) : (
          <Empty title="No trades yet." links={[{ href: makeHref("decisions", demo), label: "See the decisions that could lead to trades" }, ...(demo ? [] : [{ href: makeHref("trades", true), label: "Explore the demo" }])]}>
            A trade appears here when a model buy passes every hard guardrail and the paper order fills. This is a read-only view: there are no trading controls.
          </Empty>
        )}
      </Panel>
      {sel && <TradeDrawer c={c} t={sel} closeHref={closeHref} />}
    </>
  );
}

function TradeDrawer({ c, t, closeHref }: { c: Ctx; t: TradeRec; closeHref: string }) {
  const h = (v: string, p?: Record<string, string>) => makeHref(v, c.demo, p);
  const rec = t.decisionId ? c.recs.find((r) => r.id === t.decisionId) : undefined;
  const steps: Step[] = [
    { label: "News evidence", state: t.url ? "done" : "none", text: t.url ? `${t.host} via ${t.source || "unknown source"}` : "No link recorded", href: t.url ? h("intelligence", { q: t.symbol }) : undefined },
    { label: "Model decision", state: rec ? "done" : "none", text: rec ? `${rec.action.toUpperCase()} at ${rec.confidence !== null ? Math.round(rec.confidence * 100) : "?"}% confidence` : "Decision row not found for this trade", href: rec ? h("decisions", { d: rec.id }) : undefined },
    { label: "Guardrails", state: guardrailEvidence(rec).state, text: guardrailEvidence(rec).text, href: rec ? h("decisions", { d: rec.id }) : undefined },
    { label: c.demo ? "Simulated order" : "Paper order", state: "done", text: c.demo ? "Simulated, fictional order (no broker)" : "Filled on the Alpaca paper account" },
    { label: "Trade", state: "done", text: `${t.status === "open" ? "Open" : "Closed"} since ${t.entryDate} ET` },
  ];
  const v = pnlOf(t);
  const ex = executionOf("executed", t.notional);
  return (
    <Drawer title={`${t.symbol} trade`} sub={`${t.qty} @ ${money(t.entryPrice)} · entered ${t.entryDate} ET`} closeHref={closeHref}>
      <p className="stage-row">{t.status === "open" ? <Chip tone="info">Open</Chip> : <Chip tone="idle">Closed: {exitText(t) || "closed"}</Chip>}{c.demo && <Chip tone="demo">Simulated trade</Chip>}</p>
      <h3>Traceability</h3>
      <Trace steps={steps} />
      <h3>Position</h3>
      <dl className="kv">
        <Field k="Quantity">{t.qty}</Field>
        <Field k="Entry price">{money(t.entryPrice)}</Field>
        <Field k="Estimated order amount">Not recorded</Field>
        <Field k={c.demo ? "Simulated fill amount" : "Actual fill amount"}>{money(t.notional)} {ex.overLimit && <Chip tone="warn">Fill above $5,000</Chip>}</Field>
        {t.status === "open" ? (
          <>
            <Field k="Market value">{t.marketValue ? money(t.marketValue) : "Awaiting the next snapshot"}</Field>
            <Field k="Unrealised P&L">{v === undefined ? "-" : <span className={cls(v)}>{sign(v)}{money(v)}{t.unrealisedPct !== undefined ? ` (${sign(t.unrealisedPct)}${pct(t.unrealisedPct)})` : ""}</span>}</Field>
          </>
        ) : t.noPnl ? (
          <Field k="Result">Closed without P&amp;L: the position was missing at the broker.</Field>
        ) : (
          <>
            <Field k="Exit">{t.exitPrice !== undefined ? money(t.exitPrice) : "-"} on {t.exitDate} ET ({exitText(t)})</Field>
            <Field k="Realised P&L"><span className={cls(t.pnl ?? 0)}>{sign(t.pnl ?? 0)}{money(t.pnl ?? 0)} ({sign(t.pnlPct ?? 0)}{pct(t.pnlPct ?? 0)})</span></Field>
          </>
        )}
        <Field k="Holding period">{t.holdDays} trading day(s){t.status === "open" ? " so far (exits on the 3rd)" : ""}</Field>
        <Field k="Confidence">{t.confidence !== null ? `${Math.round(t.confidence * 100)}%` : "-"}</Field>
        <Field k="Source">{t.source || "unknown"}{t.trust !== null ? ` (trust ${t.trust.toFixed(2)})` : ""}</Field>
        <Field k="Evidence">{t.url ? <a href={t.url} target="_blank" rel="noreferrer">{c.demo ? "Illustrative link, no real filing" : t.host}</a> : "No link recorded"}</Field>
      </dl>
      <p className={ex.overLimit ? "why warn-t" : "fine"}>{ex.note}</p>
      <h3>Rationale</h3>
      <p className="why">{t.reason || "No reason recorded."}</p>
    </Drawer>
  );
}
