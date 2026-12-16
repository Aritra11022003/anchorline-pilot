import type { Ctx } from "../../lib/ctx";
import { opsStateText, type OpsState } from "../../lib/derive";
import { ago, ist } from "../../lib/format";
import { Chip, Empty, Panel } from "../ui";

const TONE: Record<OpsState, string> = { evidence: "ok", nofail: "info", failed: "bad", unknown: "idle" };

export function Operations({ c }: { c: Ctx }) {
  const { s, now, demo } = c;
  const errors = s.timeline.filter((e) => e.level === "error" || e.level === "warn");
  return (
    <>
      <div className="note n-idle">
        <b>How to read this page.</b> The dashboard only sees what the worker wrote to the sheet. “Evidence recorded” means a row proves it happened. “No failure logged” means nothing went wrong that the worker noticed, which is weaker. “Unknown / not recorded” means the sheet cannot answer. A loaded dashboard is not proof the worker ran.
        {demo && <> <b>Demo mode: these statuses describe the fictional dataset.</b></>}
      </div>
      <div className="kpis">
        <div className="kpi-box"><span className="eyebrow">Last worker run</span><b className="kpi-v">{s.lastRun ? ist(s.lastRun.ts) : "none logged"}</b><small>{s.lastRun ? ago(s.lastRun.ts, now) : "no run row in the sheet"}</small>{!demo && s.lastRun?.run_id && <small>Worker run ID <code>{s.lastRun.run_id}</code>. The GitHub Actions run number is not recorded by the worker, so it is not shown here.</small>}</div>
        <div className="kpi-box"><span className="eyebrow">Last snapshot</span><b className="kpi-v">{s.lastSnap ? ist(s.lastSnap.ts) : "none"}</b><small>{s.lastSnap ? ago(s.lastSnap.ts, now) : "no account snapshot yet"}</small></div>
        <div className="kpi-box"><span className="eyebrow">Data state</span><b className="kpi-v">{demo ? "Demo data" : { live: "Live", stale: "Stale", market_closed: "Market closed", no_run: "No run yet" }[s.state]}</b><small>stale after 75 minutes during US hours</small></div>
        <div className="kpi-box"><span className="eyebrow">Errors, last 24 h</span><b className={`kpi-v ${s.errors24.length ? "neg" : ""}`}>{s.errors24.length}</b><small>{s.errors24.length ? "see the log below" : "none logged"}</small></div>
        <div className="kpi-box"><span className="eyebrow">Mode</span><b className="kpi-v">{demo ? "Simulated" : s.dryRun === null ? "Unknown" : s.dryRun ? "Dry run" : "Paper orders"}</b><small>{demo ? "no broker, no real orders" : "from the last run row"}</small></div>
        <div className="kpi-box"><span className="eyebrow">Gemini cost</span><b className="kpi-v">${s.totalCost.toFixed(4)}</b><small>{s.tokensIn.toLocaleString()} in / {s.tokensOut.toLocaleString()} out tokens</small></div>
      </div>
      <Panel title="Component status" sub="verified from recorded rows only">
        <ul className="ops">
          {c.ops.map((o) => (
            <li key={o.key}>
              <div><b>{o.label}</b><Chip tone={TONE[o.state]}>{opsStateText(o.state)}</Chip></div>
              <p>{o.summary}</p>
              <small>{o.detail}</small>
            </li>
          ))}
        </ul>
      </Panel>
      <div className="grid2">
        <Panel title="Recent errors and warnings">
          {errors.length ? <ul className="tl">{errors.slice(0, 10).map((e, i) => <li key={`${e.ts}-${i}`} className={`lv-${e.level}`}><time>{ist(e.ts)}</time><span>{e.text}</span></li>)}</ul> : <Empty>No errors or warnings are logged.</Empty>}
        </Panel>
        <Panel title="Recent system events" sub="newest first, IST">
          {s.timeline.length ? <ul className="tl">{s.timeline.slice(0, 12).map((e, i) => <li key={`${e.ts}-${i}`} className={`lv-${e.level}`}><time>{ist(e.ts)}</time><span>{e.text}</span></li>)}</ul> : <Empty>No activity is logged yet.</Empty>}
        </Panel>
      </div>
      <Panel title="Daily Gemini cost" sub="tokens × configured price; free tier logs $0">
        {s.dailyCost.length ? (
          <div className="scroll"><table className="dt"><thead><tr><th>Day (ET)</th><th className="r">Cost (USD)</th></tr></thead><tbody>{s.dailyCost.map((d) => <tr key={d.date}><td>{d.date}</td><td className="r">${d.cost.toFixed(4)}</td></tr>)}</tbody></table></div>
        ) : <Empty>No cost rows yet.</Empty>}
      </Panel>
    </>
  );
}
