import { useEffect, useRef, useState } from "react";
import { ActivityIndicator, StyleSheet, Text, View } from "react-native";

import { formatInr, type Delivery } from "../../../contracts/src/api";
import { approvalKindMeta, approvalStatusMeta, deliveryStatusMeta } from "../../../contracts/src/status";
import { api, errorText } from "../api/client";
import { API_URL } from "../config";
import { agentLine } from "../demo/scripts";
import { Button, Card, ErrorNote, Label, Muted, Pill, Row, Screen } from "../components/ui";
import { useApp } from "../state/AppState";
import { color, font, space } from "../theme";

const POLL_MS = 2000;

/** Screen 6 – delivery summary: quantities, money and approval status. Waits live for the dispatcher. */
export function SummaryScreen() {
  const app = useApp();
  const d = app.delivery!;
  const unit = app.stop?.lines[0]?.unit ?? "carton";
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const wasWaiting = useRef(d.status === "pending_approval");
  const [approvedNow, setApprovedNow] = useState(false);
  const { setDelivery } = app;

  // Agent paused: the dispatcher's decision arrives over a WebSocket the moment it is made (Phase 5).
  // If the socket can't connect (bad network), fall back to polling so the driver is never stuck.
  useEffect(() => {
    if (d.status !== "pending_approval") return;
    let poll: ReturnType<typeof setInterval> | undefined;
    let done = false;
    const apply = (fresh: Delivery) => {
      if (done || fresh.id !== d.id || fresh.status === d.status) return;
      if (wasWaiting.current && fresh.status === "pending_confirmation") setApprovedNow(true);
      setDelivery(fresh);
    };
    const startPolling = () => {
      if (poll || done) return;
      poll = setInterval(() => { api.delivery(d.id).then(apply).catch(() => undefined); }, POLL_MS);
    };
    let ws: WebSocket | null = null;
    try {
      ws = new WebSocket(`${API_URL.replace(/^http/, "ws")}/ws/driver/events?driver_id=${d.driver_id}`);
      ws.onmessage = (msg) => {
        const data = JSON.parse(String(msg.data)) as { type: string; delivery?: Delivery };
        if (data.type === "event" && data.delivery) apply(data.delivery);
      };
      ws.onerror = startPolling;
      ws.onclose = startPolling;
      ws.onopen = () => { api.delivery(d.id).then(apply).catch(() => undefined); }; // catch a decision made just before connecting
    } catch {
      startPolling();
    }
    return () => {
      done = true;
      if (poll) clearInterval(poll);
      if (ws) { ws.onclose = null; ws.close(); }
    };
  }, [d.id, d.driver_id, d.status, setDelivery]);

  const meta = deliveryStatusMeta[d.status];
  const cancel = async () => {
    setBusy(true);
    try { await api.cancel(d.id); app.goHome(); } catch (e) { setError(errorText(e)); setBusy(false); }
  };

  return (
    <Screen
      title="Delivery summary"
      onBack={app.back}
      footer={
        <>
          <Button label="Looks right – continue" onPress={() => app.push("confirm")} disabled={d.status !== "pending_confirmation"} />
          {["needs_clarification", "pending_approval", "pending_confirmation"].includes(d.status) && (
            <Button label="Cancel this closure" variant="danger" onPress={cancel} loading={busy} />
          )}
          {(d.status === "rejected" || d.status === "needs_clarification") && <Button label="Back to route" variant="secondary" onPress={app.goHome} />}
        </>
      }
    >
      <Card tone={meta.tone} style={st.status}>
        {d.status === "pending_approval" ? <ActivityIndicator color={color.info} /> : null}
        <View style={{ flex: 1 }}>
          <Text style={[st.statusTitle]}>{approvedNow ? "Approved by dispatcher" : meta.label}</Text>
          <Text style={st.statusHint}>{d.status === "pending_approval" ? "Agent paused – it resumes as soon as the dispatcher decides" : meta.hint}</Text>
        </View>
      </Card>

      <Card style={st.agent}>
        <Label>Agent says</Label>
        <Text style={st.agentText}>{agentLine(app.language, d, unit, approvedNow)}</Text>
      </Card>

      <Card>
        <Text style={st.customer}>{d.customer_name} · {d.order_code}</Text>
        <Row label="Delivered quantity" value={`${d.delivered_qty} of ${d.ordered_qty}`} strong />
        <Row label="Damaged quantity" value={String(d.damaged_qty)} tone={d.damaged_qty ? "danger" : undefined} />
        {d.returned_qty > 0 && <Row label="Returned" value={String(d.returned_qty)} />}
        <Row label="Amount due" value={formatInr(d.due_paise)} />
        <Row label="Cash collected" value={formatInr(d.cash_paise)} tone="success" />
        <Row label="UPI balance (link)" value={formatInr(d.upi_paise)} tone={d.upi_paise ? "accent" : undefined} />
        {d.short_paise > 0 && <Row label="Short" value={formatInr(d.short_paise)} tone="warning" />}
        {d.damage_value_paise > 0 && <Row label="Damage claim value" value={formatInr(d.damage_value_paise)} />}
      </Card>

      <Card style={{ gap: space.sm }}>
        <Label>Approval status</Label>
        {d.approvals.length === 0 ? (
          <Text style={st.ok}>✓ No approval needed</Text>
        ) : d.approvals.map((a) => (
          <View key={a.id} style={st.approval}>
            <View style={{ flexDirection: "row", gap: space.sm, flexWrap: "wrap" }}>
              <Pill tone={approvalKindMeta[a.kind].tone} label={approvalKindMeta[a.kind].label} />
              <Pill tone={approvalStatusMeta[a.status].tone} label={approvalStatusMeta[a.status].label} />
            </View>
            <Text style={st.reason}>{a.reason}</Text>
            {a.status === "expired" && a.decision_note ? <Muted>{a.decision_note} – nothing was saved</Muted> : null}
            {a.status !== "expired" && a.decided_by_name ? <Muted>{a.decided_by_name}{a.decided_at ? ` · ${new Date(a.decided_at).toLocaleTimeString("en-IN")}` : ""}{a.decision_note ? `: “${a.decision_note}”` : ""}</Muted> : null}
          </View>
        ))}
      </Card>

      {d.issues.filter((i) => i.severity === "clarify").map((i) => (
        <Card key={i.kind} tone="warning"><Text style={{ color: color.warning, fontWeight: "700" }}>{i.message}</Text></Card>
      ))}
      {error && <ErrorNote message={error} />}
    </Screen>
  );
}

const st = StyleSheet.create({
  status: { flexDirection: "row", alignItems: "center", gap: space.md },
  statusTitle: { fontSize: font.title, fontWeight: "800", color: color.ink },
  statusHint: { fontSize: font.body, color: color.inkSoft },
  agent: { backgroundColor: color.ink, borderColor: color.ink, gap: 6 },
  agentText: { color: color.white, fontSize: font.bodyLg, lineHeight: 26 },
  customer: { fontSize: font.bodyLg, fontWeight: "800", color: color.ink, marginBottom: 4 },
  ok: { fontSize: font.bodyLg, color: color.success, fontWeight: "700" },
  approval: { gap: 6, paddingVertical: 6 },
  reason: { fontSize: font.body, color: color.inkSoft },
});
