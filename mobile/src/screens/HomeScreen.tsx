import { useCallback, useEffect, useState } from "react";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { formatInr, type Driver, type Stop } from "../../../contracts/src/api";
import { LANGUAGES, orderStatusMeta } from "../../../contracts/src/status";
import { api, errorText } from "../api/client";
import { Button, Card, ErrorNote, Label, Loading, Muted, Pill, Screen } from "../components/ui";
import { useApp } from "../state/AppState";
import { nm, t } from "../i18n";
import { unitWord } from "../demo/scripts";
import { color, font, radius, space, touch } from "../theme";

/** Screen 1 – driver home: who, which vehicle, the active delivery and the rest of today's route. */
export function HomeScreen() {
  const app = useApp();
  const [drivers, setDrivers] = useState<Driver[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [nonce, setNonce] = useState(0);
  const { driver, setDriver, route, setRoute } = app;

  useEffect(() => {
    let live = true;
    api.drivers()
      .then((list) => {
        if (!live) return;
        setDrivers(list);
        if (!driver && list[0]) setDriver(list[0]);
      })
      .catch((e: unknown) => live && setError(errorText(e)));
    return () => { live = false; };
  }, [nonce, driver, setDriver]);

  useEffect(() => {
    if (!driver || route) return;
    let live = true;
    api.route(driver.id).then((r) => live && setRoute(r)).catch((e: unknown) => live && setError(errorText(e)));
    return () => { live = false; };
  }, [driver, route, setRoute, nonce]);

  // New delivery partners added on the dashboard appear in the driver switcher.
  useEffect(() => {
    const timer = setInterval(() => { api.drivers().then(setDrivers).catch(() => undefined); }, 10000);
    return () => clearInterval(timer);
  }, []);

  // Live route: orders the dispatcher adds during the day appear within a few seconds.
  const [newOrder, setNewOrder] = useState<string | null>(null);
  useEffect(() => {
    if (!driver) return;
    const timer = setInterval(() => {
      api.route(driver.id).then((r) => {
        setRoute(r);
        const before = new Set((route?.stops ?? []).map((x) => x.order_code));
        const added = r.stops.filter((x) => !before.has(x.order_code));
        if (route && added.length) setNewOrder(t(app.language, "newOrder", { list: added.map((x) => `${nm(app.language, x.customer_name, x.customer_aliases)} (${x.order_code})`).join(", ") }));
      }).catch(() => undefined);
    }, 4000);
    return () => clearInterval(timer);
  }, [driver, route, setRoute, app.language]);

  const retry = useCallback(() => { setError(null); setNonce((n) => n + 1); }, []);
  const open = (stop: Stop) => { app.setDelivery(null); app.setStop(stop); app.push("delivery"); };

  if (error) return <Screen title="Pahunch"><ErrorNote message={error} onRetry={retry} /></Screen>;
  if (!driver || !route) return <Screen title={nm(app.language, "Pahunch")}><Loading label={t(app.language, "loadingRoute")} /></Screen>;

  const active = route.stops.find((s) => s.status === "assigned");
  const done = route.stops.filter((s) => s.status !== "assigned").length;

  return (
    <Screen title={nm(app.language, "Pahunch")} right={<Text style={st.headerDate}>{new Date().toLocaleDateString(app.language === "hinglish" ? "en-IN" : app.language, { day: "numeric", month: "short" })}</Text>}>
      {newOrder ? (
        <Pressable onPress={() => setNewOrder(null)} style={st.toast} accessibilityRole="alert">
          <Text style={st.toastText}>🆕 {newOrder}</Text>
        </Pressable>
      ) : null}
      <Card style={st.profile}>
        <View style={st.avatar}><Text style={st.avatarText}>{driver.name.split(" ").map((w) => w[0]).join("")}</Text></View>
        <View style={{ flex: 1 }}>
          <Text style={st.name}>{nm(app.language, driver.name)}</Text>
          <Text style={st.meta}>{t(app.language, "driver")} {driver.code}</Text>
          <Text style={st.vehicle} numberOfLines={1}>{driver.vehicle_number ?? t(app.language, "noVehicle")}</Text>
          <Text style={st.meta} numberOfLines={1}>{nm(app.language, driver.vehicle_type)}</Text>
        </View>
        <View style={{ alignItems: "flex-end" }}>
          <Label>{t(app.language, "cashInHand")}</Label>
          <Text style={st.cash}>{formatInr(route.cash_in_hand_paise)}</Text>
        </View>
      </Card>

      <View style={{ gap: space.sm }}>
        <Label>{t(app.language, "speakIn")}</Label>
        <View style={st.chips} accessibilityRole="radiogroup">
          {LANGUAGES.map((l) => {
            const on = l.code === app.language;
            return (
              <Pressable key={l.code} onPress={() => app.setLanguage(l.code)} accessibilityRole="radio" accessibilityState={{ selected: on }}
                accessibilityLabel={l.english} style={[st.chip, on && st.chipOn]}>
                <Text style={[st.chipText, on && st.chipTextOn]}>{l.label}</Text>
              </Pressable>
            );
          })}
        </View>
      </View>

      <View style={{ gap: space.sm }}>
        <Label>{t(app.language, "activeStop", { n: active ? active.stop_seq : "–", total: route.stops.length })}</Label>
        {active ? (
          <Card style={st.active}>
            <View style={st.activeTop}>
              <Text style={st.activeCustomer}>{nm(app.language, active.customer_name, active.customer_aliases)}</Text>
              <Pill tone="accent" label={t(app.language, "next")} />
            </View>
            <Text style={st.meta}>{active.order_code} · {active.ordered_qty} {unitWord(app.language, active.lines[0]?.unit ?? "carton")} · {nm(app.language, active.city)}</Text>
            <Text style={st.expect}>{t(app.language, "collect", { amount: formatInr(active.invoice_paise) })}</Text>
            <Button label={t(app.language, "openDelivery")} onPress={() => open(active)} />
          </Card>
        ) : (
          <Card tone="success"><Text style={st.allDone}>{t(app.language, "allDone")}</Text></Card>
        )}
      </View>

      <View style={{ gap: space.sm }}>
        <Label>{t(app.language, "todaysRoute", { done, total: route.stops.length })}</Label>
        {route.stops.map((s) => {
          const base = orderStatusMeta[s.status] ?? { label: s.status, tone: "neutral" as const };
          const meta = { ...base, label: t(app.language, `status_${s.status}`) };
          return (
            <Pressable key={s.order_id} onPress={() => open(s)} accessibilityRole="button" accessibilityLabel={`Stop ${s.stop_seq}, ${s.customer_name}, ${meta.label}`}
              style={({ pressed }) => [st.stop, pressed && { opacity: 0.8 }]}>
              <View style={[st.seq, s.status !== "assigned" && { backgroundColor: color.successSoft }]}>
                <Text style={[st.seqText, s.status !== "assigned" && { color: color.success }]}>{s.status === "assigned" ? s.stop_seq : "✓"}</Text>
              </View>
              <View style={{ flex: 1 }}>
                <Text style={st.stopName}>{nm(app.language, s.customer_name, s.customer_aliases)}</Text>
                <Text style={st.meta}>{s.order_code} · {formatInr(s.invoice_paise)}</Text>
              </View>
              <Pill tone={meta.tone} label={meta.label} />
            </Pressable>
          );
        })}
      </View>

      {drivers && drivers.length > 1 && (
        <View style={{ gap: space.sm }}>
          <Label>{t(app.language, "switchDriver")}</Label>
          <View style={st.chips}>
            {drivers.map((d) => (
              <Pressable key={d.id} onPress={() => setDriver(d)} style={[st.chip, d.id === driver.id && st.chipOn]} accessibilityRole="button">
                <Text style={[st.chipText, d.id === driver.id && st.chipTextOn]}>{nm(app.language, d.name).split(" ")[0]}</Text>
              </Pressable>
            ))}
          </View>
          <Muted>{t(app.language, "switchHint")}</Muted>
        </View>
      )}
    </Screen>
  );
}

const st = StyleSheet.create({
  toast: { backgroundColor: "#ECFDF3", borderColor: "#12B76A", borderWidth: 1, borderRadius: 12, padding: 12, marginBottom: 12 },
  toastText: { color: "#05603A", fontWeight: "600" },
  headerDate: { color: "#D0D5DD", fontSize: font.caption },
  profile: { flexDirection: "row", alignItems: "center", gap: space.md },
  avatar: { width: 52, height: 52, borderRadius: 26, backgroundColor: color.accentSoft, alignItems: "center", justifyContent: "center" },
  avatarText: { color: color.accent, fontWeight: "800", fontSize: font.title },
  name: { fontSize: font.title, fontWeight: "800", color: color.ink },
  meta: { fontSize: font.body, color: color.muted },
  vehicle: { fontSize: font.body, color: color.ink, fontWeight: "700" },
  cash: { fontSize: font.title, fontWeight: "800", color: color.success },
  chips: { flexDirection: "row", flexWrap: "wrap", gap: space.sm },
  chip: { minHeight: touch.min, paddingHorizontal: space.lg, borderRadius: radius.pill, borderWidth: 1, borderColor: color.line, backgroundColor: color.card, justifyContent: "center" },
  chipOn: { backgroundColor: color.ink, borderColor: color.ink },
  chipText: { fontSize: font.body, color: color.ink, fontWeight: "600" },
  chipTextOn: { color: color.white },
  active: { gap: space.sm, borderColor: color.accent, borderWidth: 2 },
  activeTop: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  activeCustomer: { fontSize: font.heading, fontWeight: "800", color: color.ink, flex: 1 },
  expect: { fontSize: font.title, fontWeight: "700", color: color.ink, marginVertical: space.xs },
  allDone: { fontSize: font.bodyLg, fontWeight: "700", color: color.success },
  stop: { flexDirection: "row", alignItems: "center", gap: space.md, backgroundColor: color.card, borderRadius: radius.md, borderWidth: 1, borderColor: color.line, padding: space.md, minHeight: 64 },
  seq: { width: 36, height: 36, borderRadius: 18, backgroundColor: color.surface, alignItems: "center", justifyContent: "center" },
  seqText: { fontWeight: "800", color: color.inkSoft },
  stopName: { fontSize: font.bodyLg, fontWeight: "700", color: color.ink },
});
