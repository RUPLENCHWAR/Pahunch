import { useCallback, useEffect, useRef, useState } from "react";

import { apiGet } from "../../../contracts/src/api";
import { API_URL } from "./api";

export interface OpsEvent {
  seq: number;
  event_id: string;
  ts: string;
  type: string;
  session_id: string | null;
  driver_id: string | null;
  order_id: string | null;
  delivery_id: string | null;
  duration_ms: number | null;
  status: "ok" | "error";
  source: string;
  metadata: Record<string, unknown>;
}

export interface OpsMetrics {
  day: string;
  deliveries_completed: number;
  approvals_pending: number;
  cash_collected_paise: number;
  upi_outstanding_paise: number;
  damage_claims: number;
  avg_closure_seconds: number | null;
  closure_sample: number;
  first_reply_latency: { measured_count: number; p50_ms: number | null; p90_ms: number | null; avg_ms: number | null; simulated_count: number; note: string };
  human_intervention_pct: number | null;
  workflow_failure_rate_pct: number | null;
  workflow_events: number;
  workflow_failures: number;
  events_by_type: Record<string, number>;
  last_seq: number;
  definitions: Record<string, string>;
}

const WS_URL = API_URL.replace(/^http/, "ws") + "/ws/ops";

/**
 * Live ops feed. Reconnects with `after_seq` = the last event seen, so nothing is missed or repeated;
 * the server also fills gaps from the database. Events are kept newest first, de-duplicated by seq.
 */
export function useOpsFeed(max = 200): { events: OpsEvent[]; connection: "connecting" | "live" | "offline" } {
  const [events, setEvents] = useState<OpsEvent[]>([]);
  const [connection, setConnection] = useState<"connecting" | "live" | "offline">("connecting");
  const last = useRef<number | null>(null);
  const seen = useRef<Set<number>>(new Set());

  useEffect(() => {
    let ws: WebSocket | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let closed = false;
    let retry = 0;
    const connect = () => {
      ws = new WebSocket(last.current === null ? WS_URL : `${WS_URL}?after_seq=${last.current}`);
      ws.onopen = () => { retry = 0; setConnection("live"); };
      ws.onmessage = (msg) => {
        const data = JSON.parse(String(msg.data)) as { type: string; event?: OpsEvent };
        if (data.type !== "event" || !data.event) return;
        const e = data.event;
        if (seen.current.has(e.seq)) return;
        seen.current.add(e.seq);
        last.current = Math.max(last.current ?? 0, e.seq);
        setEvents((xs) => [e, ...xs].sort((a, b) => b.seq - a.seq).slice(0, max));
      };
      ws.onclose = () => {
        if (closed) return;
        setConnection("offline");
        retry = Math.min(retry + 1, 5);
        timer = setTimeout(connect, 1000 * retry);
      };
    };
    connect();
    return () => { closed = true; if (timer) clearTimeout(timer); ws?.close(); };
  }, [max]);

  return { events, connection };
}

/** Server-computed dashboard numbers, refreshed shortly after every new event. */
export function useOpsMetrics(trigger: number): { metrics: OpsMetrics | null; error: string | null; reload: () => void } {
  const [metrics, setMetrics] = useState<OpsMetrics | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => {
    apiGet<OpsMetrics>(API_URL, "/api/v1/ops/metrics").then((m) => { setMetrics(m); setError(null); })
      .catch(() => setError(`Can't reach the server at ${API_URL}`));
  }, []);
  useEffect(() => {
    const t = setTimeout(load, 300);   // coalesce bursts of events into one refresh
    return () => clearTimeout(t);
  }, [trigger, load]);
  return { metrics, error, reload: load };
}

export const EVENT_LABEL: Record<string, string> = {
  session_started: "Session started",
  audio_received: "Audio received",
  intent_understood: "Intent understood",
  correction_detected: "Correction detected",
  order_retrieved: "Order retrieved",
  invoice_validated: "Invoice validated",
  delivery_record_created: "Delivery record created",
  cash_logged: "Cash logged",
  upi_link_generated: "UPI link generated (sandbox)",
  damage_claim_created: "Damage claim created",
  approval_requested: "Approval requested",
  approval_granted: "Approval granted",
  approval_rejected: "Approval rejected",
  approval_expired: "Approval expired",
  workflow_resumed: "Workflow resumed",
  delivery_confirmed: "Delivery confirmed",
  undo_requested: "Undo requested",
  undo_completed: "Undo completed",
  first_reply: "First spoken reply",
};
