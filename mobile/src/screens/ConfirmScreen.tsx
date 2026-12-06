import { useEffect, useState } from "react";
import { StyleSheet, Text, View } from "react-native";

import { formatInr } from "../../../contracts/src/api";
import { api, errorText } from "../api/client";
import { agentLine } from "../demo/scripts";
import { Button, Card, ErrorNote, Label, Muted, Screen } from "../components/ui";
import { useApp } from "../state/AppState";
import { color, font, radius, space } from "../theme";

/** Screen 7 – read-back confirmation with Save, then a 60-second Undo window. */
export function ConfirmScreen() {
  const app = useApp();
  const d = app.delivery!;
  const unit = app.stop?.lines[0]?.unit ?? "carton";
  const [busy, setBusy] = useState<"save" | "undo" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [now, setNow] = useState(() => Date.now());
  const [savedAt, setSavedAt] = useState<number | null>(null); // local time the save response arrived
  const committed = d.status === "committed";
  // Seconds left come from the server's clock (it also enforces the window); the phone only counts down from there,
  // so a wrong phone clock can't extend or shorten it.
  const windowMs = (d.undo_seconds_left ?? 0) * 1000;
  const secondsLeft = committed && savedAt !== null ? Math.max(0, Math.ceil((windowMs - (now - savedAt)) / 1000)) : 0;

  useEffect(() => {
    if (!committed) return;
    const t = setInterval(() => setNow(Date.now()), 250);
    return () => clearInterval(t);
  }, [committed]);

  const save = async () => {
    setBusy("save"); setError(null);
    try {
      const saved = await api.confirm(d.id);
      const t = Date.now();
      setSavedAt(t);
      setNow(t);
      app.setDelivery(saved);
    } catch (e) { setError(errorText(e)); } finally { setBusy(null); }
  };
  const undo = async () => {
    setBusy("undo"); setError(null);
    try { app.setDelivery(await api.undo(d.id)); app.push("final"); } catch (e) { setError(errorText(e)); } finally { setBusy(null); }
  };

  return (
    <Screen
      title={committed ? "Saved" : "Confirm and save"}
      onBack={committed ? undefined : app.back}
      footer={committed ? (
        <>
          <Button label={secondsLeft > 0 ? `Undo (${secondsLeft}s)` : "Undo window closed"} variant="danger" onPress={undo}
            disabled={secondsLeft === 0} loading={busy === "undo"} accessibilityHint="Reverses every entry for this delivery" />
          <Button label="Done" onPress={() => app.push("final")} />
        </>
      ) : (
        <>
          <Button label="Haan, save" variant="success" onPress={save} loading={busy === "save"} accessibilityHint="Records the delivery, cash, UPI link and claim" />
          <Button label="Nahi, go back" variant="secondary" onPress={app.back} disabled={busy !== null} />
        </>
      )}
    >
      <Card style={st.readback}>
        <Label>Read back</Label>
        <Text style={st.readbackText}>{agentLine(app.language, d, unit)}</Text>
        <Muted style={{ color: "#D0D5DD" }}>“{d.read_back}”</Muted>
      </Card>

      <View style={st.grid}>
        <Tile label="Delivered" value={`${d.delivered_qty}/${d.ordered_qty}`} />
        <Tile label="Damaged" value={String(d.damaged_qty)} tone={d.damaged_qty ? color.danger : undefined} />
        <Tile label="Cash" value={formatInr(d.cash_paise)} tone={color.success} />
        <Tile label={d.upi_mode === "at_shop" ? "UPI at shop" : "UPI request (sandbox)"} value={formatInr(d.upi_paise)} tone={d.upi_paise ? color.accent : undefined} />
      </View>
      {d.confirmation && (
        <Card style={{ gap: space.xs }}>
          <Label>Approvals</Label><Text>{d.confirmation.approval_status}</Text>
          <Label>Damage claim</Label><Text>{d.confirmation.claim_status}</Text>
          {d.confirmation.upi_kind === "sandbox_link" && <Muted>The UPI link is a payment request from the sandbox – not a payment.</Muted>}
        </Card>
      )}

      {committed && (
        <Card tone="success" style={st.saved}>
          <Text style={st.savedTitle}>✓ Delivery saved</Text>
          <Text style={st.savedText}>Proof of delivery, cash entry{d.upi_paise ? ", UPI link" : ""}{d.claim ? " and damage claim" : ""} recorded (sandbox systems).</Text>
          <View style={st.track}><View style={[st.fill, { width: `${(secondsLeft / 60) * 100}%` }]} /></View>
          <Muted>{secondsLeft > 0 ? `You can undo for ${secondsLeft} more seconds` : "Undo is no longer possible – ask the dispatcher for changes"}</Muted>
        </Card>
      )}
      {error && <ErrorNote message={error} />}
    </Screen>
  );
}

function Tile({ label, value, tone }: { label: string; value: string; tone?: string }) {
  return (
    <View style={st.tile}>
      <Text style={st.tileLabel}>{label}</Text>
      <Text style={[st.tileValue, tone ? { color: tone } : null]}>{value}</Text>
    </View>
  );
}

const st = StyleSheet.create({
  readback: { backgroundColor: color.ink, borderColor: color.ink, gap: 8 },
  readbackText: { color: color.white, fontSize: font.title, lineHeight: 30, fontWeight: "600" },
  grid: { flexDirection: "row", flexWrap: "wrap", gap: space.md },
  tile: { flexBasis: "47%", flexGrow: 1, backgroundColor: color.card, borderRadius: radius.lg, borderWidth: 1, borderColor: color.line, padding: space.lg },
  tileLabel: { fontSize: font.caption, color: color.muted, fontWeight: "700", textTransform: "uppercase" },
  tileValue: { fontSize: font.heading, fontWeight: "800", color: color.ink, marginTop: 4, fontVariant: ["tabular-nums"] },
  saved: { gap: space.sm },
  savedTitle: { fontSize: font.title, fontWeight: "800", color: color.success },
  savedText: { fontSize: font.body, color: color.inkSoft },
  track: { height: 8, borderRadius: 4, backgroundColor: color.white, overflow: "hidden" },
  fill: { height: 8, backgroundColor: color.success },
});
