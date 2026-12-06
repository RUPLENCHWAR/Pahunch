/** Human labels and colours for every status, shared by both apps so they always agree. */

import type { Tone } from "./design";
import type { ApprovalKind, ApprovalStatus, DeliveryStatus, LanguageCode } from "./api";

export const deliveryStatusMeta: Record<DeliveryStatus, { label: string; tone: Tone; hint: string }> = {
  needs_clarification: { label: "Needs clarification", tone: "warning", hint: "The numbers don't add up yet" },
  pending_approval: { label: "Waiting for dispatcher", tone: "info", hint: "A dispatcher must approve before saving" },
  pending_confirmation: { label: "Ready to save", tone: "accent", hint: "Check the summary, then save" },
  committed: { label: "Saved", tone: "success", hint: "Delivery recorded" },
  undone: { label: "Undone", tone: "neutral", hint: "All entries reversed" },
  cancelled: { label: "Cancelled", tone: "neutral", hint: "Nothing was saved" },
  rejected: { label: "Rejected by dispatcher", tone: "danger", hint: "Speak to the dispatcher" },
};

export const approvalKindMeta: Record<ApprovalKind, { label: string; tone: Tone }> = {
  short_payment: { label: "Short payment", tone: "warning" },
  high_value_damage: { label: "Damage claim", tone: "danger" },
  duplicate_order: { label: "Possible duplicate", tone: "info" },
  low_confidence: { label: "Unclear audio", tone: "warning" },
  policy_exception: { label: "Policy exception", tone: "warning" },
};

export const approvalStatusMeta: Record<ApprovalStatus, { label: string; tone: Tone }> = {
  pending: { label: "Pending", tone: "info" },
  approved: { label: "Approved", tone: "success" },
  rejected: { label: "Rejected", tone: "danger" },
  expired: { label: "Expired / timed out", tone: "neutral" },
};

export const orderStatusMeta: Record<string, { label: string; tone: Tone }> = {
  assigned: { label: "To deliver", tone: "neutral" },
  delivered: { label: "Delivered", tone: "success" },
  partially_delivered: { label: "Partly delivered", tone: "success" },
  failed: { label: "Failed", tone: "danger" },
  cancelled: { label: "Cancelled", tone: "neutral" },
};

/** The only five languages Pahunch supports (team decision, 5 Dec 2026). */
export const LANGUAGES: { code: LanguageCode; label: string; english: string }[] = [
  { code: "hinglish", label: "Hinglish", english: "Hinglish" },
  { code: "hi-IN", label: "हिंदी", english: "Hindi" },
  { code: "en-IN", label: "English", english: "English" },
  { code: "mr-IN", label: "मराठी", english: "Marathi" },
  { code: "gu-IN", label: "ગુજરાતી", english: "Gujarati" },
];

/** Plain-English description of an audit event, for the timeline. */
export function describeEvent(action: string, payload: Record<string, unknown>): string {
  const order = typeof payload.order_code === "string" ? payload.order_code : "";
  const rupees = (k: string) => (typeof payload[k] === "number" ? `₹${((payload[k] as number) / 100).toLocaleString("en-IN")}` : "");
  switch (action) {
    case "delivery.proposed": return `Driver proposed closure of ${order}`;
    case "delivery.revised": return `Driver corrected ${order}`;
    case "delivery.committed": return `Delivery ${order} saved`;
    case "delivery.cancelled": return `Closure of ${order} cancelled`;
    case "delivery.undone": return `Delivery ${order} undone`;
    case "approval.requested": return `Approval requested: ${String(payload.reason ?? payload.kind ?? "")}`;
    case "approval.approved": return "Dispatcher approved";
    case "approval.rejected": return "Dispatcher rejected";
    case "approval.decided": return `Decision sent to driver (${String(payload.decision ?? "")})`;
    case "approval.expired": return "Approval superseded";
    case "ledger.cash_collected": return `Cash ${rupees("amount_paise")} recorded for ${order}`;
    case "ledger.short_payment": return `Short payment ${rupees("amount_paise")} recorded for ${order}`;
    case "ledger.upi_requested": return `UPI ${rupees("amount_paise")} requested for ${order}`;
    case "ledger.reversal": return `Reversed ${String(payload.reverses ?? "entry")} ${rupees("amount_paise")}`;
    case "tms.pod_recorded": return `Proof of delivery recorded for ${order} (sandbox TMS)`;
    case "tms.pod_voided": return "Proof of delivery voided (sandbox TMS)";
    case "upi.link_created": return `UPI link ${rupees("amount_paise")} sent (sandbox)`;
    case "upi.link_cancelled": return "UPI link cancelled (sandbox)";
    case "upi.payment_received": return `UPI payment ${rupees("amount_paise")} received (sandbox)`;
    case "claim.opened": return `Damage claim opened: ${String(payload.damaged_qty ?? "")} units, ${rupees("amount_paise")}`;
    case "claim.withdrawn": return "Damage claim withdrawn";
    case "claim.photo_uploaded": return "Damage photo uploaded";
    case "delivery.undo_refused": return `Undo refused: ${String(payload.reason ?? "")}`;
    case "agent.session_started": return "Agent session started";
    case "agent.session_ended": return "Agent session ended";
    case "agent.paused": return "Agent paused – waiting for dispatcher";
    case "agent.resumed": return `Agent resumed (${String(payload.decision ?? "")})`;
    case "reconciliation.closed": return `Day closed for driver (${String(payload.status ?? "")})`;
    default: return action;
  }
}
