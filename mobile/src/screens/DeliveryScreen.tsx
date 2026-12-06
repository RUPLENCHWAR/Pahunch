import { StyleSheet, Text, View } from "react-native";

import { formatInr } from "../../../contracts/src/api";
import { orderStatusMeta } from "../../../contracts/src/status";
import { Button, Card, Label, Muted, Pill, Row, Screen } from "../components/ui";
import { useApp } from "../state/AppState";
import { nm, t } from "../i18n";
import { unitWord } from "../demo/scripts";
import { liveVoiceSupported } from "../voice/liveVoice";
import { color, font, space } from "../theme";

/** Screen 2 – active delivery: who to deliver to, what, and how much to collect. */
export function DeliveryScreen() {
  const app = useApp();
  const stop = app.stop;
  if (!stop) return null;
  const meta = { ...(orderStatusMeta[stop.status] ?? { label: stop.status, tone: "neutral" as const }), label: t(app.language, `status_${stop.status}`) };
  const closed = stop.status !== "assigned";

  return (
    <Screen
      title={t(app.language, "stop", { n: stop.stop_seq })}
      onBack={app.back}
      footer={
        <>
          <Button label={closed ? t(app.language, "talkAgainDup") : t(app.language, "talkLive")} variant={closed ? "secondary" : "primary"}
            onPress={() => app.push(liveVoiceSupported() ? "live" : "voice")} accessibilityHint="Opens the live voice assistant (Gemini)" />
          <Button label={t(app.language, "scripted")} variant="secondary" onPress={() => app.push("voice")}
            accessibilityHint="Plays a scripted conversation – the backend steps are still real" />
          {closed && <Muted style={{ textAlign: "center" }}>{t(app.language, "closedNote")}</Muted>}
        </>
      }
    >
      <Card style={{ gap: space.sm }}>
        <View style={st.top}>
          <Text style={st.customer}>{nm(app.language, stop.customer_name, stop.customer_aliases)}</Text>
          <Pill tone={meta.tone} label={meta.label} />
        </View>
        <Text style={st.meta}>{t(app.language, "alsoCalled", { city: nm(app.language, stop.city), alias: nm(app.language, stop.customer_aliases[0] ?? stop.customer_name) })}</Text>
      </Card>

      <Card tone="accent" style={st.collect}>
        <Label>{t(app.language, "expectedPayment")}</Label>
        <Text style={st.amount}>{formatInr(stop.invoice_paise)}</Text>
        <Text style={st.meta}>{t(app.language, "invoice", { n: stop.invoice_number })}</Text>
      </Card>

      <Card>
        <Row label={t(app.language, "orderNumber")} value={stop.order_code} />
        <Row label={t(app.language, "invoiceQty")} value={`${stop.ordered_qty} ${unitWord(app.language, stop.lines[0]?.unit ?? "carton")}`} strong />
        {stop.lines.map((l) => (
          <Row key={l.sku} label={nm(app.language, l.name)} value={`${l.qty} × ${formatInr(l.unit_price_paise)}`} />
        ))}
        <Row label={t(app.language, "invoiceStatus")} value={t(app.language, `inv_${stop.invoice_status}`)} />
      </Card>

      <Muted>{t(app.language, "tip")}</Muted>
    </Screen>
  );
}

const st = StyleSheet.create({
  top: { flexDirection: "row", justifyContent: "space-between", alignItems: "center", gap: space.sm },
  customer: { fontSize: font.heading, fontWeight: "800", color: color.ink, flex: 1 },
  meta: { fontSize: font.body, color: color.muted },
  collect: { gap: 2 },
  amount: { fontSize: font.numeral, fontWeight: "800", color: color.accent, fontVariant: ["tabular-nums"] },
});
