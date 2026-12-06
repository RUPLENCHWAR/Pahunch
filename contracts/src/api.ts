/**
 * Shared API contracts for the driver app and dispatcher dashboard.
 * Mirrors backend/app/api/schemas.py. Money is always integer paise.
 * Phase 0: system endpoints. Later phases extend this file.
 */

export type LanguageCode = "hinglish" | "hi-IN" | "en-IN" | "gu-IN" | "mr-IN";

export interface HealthResponse {
  status: "ok" | "degraded";
  version: string;
  database: "ok" | "error";
  time: string;
}

export interface LanguageOption {
  code: LanguageCode;
  label: string;
}

export interface MetaResponse {
  app: string;
  version: string;
  languages: LanguageOption[];
  undo_window_seconds: number;
  thresholds: { high_value_damage_paise: number; low_confidence: number };
}

export interface ApiErrorBody {
  error: { code: string; message: string; details: Record<string, unknown> };
  correlation_id: string | null;
}

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly correlationId: string | null;

  constructor(status: number, code: string, message: string, correlationId: string | null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.correlationId = correlationId;
  }
}

/** Random idempotency key (works in browsers and React Native without extra packages). */
export function newIdempotencyKey(prefix = "pa"): string {
  const rand = Math.random().toString(36).slice(2) + Math.random().toString(36).slice(2);
  return `${prefix}-${Date.now().toString(36)}-${rand}`.slice(0, 64);
}

/** Small typed fetch wrapper shared by both apps. */
export async function apiGet<T>(baseUrl: string, path: string, signal?: AbortSignal): Promise<T> {
  return apiRequest<T>(baseUrl, "GET", path, undefined, signal);
}

/** Mutating call: always sends an Idempotency-Key so retries on bad networks are safe. */
export async function apiSend<T>(
  baseUrl: string,
  method: "POST" | "PATCH",
  path: string,
  body?: unknown,
  idempotencyKey: string = newIdempotencyKey(),
): Promise<T> {
  return apiRequest<T>(baseUrl, method, path, body, undefined, idempotencyKey);
}

async function apiRequest<T>(
  baseUrl: string,
  method: string,
  path: string,
  body?: unknown,
  signal?: AbortSignal,
  idempotencyKey?: string,
): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (idempotencyKey) headers["Idempotency-Key"] = idempotencyKey;
  const res = await fetch(`${baseUrl.replace(/\/$/, "")}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  });
  const text = await res.text();
  const data: unknown = text ? JSON.parse(text) : null;
  if (!res.ok) {
    const body = data as Partial<ApiErrorBody> | null;
    throw new ApiError(
      res.status,
      body?.error?.code ?? `HTTP_${res.status}`,
      body?.error?.message ?? res.statusText,
      body?.correlation_id ?? null,
    );
  }
  return data as T;
}

/** Format integer paise as Indian rupees, e.g. 1200000 -> "₹12,000". */
export function formatInr(paise: number): string {
  const rupees = paise / 100;
  return new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    maximumFractionDigits: paise % 100 === 0 ? 0 : 2,
  }).format(rupees);
}

// ---------------------------------------------------------------- Phase 1: business core
// Mirrors backend/app/services/schemas.py.

export type DeliveryStatus =
  | "needs_clarification"
  | "pending_approval"
  | "pending_confirmation"
  | "committed"
  | "undone"
  | "cancelled"
  | "rejected";

export type ApprovalKind = "short_payment" | "high_value_damage" | "duplicate_order" | "low_confidence" | "policy_exception";
export type ApprovalStatus = "pending" | "approved" | "rejected" | "expired";

export interface Issue {
  kind: string;
  severity: "clarify" | "approval";
  message: string;
  details: Record<string, unknown>;
}

/** Everything a dispatcher needs to decide in one click – read from the database, never re-entered. */
export interface ApprovalContext {
  driver_id: string;
  driver_name: string;
  driver_code: string;
  driver_phone: string;
  customer_name: string;
  order_code: string;
  invoice_number: string | null;
  invoice_paise: number | null;
  delivery_status: string;
  ordered_qty: number;
  delivered_qty: number;
  damaged_qty: number;
  returned_qty: number;
  due_paise: number;
  cash_paise: number;
  upi_paise: number;
  upi_mode: string;
  short_paise: number;
  damage_value_paise: number;
  confidence: number;
  customer_outstanding_paise: number;
  customer_credit_limit_paise: number;
  driver_confirmed: boolean;
  read_back: string;
  requested_action: string;
  on_approve: string;
  on_reject: string;
}

export interface Approval {
  id: string;
  delivery_id: string;
  kind: ApprovalKind;
  reason: string;
  payload: Record<string, unknown> & { order_code?: string; customer?: string };
  status: ApprovalStatus;
  requested_at: string;
  decided_at: string | null;
  decision_note: string | null;
  decided_by?: string | null;
  decided_by_name?: string | null;
  expires_at?: string | null;
  context?: ApprovalContext | null;
}

export interface UpiLink {
  provider: string;
  provider_ref: string;
  short_url: string;
  amount_paise: number;
  status: "created" | "sent" | "paid" | "expired" | "cancelled";
}

export interface Claim {
  id: string;
  delivery_id: string;
  damaged_qty: number;
  amount_paise: number;
  status: "submitted" | "pending_approval" | "approved" | "rejected" | "withdrawn";
  photo_uri: string | null;
  photo_sha256: string | null;
  photo_uploaded_at: string | null;
  provider_ref: string | null;
  has_photo: boolean;
}

export interface Payment {
  id: string;
  method: "cash" | "upi";
  amount_paise: number;
  status: "received" | "link_sent" | "paid" | "cancelled" | "expired" | "reversed";
  provider: string | null;
  provider_ref: string | null;
  short_url: string | null;
  paid_at: string | null;
  created_at: string;
}

export interface DeliveryItem {
  sku: string;
  ordered_qty: number;
  delivered_qty: number;
  damaged_qty: number;
  returned_qty: number;
  unit_price_paise: number;
}

/** The six facts read back before saving (Phase 6). A sandbox link is a payment request, never a payment. */
export interface Confirmation {
  delivered_qty: number;
  damaged_qty: number;
  unit: string;
  cash_paise: number;
  upi_requested_paise: number;
  upi_kind: "none" | "sandbox_link" | "paid_at_shop";
  pending_approvals: string[];
  approval_status: string;
  claim_status: string;
  spoken: string;
}

export interface Delivery {
  id: string;
  order_id: string;
  order_code: string;
  customer_name: string;
  driver_id: string;
  driver_name: string;
  driver_vehicle: string | null;
  status: DeliveryStatus;
  ordered_qty: number;
  delivered_qty: number;
  damaged_qty: number;
  returned_qty: number;
  due_paise: number;
  cash_paise: number;
  upi_paise: number;
  short_paise: number;
  damage_value_paise: number;
  confidence: number;
  pod_ref: string | null;
  issues: Issue[];
  items: DeliveryItem[];
  approvals: Approval[];
  payments: Payment[];
  upi_link: UpiLink | null;
  claim: Claim | null;
  session_id: string | null;
  created_at: string;
  committed_at: string | null;
  undo_until: string | null;
  read_back: string;
  confirmation?: Confirmation | null;
  undo_seconds_left?: number | null;
  upi_mode?: "link" | "at_shop";
  undo_summary?: string | null;
  server_time?: string | null;
}

export interface Stop {
  order_id: string;
  order_code: string;
  stop_seq: number;
  status: "assigned" | "delivered" | "partially_delivered" | "failed" | "cancelled";
  customer_id: string;
  customer_name: string;
  customer_aliases: string[];
  city: string;
  lines: { sku: string; name: string; unit: string; qty: number; unit_price_paise: number }[];
  ordered_qty: number;
  invoice_number: string;
  invoice_paise: number;
  invoice_status: string;
}

export interface Driver {
  id: string;
  code: string;
  name: string;
  phone: string;
  preferred_language: LanguageCode;
  vehicle_number: string | null;
  vehicle_type: string | null;
  cash_in_hand_paise: number;
}

export interface AgentAction {
  id: string;
  action: string;
  status: "ok" | "error" | "paused" | "resumed";
  delivery_id: string | null;
  input: Record<string, unknown>;
  output: Record<string, unknown>;
  duration_ms: number | null;
  created_at: string;
}

export interface AgentSession {
  id: string;
  driver_id: string;
  order_id: string | null;
  language: LanguageCode;
  channel: "app" | "phone" | "demo";
  status: "active" | "suspended" | "ended";
  suspended_reason: string | null;
  started_at: string;
  ended_at: string | null;
  actions: AgentAction[];
}

export interface Policy {
  code: string;
  category: string;
  title: string;
  rule_text: string;
  summaries: Record<LanguageCode, string>;
  conditions: { type: string; message: string }[];
  source_document: string;
  source_section: string;
  version: string;
  effective_from: string;
}

export interface PolicyAskResult {
  question: string;
  language: LanguageCode;
  matches: { code: string; title: string; answer: string; rule_text: string; citation: string; score: number }[];
  method: "keyword";
}

export interface UndoTransaction {
  id: string;
  delivery_id: string;
  status: "completed" | "refused";
  reason: string | null;
  seconds_left: number | null;
  reversed_ledger_ids: string[];
  cancelled_payment_ids: string[];
  withdrawn_claim_ids: string[];
  voided_pod_ref: string | null;
  created_at: string;
}

export interface ReconciliationRecord {
  id: string;
  driver_id: string;
  route_date: string;
  deliveries: number;
  expected_paise: number;
  cash_paise: number;
  upi_received_paise: number;
  upi_pending_paise: number;
  short_paise: number;
  cash_in_hand_paise: number;
  status: "reconciled" | "upi_pending" | "short" | "not_started";
  created_at: string;
}

export interface ProposeDeliveryBody {
  driver_id: string;
  order_id: string;
  delivered_qty: number;
  damaged_qty?: number;
  returned_qty?: number;
  cash_paise?: number;
  upi_paise?: number | null;
  upi_for_balance?: boolean;
  confidence?: number;
  notes?: string | null;
  session_id?: string | null;
  items?: { sku: string; delivered_qty: number; damaged_qty?: number; returned_qty?: number }[] | null;
}

export interface Route {
  driver_id: string;
  driver_name: string;
  preferred_language: LanguageCode;
  route_date: string;
  cash_in_hand_paise: number;
  stops: Stop[];
}

export interface ReconciliationRow {
  driver_id: string;
  driver_name: string;
  deliveries: number;
  due_paise: number;
  cash_paise: number;
  upi_requested_paise: number;
  upi_received_paise: number;
  upi_pending_paise: number;
  short_paise: number;
  cash_in_hand_paise: number;
}

export interface AuditEvent {
  id: number;
  ts: string;
  actor_type: "driver" | "agent" | "dispatcher" | "system" | "provider";
  actor_id: string | null;
  action: string;
  entity_type: string;
  entity_id: string;
  correlation_id: string | null;
  payload: Record<string, unknown>;
  hash: string;
}

export type DispatcherSocketMessage =
  | { type: "history"; events: AuditEvent[] }
  | { type: "event"; event: AuditEvent };
