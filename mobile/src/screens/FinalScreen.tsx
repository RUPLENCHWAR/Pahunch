import { useState } from "react";
import { StyleSheet, Text, View } from "react-native";

import { api, errorText } from "../api/client";

import { formatInr } from "../../../contracts/src/api";
import { deliveryStatusMeta } from "../../../contracts/src/status";
import { Button, Card, ErrorNote, Label, Muted, Pill, Row, Screen } from "../components/ui";
import { useApp } from "../state/AppState";
import { color, font, space, toneColors } from "../theme";

/** Screen 8 – final delivery status. */
export function FinalScreen() {
  const app = useApp();
  const d = app.delivery!;
  const meta = deliveryStatusMeta[d.status];
  const saved = d.status === "committed";
  const next = app.route?.stops.find((s) => s.status === "assigned" && s.order_id !== d.order_id);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const finish = () => {
    // The conversation for this stop is over; close its agent session (best effort – never blocks the driver).
    if (d.session_id) api.endSession(d.session_id).catch(() => undefined);
    app.goHome();
  };

  const attachPhoto = async () => {
    if (!d.claim || !app.driver) return;
    setUploading(true); setError(null);
    try {
      await api.uploadDemoPhoto(d.claim.id, app.driver.id);
      app.setDelivery(await api.delivery(d.id));
    } catch (e) { setError(errorText(e)); } finally { setUploading(false); }
  };

  return (
    <Screen
      title="Delivery status"
      footer={<Button label={next ? `Next stop: ${next.customer_name}` : "Back to route"} onPress={finish} />}
    >
      <View style={st.hero}>
        <View style={[st.badge, { backgroundColor: toneColors[meta.tone].bg }]}>
          <Text style={[st.badgeIcon, { color: toneColors[meta.tone].fg }]}>{saved ? "✓" : d.status === "undone" ? "↺" : "!"}</Text>
        </View>
        <Text style={st.title}>{saved ? "Delivery closed" : meta.label}</Text>
        <Text style={st.sub}>{d.customer_name} · {d.order_code}</Text>
        <Pill tone={meta.tone} label={meta.label} />
      </View>

      <Card>
        <Row label="Delivered" value={`${d.delivered_qty} of ${d.ordered_qty}`} />
        <Row label="Damaged" value={String(d.damaged_qty)} />
        <Row label="Cash" value={formatInr(d.cash_paise)} />
        <Row label="UPI balance" value={formatInr(d.upi_paise)} />
      </Card>

      {d.upi_link && (
        <Card style={{ gap: space.sm }}>
          <Label>UPI payment link (sandbox)</Label>
          <Text style={st.link} selectable>{d.upi_link.short_url}</Text>
          <Pill tone={d.upi_link.status === "paid" ? "success" : d.upi_link.status === "cancelled" ? "neutral" : "warning"} label={d.upi_link.status} />
        </Card>
      )}
      {d.claim && (
        <Card style={{ gap: space.sm }}>
          <Label>Damage claim</Label>
          <Text style={st.body}>{d.claim.damaged_qty} units · {formatInr(d.claim.amount_paise)} · ref {d.claim.provider_ref ?? "–"}</Text>
          <Pill tone={d.claim.status === "withdrawn" ? "neutral" : d.claim.status === "approved" ? "success" : "warning"} label={d.claim.status} />
          {d.claim.has_photo ? (
            <Text style={st.photoOk}>✓ Damage photo attached</Text>
          ) : d.status === "committed" ? (
            <>
              <Button label="Attach damage photo (demo)" variant="secondary" onPress={attachPhoto} loading={uploading}
                accessibilityHint="Uploads a sample photo in demo mode" />
              <Muted>Demo mode uses a labelled sample image instead of the camera.</Muted>
            </>
          ) : null}
          {error && <ErrorNote message={error} />}
        </Card>
      )}
      {d.status === "undone" && <Muted>{d.undo_summary ?? "Every entry was reversed. The order is open again on your route."}</Muted>}
    </Screen>
  );
}

const st = StyleSheet.create({
  hero: { alignItems: "center", gap: space.sm, paddingVertical: space.lg },
  badge: { width: 88, height: 88, borderRadius: 44, alignItems: "center", justifyContent: "center" },
  badgeIcon: { fontSize: 44, fontWeight: "800" },
  title: { fontSize: font.heading, fontWeight: "800", color: color.ink },
  sub: { fontSize: font.bodyLg, color: color.muted },
  link: { fontSize: font.body, color: color.accent, fontWeight: "600" },
  body: { fontSize: font.body, color: color.ink },
  photoOk: { fontSize: font.body, color: color.success, fontWeight: "700" },
});
