import { useState } from "react";
import { Link, useParams } from "react-router-dom";

import type { AgentSession, Delivery, UndoTransaction } from "../../../contracts/src/api";
import { approvalKindMeta, approvalStatusMeta, deliveryStatusMeta } from "../../../contracts/src/status";
import { Timeline } from "../components/Timeline";
import { Card, ErrorBox, Field, Loading, PageHeader, Pill } from "../components/ui";
import { API_URL, errorMessage, post, useResource } from "../lib/api";
import { useDrivers } from "../lib/drivers";
import { clock, formatInr } from "../lib/format";
import { useLive } from "../lib/live-context";

export function DeliveryDetail() {
  const { id = "" } = useParams();
  const { result, reload } = useResource<Delivery>(`/api/v1/deliveries/${id}`);
  const undoHistory = useResource<UndoTransaction[]>(`/api/v1/deliveries/${id}/undo-transactions`);
  const sessionId = result.state === "ready" ? result.data.session_id : null;
  const agent = useResource<AgentSession>(sessionId ? `/api/v1/agent/sessions/${sessionId}` : null);
  const { events } = useLive();
  const { names } = useDrivers();
  const [paying, setPaying] = useState(false);
  const [error, setError] = useState<string | null>(null);

  if (result.state === "loading") return <Loading />;
  if (result.state === "error") return <ErrorBox message={result.message} onRetry={reload} />;
  const d = result.data;
  const meta = deliveryStatusMeta[d.status];
  const related = events.filter((e) => e.entity_id === d.id || e.payload.delivery_id === d.id || (d.pod_ref !== null && e.payload.pod_ref === d.pod_ref));

  const simulatePayment = async () => {
    if (!d.upi_link) return;
    setPaying(true);
    setError(null);
    try {
      await post(`/sandbox/upi/payment-links/${d.upi_link.provider_ref}/simulate-payment`);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setPaying(false);
    }
  };

  return (
    <>
      <PageHeader
        title={`${d.customer_name} · ${d.order_code}`}
        subtitle={`Started ${clock(d.created_at)}${d.committed_at ? ` · saved ${clock(d.committed_at)}` : ""}`}
        actions={<Link className="btn btn-ghost" to="/deliveries">← All deliveries</Link>}
      />
      <div className="status-banner" data-tone={meta.tone}>
        <Pill tone={meta.tone}>{meta.label}</Pill>
        <span>{meta.hint}</span>
      </div>
      <div className="two-col">
        <div className="stack">
          <Card title="Delivery">
            <dl className="fields">
              <Field label="Ordered">{d.ordered_qty}</Field>
              <Field label="Delivered">{d.delivered_qty}</Field>
              <Field label="Damaged">{d.damaged_qty}</Field>
              <Field label="Returned">{d.returned_qty}</Field>
              <Field label="Understanding confidence">{Math.round(d.confidence * 100)}%</Field>
            </dl>
            <p className="readback">“{d.read_back}”</p>
          </Card>
          <Card title="Payment">
            <dl className="fields">
              <Field label="Amount due">{formatInr(d.due_paise)}</Field>
              <Field label="Cash collected">{formatInr(d.cash_paise)}</Field>
              <Field label="UPI balance">{formatInr(d.upi_paise)}</Field>
              <Field label="Short">{d.short_paise ? <span className="text-warning">{formatInr(d.short_paise)}</span> : "–"}</Field>
            </dl>
            {d.upi_link && (
              <div className="subpanel">
                <div>
                  UPI link <code>{d.upi_link.provider_ref}</code> · {formatInr(d.upi_link.amount_paise)}{" "}
                  <Pill tone={d.upi_link.status === "paid" ? "success" : d.upi_link.status === "cancelled" ? "neutral" : "warning"}>{d.upi_link.status}</Pill>
                  <span className="muted small"> (sandbox)</span>
                </div>
                {(d.upi_link.status === "sent" || d.upi_link.status === "created") && (
                  <button className="btn btn-sm" onClick={simulatePayment} disabled={paying}>
                    {paying ? "Simulating…" : "Simulate customer payment"}
                  </button>
                )}
              </div>
            )}
            {error && <div className="error-inline" role="alert">{error}</div>}
          </Card>
          {d.claim && (
            <Card title="Damage claim">
              <dl className="fields">
                <Field label="Units">{d.claim.damaged_qty}</Field>
                <Field label="Value">{formatInr(d.claim.amount_paise)}</Field>
                <Field label="Status"><Pill tone={d.claim.status === "approved" ? "success" : d.claim.status === "withdrawn" ? "neutral" : "warning"}>{d.claim.status}</Pill></Field>
                <Field label="Reference">{d.claim.provider_ref ?? "–"}</Field>
                <Field label="Photo">{d.claim.has_photo ? "Attached" : <span className="muted">Not uploaded yet</span>}</Field>
              </dl>
              {d.claim.has_photo && (
                <figure className="photo">
                  <img src={`${API_URL}/api/v1/claims/${d.claim.id}/photo`} alt={`Damage photo for ${d.order_code}`} />
                  <figcaption className="muted small">Uploaded from the driver app · SHA-256 {d.claim.photo_sha256?.slice(0, 12)}… · AI check in a later phase</figcaption>
                </figure>
              )}
            </Card>
          )}
        </div>
        <div className="stack">
          <Card title="Driver">
            <dl className="fields">
              <Field label="Name">{d.driver_name}</Field>
              <Field label="Vehicle">{d.driver_vehicle ?? "–"}</Field>
            </dl>
          </Card>
          <Card title="Approvals">
            {d.approvals.length === 0 ? <p className="muted">None needed – closed by the driver and the rules engine alone.</p> : (
              <ul className="plain-list">
                {d.approvals.map((a) => (
                  <li key={a.id}>
                    <Pill tone={approvalKindMeta[a.kind].tone}>{approvalKindMeta[a.kind].label}</Pill>{" "}
                    <Pill tone={approvalStatusMeta[a.status].tone}>{approvalStatusMeta[a.status].label}</Pill>
                    <div className="small">{a.reason}</div>
                    {a.decision_note && <div className="muted small">Note: “{a.decision_note}”</div>}
                  </li>
                ))}
              </ul>
            )}
          </Card>
          {d.payments.length > 0 && (
            <Card title="Payments">
              <table className="table">
                <thead><tr><th>Method</th><th className="num">Amount</th><th>Status</th><th>Reference</th></tr></thead>
                <tbody>
                  {d.payments.map((p) => (
                    <tr key={p.id}>
                      <td>{p.method === "cash" ? "Cash" : "UPI link"}</td>
                      <td className="num">{formatInr(p.amount_paise)}</td>
                      <td><Pill tone={p.status === "paid" || p.status === "received" ? "success" : p.status === "link_sent" ? "warning" : "neutral"}>{p.status.replace("_", " ")}</Pill></td>
                      <td className="muted small">{p.provider_ref ?? "–"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </Card>
          )}
          {undoHistory.result.state === "ready" && undoHistory.result.data.length > 0 && (
            <Card title="Undo history">
              <ul className="plain-list">
                {undoHistory.result.data.map((u) => (
                  <li key={u.id}>
                    <Pill tone={u.status === "completed" ? "neutral" : "danger"}>{u.status === "completed" ? "Undone" : "Refused"}</Pill>{" "}
                    <span className="small">{clock(u.created_at)} · {u.status === "completed"
                      ? `${u.reversed_ledger_ids.length} ledger entries reversed, ${u.cancelled_payment_ids.length} payments cancelled, ${u.seconds_left}s left`
                      : u.reason}</span>
                  </li>
                ))}
              </ul>
            </Card>
          )}
          {agent.result.state === "ready" && (
            <Card title="Agent session" action={<Pill tone={agent.result.data.status === "suspended" ? "info" : agent.result.data.status === "ended" ? "neutral" : "success"}>{agent.result.data.status}</Pill>}>
              <p className="muted small">Language {agent.result.data.language} · channel {agent.result.data.channel}</p>
              <ol className="actions">
                {agent.result.data.actions.map((a) => (
                  <li key={a.id}><code>{a.action}</code> <span className="muted small">{clock(a.created_at)}{a.duration_ms !== null ? ` · ${a.duration_ms} ms` : ""}</span></li>
                ))}
              </ol>
            </Card>
          )}
          {d.issues.length > 0 && (
            <Card title="Checks raised">
              <ul className="plain-list">{d.issues.map((i) => <li key={i.kind}><strong>{i.kind.replace(/_/g, " ")}</strong> – {i.message}</li>)}</ul>
            </Card>
          )}
          <Card title="Activity for this delivery">
            <Timeline events={related} driverNames={names} compact />
          </Card>
        </div>
      </div>
    </>
  );
}
