import { Card, ErrorBox, Kpi, Loading, PageHeader, Pill } from "../components/ui";
import { useDrivers } from "../lib/drivers";
import { formatInr } from "../lib/format";
import { EVENT_LABEL, useOpsFeed, useOpsMetrics, type OpsEvent } from "../lib/ops";

const pct = (x: number | null) => (x === null ? "–" : `${x}%`);
const secs = (x: number | null) => (x === null ? "–" : x < 60 ? `${Math.round(x)} s` : `${Math.floor(x / 60)} min ${Math.round(x % 60)} s`);

function detail(e: OpsEvent): string {
  const m = e.metadata;
  const bits: string[] = [];
  if (typeof m.order_code === "string") bits.push(m.order_code);
  if (typeof m.tool === "string") bits.push(m.tool);
  if (typeof m.amount_paise === "number") bits.push(formatInr(m.amount_paise));
  if (typeof m.kind === "string") bits.push(m.kind.replace(/_/g, " "));
  if (m.changed && typeof m.changed === "object") bits.push("changed: " + Object.keys(m.changed).join(", "));
  if (e.type === "first_reply") bits.push(m.measured ? "measured (real Gemini)" : "simulated – not measured");
  if (typeof m.code === "string" && m.code) bits.push(m.code);
  return bits.join(" · ");
}

/** Live operations: the ten numbers (computed on the server) and the event timeline (gap-free WebSocket). */
export function Metrics() {
  const feed = useOpsFeed();
  const { metrics: m, error, reload } = useOpsMetrics(feed.events[0]?.seq ?? 0);
  const { names } = useDrivers();

  if (error && !m) return <ErrorBox message={error} onRetry={reload} />;
  if (!m) return <Loading />;
  const lat = m.first_reply_latency;
  const failTone = m.workflow_failure_rate_pct === null ? "neutral" : m.workflow_failure_rate_pct > 10 ? "danger" : "success";

  return (
    <>
      <PageHeader title="Live operations" subtitle={`Today · computed on the server from the database · feed ${feed.connection}`} />
      <div className="kpis">
        <Kpi label="Deliveries completed" value={m.deliveries_completed} />
        <Kpi label="Pending approvals" value={m.approvals_pending} tone={m.approvals_pending ? "warning" : "neutral"} />
        <Kpi label="Cash collected" value={formatInr(m.cash_collected_paise)} tone="success" />
        <Kpi label="UPI outstanding" value={formatInr(m.upi_outstanding_paise)} hint="links unpaid + shop UPI unverified" />
        <Kpi label="Damage claims" value={m.damage_claims} />
      </div>
      <div className="kpis">
        <Kpi label="Avg closure time" value={secs(m.avg_closure_seconds)} hint={`${m.closure_sample} deliver${m.closure_sample === 1 ? "y" : "ies"} · proposal → saved`} />
        <Kpi label="First spoken reply (p50)" value={lat.p50_ms === null ? "Not measured" : `${lat.p50_ms} ms`}
          hint={lat.measured_count ? `p90 ${lat.p90_ms} ms · ${lat.measured_count} real Gemini replies` : lat.note} />
        <Kpi label="Human intervention" value={pct(m.human_intervention_pct)} hint="ended deliveries a dispatcher decided" />
        <Kpi label="Workflow failure rate" value={pct(m.workflow_failure_rate_pct)} tone={failTone} hint={`${m.workflow_failures} of ${m.workflow_events} steps`} />
      </div>
      {lat.simulated_count > 0 && <p className="muted small">{lat.simulated_count} reply time(s) came from the offline simulator and are excluded from latency.</p>}

      <Card title={`Event timeline (${feed.events.length})`} className="mt">
        {feed.events.length === 0 ? <p className="muted">Waiting for events…</p> : (
          <table className="table">
            <thead><tr><th>#</th><th>Time</th><th>Event</th><th>Driver</th><th>Details</th><th>Took</th><th>Result</th></tr></thead>
            <tbody>
              {feed.events.map((e) => (
                <tr key={e.seq}>
                  <td className="muted">{e.seq}</td>
                  <td className="muted">{new Date(e.ts).toLocaleTimeString("en-IN")}</td>
                  <td>{EVENT_LABEL[e.type] ?? e.type}</td>
                  <td>{e.driver_id ? names[e.driver_id] ?? "–" : "–"}</td>
                  <td className="wrap small">{detail(e)}</td>
                  <td className="num">{e.duration_ms === null ? "–" : `${e.duration_ms} ms`}</td>
                  <td><Pill tone={e.status === "ok" ? "success" : "danger"}>{e.status === "ok" ? "ok" : "failed"}</Pill></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <details className="mt small"><summary>How each number is calculated</summary>
        <ul>{Object.entries(m.definitions).map(([k, v]) => <li key={k}><b>{k.replace(/_/g, " ")}</b>: {v}</li>)}</ul>
      </details>
    </>
  );
}
