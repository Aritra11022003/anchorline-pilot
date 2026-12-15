import { FAMILIES, START_VALUE, TARGET_TRADES, etToday, money, num, pct, summarize, type TradeGroup } from "../lib/compute";

type S = ReturnType<typeof summarize>;

function Stat({ label, value, tone }: { label: string; value: string; tone?: "pos" | "neg" }) {
  return (
    <div className="stat">
      <div className="label">{label}</div>
      <div className={`value ${tone ?? ""}`}>{value}</div>
    </div>
  );
}

const tone = (v: number) => (v > 0 ? "pos" : v < 0 ? "neg" : undefined);

function QuietToday({ s }: { s: S }) {
  const today = etToday();
  const q = s.quiet.find((x) => x.date === today);
  if (!q) return null;
  return <p className="note">No trades today, reason: {q.reason}</p>;
}

function Target({ s }: { s: S }) {
  const done = s.completed.length;
  return (
    <div className="card">
      <div className="label">
        Trades against the {TARGET_TRADES}-trade target: {done} completed, {s.opened} opened
      </div>
      <div className="bar"><div style={{ width: `${Math.min(100, (done / TARGET_TRADES) * 100)}%` }} /></div>
    </div>
  );
}

function OpenTable({ s }: { s: S }) {
  if (!s.positions.length) return <p className="empty">No open positions.</p>;
  return (
    <table>
      <thead><tr><th>Symbol</th><th>Qty</th><th>Market value</th><th>Unrealised P&amp;L</th></tr></thead>
      <tbody>
        {s.positions.map((p) => (
          <tr key={p.symbol}>
            <td>{p.symbol}</td><td>{p.qty}</td><td>{money(num(p.market_value))}</td>
            <td className={tone(num(p.unrealized_pl))}>{money(num(p.unrealized_pl))}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function Summary({ s }: { s: S }) {
  return (
    <>
      <div className="stats">
        <Stat label="Portfolio value" value={money(s.equity)} />
        <Stat label={`P&L vs ${money(START_VALUE)}`} value={`${money(s.pnl)} (${pct(s.pnl / START_VALUE)})`} tone={tone(s.pnl)} />
        <Stat label="Open positions" value={String(s.open.length)} />
        <Stat label="Completed trades" value={`${s.completed.length} / ${TARGET_TRADES}`} />
      </div>
      <QuietToday s={s} />
      <Target s={s} />
      <h2>Open positions</h2>
      <OpenTable s={s} />
    </>
  );
}

function TradeRows({ groups, divisor = 1 }: { groups: TradeGroup[]; divisor?: number }) {
  return (
    <>
      {groups.map((g) => {
        const b = g.buy ?? g.sell!;
        const sold = g.sell && g.sell.exit_reason !== "missing_at_broker" ? g.sell : undefined;
        return (
          <tr key={g.id}>
            <td>{b.date_et}</td>
            <td>{g.symbol}</td>
            <td>{g.buy ? `${g.buy.qty} @ ${money(num(g.buy.price))}` : ""}</td>
            <td>{sold ? `${money(num(sold.price))} (${sold.exit_reason})` : g.sell ? "closed" : "open"}</td>
            <td className={sold ? tone(num(sold.pnl)) : undefined}>{sold ? money(num(sold.pnl) / divisor) : "-"}</td>
            <td className="reason">{g.buy?.reason}</td>
            <td>{g.buy?.news_url ? <a href={g.buy.news_url} target="_blank" rel="noreferrer">news</a> : "-"}</td>
          </tr>
        );
      })}
    </>
  );
}

const TradeHead = ({ pnlLabel }: { pnlLabel: string }) => (
  <thead><tr><th>Date (ET)</th><th>Symbol</th><th>Entry</th><th>Exit</th><th>{pnlLabel}</th><th>Reason</th><th>Link</th></tr></thead>
);

export function Full({ s }: { s: S }) {
  return (
    <>
      <div className="stats">
        <Stat label="Portfolio value" value={money(s.equity)} />
        <Stat label="P&L" value={money(s.pnl)} tone={tone(s.pnl)} />
        <Stat label="Cash" value={money(s.cash)} />
        <Stat label="Completed trades" value={`${s.completed.length} / ${TARGET_TRADES}`} />
      </div>
      <QuietToday s={s} />
      <h2>Every trade</h2>
      {s.all.length ? (
        <table><TradeHead pnlLabel="Realised P&L" /><tbody><TradeRows groups={s.all} /></tbody></table>
      ) : (
        <p className="empty">No trades yet.</p>
      )}
      <h2>Open positions</h2>
      <OpenTable s={s} />
      <h2>Daily cost of running the system</h2>
      {s.dailyCost.length ? (
        <table>
          <thead><tr><th>Day (ET)</th><th>Cost (USD)</th></tr></thead>
          <tbody>{s.dailyCost.map((d) => <tr key={d.date}><td>{d.date}</td><td>${d.cost.toFixed(4)}</td></tr>)}</tbody>
        </table>
      ) : (
        <p className="empty">No cost rows yet (free-tier usage logs $0).</p>
      )}
      <h2>Quiet days</h2>
      {s.quiet.length ? (
        <ul>{s.quiet.map((q) => <li key={q.date}><b>{q.date}</b>: no trades, reason: {q.reason}</li>)}</ul>
      ) : (
        <p className="empty">None recorded.</p>
      )}
    </>
  );
}

export function Family({ s, family }: { s: S; family: number }) {
  const share = s.equity / FAMILIES;
  const pnl = s.pnl / FAMILIES;
  return (
    <>
      <form method="get" className="picker">
        <input type="hidden" name="view" value="family" />
        <label>
          Family{" "}
          <select name="family" defaultValue={String(family)}>
            {Array.from({ length: FAMILIES }, (_, i) => i + 1).map((n) => <option key={n} value={n}>Family {n}</option>)}
          </select>
        </label>
        <button type="submit">Show</button>
      </form>
      <div className="stats">
        <Stat label={`Family ${family} share of portfolio (1/${FAMILIES})`} value={money(share)} />
        <Stat label="Share of P&L" value={money(pnl)} tone={tone(pnl)} />
        <Stat label="Realised P&L" value={money(s.realised / FAMILIES)} tone={tone(s.realised)} />
        <Stat label="Open positions" value={String(s.open.length)} />
      </div>
      <QuietToday s={s} />
      <p className="note">Every trade is shared equally across the {FAMILIES} families, so each family&apos;s P&amp;L is the trade P&amp;L divided by {FAMILIES}.</p>
      <h2>Trades in your share</h2>
      {s.all.length ? (
        <table><TradeHead pnlLabel="Your realised P&L" /><tbody><TradeRows groups={s.all} divisor={FAMILIES} /></tbody></table>
      ) : (
        <p className="empty">No trades yet.</p>
      )}
    </>
  );
}
