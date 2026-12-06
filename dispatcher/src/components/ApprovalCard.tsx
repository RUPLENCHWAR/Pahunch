import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import type { Approval } from "../../../contracts/src/api";
import { approvalKindMeta } from "../../../contracts/src/status";
import { errorMessage, post } from "../lib/api";
import { formatInr, timeAgo } from "../lib/format";
import { Pill } from "./ui";

function useCountdown(expiresAt?: string | null): string | null {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);
  if (!expiresAt) return null;
  const left = Math.max(0, Math.round((new Date(expiresAt).getTime() - now) / 1000));
  return left ? `times out in ${Math.floor(left / 60)}:${String(left % 60).padStart(2, "0")}` : "timed out";
}

/**
 * One card per approval, with everything needed to decide in one click: driver, customer, order, invoice,
 * quantities, money, the action being allowed and what each button does. Nothing has to be typed in again.
 * Both buttons lock on the first click; a conflicting decision from someone else comes back as a clear message.
 */
export function ApprovalCard({ approval }: { approval: Approval; driverName?: string }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState<"approve" | "reject" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const meta = approvalKindMeta[approval.kind];
  const c = approval.context;
  const clock = useCountdown(approval.expires_at);

  const decide = async (decision: "approve" | "reject") => {
    setBusy(decision);
    setError(null);
    try {
      await post(`/api/v1/approvals/${approval.id}/decision`, { decision, note: note || null });
    } catch (err) {
      setError(errorMessage(err));
      setBusy(null);
    }
  };

  return (
    <article className={`approval approval-${approval.kind}`} aria-label={`${meta.label} for ${c?.order_code ?? "order"}`}>
      <header className="approval-head">
        <Pill tone={meta.tone}>{meta.label}</Pill>
        <span className="muted">{timeAgo(approval.requested_at)}{clock ? ` · ${clock}` : ""}</span>
      </header>

      <div className="approval-title">
        <strong>{c?.customer_name ?? String(approval.payload.customer ?? "")}</strong>
        <span className="muted"> · {c?.order_code ?? String(approval.payload.order_code ?? "")}</span>
        {c && <span className="muted"> · {c.driver_name} ({c.driver_code})</span>}
      </div>

      <p className="approval-reason">{approval.reason}</p>

      {c && (
        <dl className="money-grid">
          <div><dt>Invoice</dt><dd>{c.invoice_number} · {formatInr(c.invoice_paise ?? 0)}</dd></div>
          <div><dt>Accepted</dt><dd>{c.delivered_qty} / {c.ordered_qty}</dd></div>
          <div><dt>Damaged</dt><dd>{c.damaged_qty}{c.damage_value_paise ? ` · ${formatInr(c.damage_value_paise)}` : ""}</dd></div>
          <div><dt>Amount due</dt><dd>{formatInr(c.due_paise)}</dd></div>
          <div><dt>Cash</dt><dd>{formatInr(c.cash_paise)}</dd></div>
          <div><dt>UPI</dt><dd>{formatInr(c.upi_paise)}{c.upi_mode === "at_shop" ? " (at shop)" : ""}</dd></div>
          <div className={c.short_paise ? "emph" : ""}><dt>Short</dt><dd>{formatInr(c.short_paise)}</dd></div>
          {approval.kind === "low_confidence" && <div className="emph"><dt>Audio confidence</dt><dd>{c.confidence.toFixed(2)}</dd></div>}
          <div><dt>Driver said yes</dt><dd>{c.driver_confirmed ? "Yes" : "Not yet"}</dd></div>
        </dl>
      )}

      {c && (
        <div className={approval.kind === "duplicate_order" ? "warn-banner" : "approval-action"} role={approval.kind === "duplicate_order" ? "alert" : undefined}>
          <div><strong>Approve allows:</strong> {c.requested_action}</div>
          <div className="muted small"><strong>Approve →</strong> {c.on_approve}</div>
          <div className="muted small"><strong>Reject →</strong> {c.on_reject}</div>
        </div>
      )}

      <label className="note">
        <span className="sr-only">Note for the driver</span>
        <input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Note for the driver (optional)" maxLength={200} />
      </label>
      {error && <div className="error-inline" role="alert">{error}</div>}
      <div className="approval-actions">
        <button className="btn btn-primary" onClick={() => decide("approve")} disabled={busy !== null}>
          {busy === "approve" ? "Approving…" : "Approve"}
        </button>
        <button className="btn btn-danger" onClick={() => decide("reject")} disabled={busy !== null}>
          {busy === "reject" ? "Rejecting…" : "Reject"}
        </button>
        <Link className="btn btn-ghost" to={`/deliveries/${approval.delivery_id}`}>Details</Link>
      </div>
    </article>
  );
}
