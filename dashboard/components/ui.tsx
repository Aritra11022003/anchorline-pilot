// Server-rendered UI primitives for the redesign. No client JavaScript: sorting, filtering and detail panels are plain links and GET forms.
import type { ReactNode } from "react";
import { EscapeCloses } from "./Client";
import type { CheckState, GuardCheck, Stage } from "../lib/derive";
import { makeHref, type Query } from "../lib/query";

export const sign = (v: number) => (v > 0 ? "+" : "");
export const cls = (v: number) => (v > 0 ? "pos" : v < 0 ? "neg" : "");
export const arrow = (v: number) => (v > 0 ? "▲" : v < 0 ? "▼" : "–");

export function Chip({ tone = "idle", children }: { tone?: string; children: ReactNode }) {
  return <span className={`chip c-${tone}`}>{children}</span>;
}

export function Panel({ title, sub, children, id, action }: { title: string; sub?: string; children: ReactNode; id?: string; action?: ReactNode }) {
  return (
    <section className="card" id={id}>
      <div className="card-h"><h2>{title}</h2>{sub && <span>{sub}</span>}{action}</div>
      {children}
    </section>
  );
}

export function Empty({ title, children, links }: { title?: string; children: ReactNode; links?: { href: string; label: string }[] }) {
  return (
    <div className="empty-state">
      {title && <b>{title}</b>}
      <p>{children}</p>
      {links && <p className="empty-links">{links.map((l) => <a key={l.href + l.label} href={l.href}>{l.label}</a>)}</p>}
    </div>
  );
}

/** A KPI tile that links to the section holding the detail. */
export function Kpi({ href, label, value, sub, tone }: { href: string; label: string; value: ReactNode; sub?: ReactNode; tone?: string }) {
  return (
    <a className="kpi-link" href={href}>
      <span className="eyebrow">{label}</span>
      <b className={`kpi-v ${tone ?? ""}`}>{value}</b>
      {sub && <small>{sub}</small>}
    </a>
  );
}

export function PageHead({ title, sub, children }: { title: string; sub: string; children?: ReactNode }) {
  return (
    <div className="page-head">
      <div><h1 className="page-title">{title}</h1><p>{sub}</p></div>
      {children}
    </div>
  );
}

/* ------------------------------------------------------------------- table */

export type Col<T> = { key: string; label: string; sort?: (r: T) => number | string; right?: boolean; render: (r: T) => ReactNode };

export function DataTable<T>({ cols, rows, rowKey, view, demo, q, extra, rowHref, caption, selected }: {
  cols: Col<T>[]; rows: T[]; rowKey: (r: T) => string; view: string; demo: boolean; q: Query; extra?: Record<string, string | undefined>;
  rowHref?: (r: T) => string; caption: string; selected?: string;
}) {
  const base = { q: q.q, symbol: q.symbol, source: q.source, outcome: q.outcome === "all" ? "" : q.outcome, from: q.from, to: q.to, tab: q.tab === "all" ? "" : q.tab, ...extra };
  return (
    <div className="scroll">
      <table className="dt">
        <caption className="sr">{caption}</caption>
        <thead>
          <tr>
            {cols.map((c) => {
              const active = c.sort && q.sort === c.key;
              const dir = active && q.dir === "desc" ? "asc" : "desc";
              return (
                <th key={c.key} className={c.right ? "r" : ""} aria-sort={active ? (q.dir === "asc" ? "ascending" : "descending") : undefined}>
                  {c.sort ? <a href={makeHref(view, demo, { ...base, sort: c.key, dir })}>{c.label}{active ? (q.dir === "asc" ? " ▲" : " ▼") : ""}</a> : c.label}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={rowKey(r)} className={selected && selected === rowKey(r) ? "sel" : ""}>
              {cols.map((c, i) => (
                <td key={c.key} className={c.right ? "r" : ""}>{i === 0 && rowHref ? <a className="rowlink" href={rowHref(r)}>{c.render(r)}</a> : c.render(r)}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/* ----------------------------------------------------------------- filters */

export function FilterBar({ view, demo, q, symbols, sources, showOutcome, showTab, showDates = true }: {
  view: string; demo: boolean; q: Query; symbols: string[]; sources: string[]; showOutcome?: boolean; showTab?: boolean; showDates?: boolean;
}) {
  const active = !!(q.q || q.symbol || q.source || q.from || q.to || q.outcome !== "all" || q.tab !== "all");
  return (
    <form method="get" className="filters" role="search" aria-label="Filters">
      <input type="hidden" name="view" value={view} />
      {demo && <input type="hidden" name="mode" value="demo" />}
      {q.sort && <input type="hidden" name="sort" value={q.sort} />}
      {q.sort && <input type="hidden" name="dir" value={q.dir} />}
      <label className="f-grow">Search<input type="search" name="q" defaultValue={q.q} placeholder="Symbol, source, reason…" maxLength={80} /></label>
      <label>Symbol<select name="symbol" defaultValue={q.symbol}><option value="">All</option>{symbols.map((s) => <option key={s}>{s}</option>)}</select></label>
      <label>Source<select name="source" defaultValue={q.source}><option value="">All</option>{sources.map((s) => <option key={s}>{s}</option>)}</select></label>
      {showOutcome && (
        <label>Outcome
          <select name="outcome" defaultValue={q.outcome}>
            <option value="all">All</option><option value="executed">Order placed</option><option value="dry">Dry run</option><option value="rejected">Rejected</option><option value="notbuy">No action</option>
          </select>
        </label>
      )}
      {showTab && (
        <label>Status<select name="tab" defaultValue={q.tab}><option value="all">All</option><option value="open">Open</option><option value="closed">Closed</option></select></label>
      )}
      {showDates && <label>From (ET)<input type="date" name="from" defaultValue={q.from} /></label>}
      {showDates && <label>To (ET)<input type="date" name="to" defaultValue={q.to} /></label>}
      <button type="submit">Apply</button>
      {active && <a className="clear" href={makeHref(view, demo, {})}>Clear filters</a>}
    </form>
  );
}

/* ----------------------------------------------------------------- drawer */

export function Drawer({ title, sub, closeHref, children }: { title: string; sub?: string; closeHref: string; children: ReactNode }) {
  return (
    <>
      <a className="scrim" href={closeHref} aria-label="Close detail panel" />
      <aside className="drawer" role="dialog" aria-modal="false" aria-label={title}>
        <EscapeCloses href={closeHref} />
        <header>
          <div><h2>{title}</h2>{sub && <p>{sub}</p>}</div>
          <a className="x" href={closeHref} aria-label="Close">Close ✕</a>
        </header>
        <div className="drawer-body">{children}</div>
      </aside>
    </>
  );
}

const CHECK_LABEL: Record<CheckState, [string, string]> = { pass: ["Passed", "ok"], fail: ["Failed", "bad"], unknown: ["Not recorded", "idle"], na: ["Not needed", "idle"] };

export function Checklist({ checks }: { checks: GuardCheck[] }) {
  return (
    <ul className="checks">
      {checks.map((c) => (
        <li key={c.id}><Chip tone={CHECK_LABEL[c.state][1]}>{CHECK_LABEL[c.state][0]}</Chip><div><b>{c.label}</b><small>{c.detail}</small></div></li>
      ))}
    </ul>
  );
}

export type Step = { label: string; state: "done" | "stop" | "none"; text: string; href?: string };

/** Decision → news → guardrail → order → trade traceability. Each step says what the sheet recorded. */
export function Trace({ steps }: { steps: Step[] }) {
  return (
    <ol className="trace">
      {steps.map((s, i) => (
        <li key={s.label} className={`st-${s.state}`}>
          <span className="dot-n">{i + 1}</span>
          <div><b>{s.label}</b><small>{s.href ? <a href={s.href}>{s.text}</a> : s.text}</small></div>
        </li>
      ))}
    </ol>
  );
}

export function StageChip({ stage }: { stage: Stage }) {
  return <Chip tone={stage.tone}>{stage.label}</Chip>;
}

export function Field({ k, children }: { k: string; children: ReactNode }) {
  return <><dt>{k}</dt><dd>{children}</dd></>;
}
