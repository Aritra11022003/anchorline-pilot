// URL state for views, filters, sorting and selected items. Everything is validated; unknown values fall back to safe defaults.
export const PAGES = ["overview", "intelligence", "decisions", "trades", "risk", "performance", "operations", "family"] as const;
export type Page = (typeof PAGES)[number];
export type ViewKey = Page | "full";

/**
 * Legacy `summary` maps to Overview; `full` keeps its all-in-one page. `trade-book` is an alias of the canonical
 * `trades` route, so both render the same Trade Book and activate the same nav item. Unknown values fall back to Overview.
 */
export function resolveView(v?: string): ViewKey {
  if (v === "summary" || !v) return "overview";
  if (v === "trade-book") return "trades";
  if (v === "full") return "full";
  return (PAGES as readonly string[]).includes(v) ? (v as Page) : "overview";
}

const OUTCOMES = ["all", "executed", "dry", "rejected", "notbuy"] as const;
export type OutcomeFilter = (typeof OUTCOMES)[number];

export type Query = {
  q: string; symbol: string; source: string; outcome: OutcomeFilter; from: string; to: string;
  sort: string; dir: "asc" | "desc"; tab: "all" | "open" | "closed"; d: string; t: string; n: string;
};

const DATE = /^\d{4}-\d{2}-\d{2}$/;
const ID = /^[a-z0-9_-]{1,40}$/i;
const clean = (v: string | undefined, max: number) => (v ?? "").replace(/[\u0000-\u001f<>]/g, "").trim().slice(0, max);

export function parseQuery(sp: Record<string, string | undefined>): Query {
  const symbol = clean(sp.symbol, 8).toUpperCase();
  const outcome = OUTCOMES.find((o) => o === sp.outcome) ?? "all";
  return {
    q: clean(sp.q, 80),
    symbol: /^[A-Z.]{1,6}$/.test(symbol) ? symbol : "",
    source: /^[a-z0-9_.-]{1,48}$/i.test(sp.source ?? "") ? sp.source! : "",
    outcome,
    from: DATE.test(sp.from ?? "") ? sp.from! : "",
    to: DATE.test(sp.to ?? "") ? sp.to! : "",
    sort: /^[a-z]{1,16}$/.test(sp.sort ?? "") ? sp.sort! : "",
    dir: sp.dir === "asc" ? "asc" : "desc",
    tab: sp.tab === "open" || sp.tab === "closed" ? sp.tab : "all",
    d: ID.test(sp.d ?? "") ? sp.d! : "",
    t: ID.test(sp.t ?? "") ? sp.t! : "",
    n: ID.test(sp.n ?? "") ? sp.n! : "",
  };
}

/** Build a relative URL that keeps `mode=demo` on every navigation path. Empty values are dropped. */
export function makeHref(view: string, demo: boolean, params: Record<string, string | undefined> = {}): string {
  const u = new URLSearchParams();
  u.set("view", view);
  for (const [k, v] of Object.entries(params)) if (v) u.set(k, v);
  if (demo) u.set("mode", "demo");
  return `?${u.toString()}`;
}

/** Current filter/sort state as link params (selected item excluded unless given). */
export function keep(q: Query, extra: Record<string, string | undefined> = {}): Record<string, string | undefined> {
  return {
    q: q.q, symbol: q.symbol, source: q.source, outcome: q.outcome === "all" ? "" : q.outcome, from: q.from, to: q.to,
    sort: q.sort, dir: q.sort ? q.dir : "", tab: q.tab === "all" ? "" : q.tab, ...extra,
  };
}
