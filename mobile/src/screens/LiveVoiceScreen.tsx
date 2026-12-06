import { useCallback, useEffect, useRef, useState } from "react";
import { Pressable, StyleSheet, Text, TextInput, View } from "react-native";

import { formatInr, type Delivery } from "../../../contracts/src/api";
import { api, errorText } from "../api/client";
import { Button, Card, ErrorNote, Label, Muted, Pill, Row, Screen } from "../components/ui";
import { useApp } from "../state/AppState";
import { color, font, radius, space } from "../theme";
import { LiveVoice, type LiveEvent } from "../voice/liveVoice";
import { nm, t } from "../i18n";
import { unitWord } from "../demo/scripts";

type Line = { role: "driver" | "agent" | "sys"; text: string; open: boolean };
const STATUS_LABEL: Record<string, string> = {
  needs_clarification: "Needs a clearer answer", pending_confirmation: "Waiting for your “haan”",
  pending_approval: "Waiting for the dispatcher", committed: "Saved", undone: "Undone", rejected: "Rejected by dispatcher",
  cancelled: "Cancelled", expired: "Approval timed out",
};

/** Live voice with Gemini: real microphone, real agent, real backend. The driver just talks. */
export function LiveVoiceScreen() {
  const app = useApp();
  const stop = app.stop!;
  const L = (k: string, v: Record<string, string | number> = {}) => t(app.language, k, v);
  const [state, setState] = useState<"idle" | "connecting" | "live" | "ended">("idle");
  const [lines, setLines] = useState<Line[]>([]);
  const [level, setLevel] = useState(0);
  const [agentTalking, setAgentTalking] = useState(false);
  const [muted, setMuted] = useState(false);
  const [lastMs, setLastMs] = useState<number | null>(null);
  const [steps, setSteps] = useState<string[]>([]);
  const [delivery, setDelivery] = useState<Delivery | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [typed, setTyped] = useState("");
  const [now, setNow] = useState(Date.now());
  const voice = useRef<LiveVoice | null>(null);
  const deliveryId = useRef<string | null>(null);

  const add = useCallback((role: Line["role"], text: string) => {
    setLines((ls) => {
      const last = ls[ls.length - 1];
      if (last && last.role === role && last.open && role !== "sys") return [...ls.slice(0, -1), { ...last, text: last.text + text }];
      return [...ls.map((l) => ({ ...l, open: false })), { role, text, open: role !== "sys" }];
    });
  }, []);

  const onEvent = useCallback((e: LiveEvent) => {
    switch (e.type) {
      case "ready": setState("live"); add("sys", L("connected", { ms: e.connect_ms })); break;
      case "transcript": add(e.role, e.text); break;
      case "turn_complete": setLines((ls) => ls.map((l) => ({ ...l, open: false }))); break;
      case "interrupted": add("sys", L("interrupted")); break;
      case "latency": setLastMs(e.first_audio_ms); break;
      case "tool_call": setSteps((s) => [...s.slice(-5), L(`step_${e.name}`)]); break;
      case "delivery": if (e.delivery?.delivery_id) deliveryId.current = e.delivery.delivery_id; break;
      case "workflow_update": add("sys", `${e.order} → ${L(`st_${e.status}`)}${e.by ? ` (${e.by})` : ""}`); break;
      case "reconnecting": add("sys", L("reconnecting")); break;
      case "resumed": add("sys", L("reconnected")); break;
      case "error": add("sys", `${e.message}`); break;
      case "closed": setState((s) => (s === "idle" ? s : "ended")); break;
    }
  }, [add]);

  // Follow the closure for this stop on the server (status, read-back, approval, undo window).
  useEffect(() => {
    if (state === "idle") return;
    const t = setInterval(async () => {
      try {
        let d: Delivery | null = null;
        if (deliveryId.current) d = await api.delivery(deliveryId.current);
        else {
          const mine = (await api.deliveries()).filter((x) => x.order_id === stop.order_id);
          d = mine.sort((a, b) => b.created_at.localeCompare(a.created_at))[0] ?? null;
          if (d && Date.parse(d.created_at) < startedAt.current) d = null;   // ignore closures from before this call
        }
        if (d) { setDelivery(d); app.setDelivery(d); }
      } catch { /* keep polling */ }
      setNow(Date.now());
    }, 1500);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state, stop.order_id]);
  const startedAt = useRef(Date.now());

  useEffect(() => () => voice.current?.stop(), []);

  const start = async () => {
    setError(null); setState("connecting"); setLines([]); setSteps([]); startedAt.current = Date.now() - 2000;
    const v = new LiveVoice(onEvent, setLevel, setAgentTalking);
    voice.current = v;
    try {
      await v.start(app.driver!.id, app.language);
    } catch (e) {
      v.stop(); voice.current = null; setState("idle");
      setError(e instanceof Error && /Permission|NotAllowed/i.test(e.name + e.message)
        ? L("micBlocked")
        : errorText(e));
    }
  };
  const end = () => { voice.current?.stop(); voice.current = null; setState("ended"); };
  const toggleMute = () => { if (voice.current) { voice.current.muted = !muted; setMuted(!muted); } };
  const undo = async () => {
    if (!delivery) return;
    try { const d = await api.undo(delivery.id); setDelivery(d); app.setDelivery(d); } catch (e) { setError(errorText(e)); }
  };
  const sendTyped = () => { if (typed.trim()) { voice.current?.sendText(typed.trim()); setTyped(""); } };

  // Server clock decides the window; refreshed every 1.5 s by the poll above.
  const undoLeft = delivery?.status === "committed" ? (delivery.undo_seconds_left ?? 0) : 0;
  void now;

  return (
    <Screen title={nm(app.language, stop.customer_name, stop.customer_aliases)} onBack={() => { end(); app.back(); }}
      footer={
        state === "idle" || state === "ended" ? (
          <>
            <Button label={state === "ended" ? L("talkAgain") : L("startTalking")} onPress={start} />
            {state === "ended" && <Button label={L("backToRoute")} variant="secondary" onPress={() => { app.setRoute(null); app.goHome(); }} />}
          </>
        ) : (
          <View style={st.controls}>
            <Button label={muted ? L("unmute") : L("mute")} variant="secondary" onPress={toggleMute} style={{ flex: 1 }} />
            <Button label={L("endCall")} variant="secondary" onPress={end} style={{ flex: 1 }} />
          </View>
        )
      }>
      {error && <ErrorNote message={error} />}

      <Card style={st.hero}>
        <View style={[st.orb, agentTalking ? st.orbAgent : state === "live" ? { transform: [{ scale: 1 + Math.min(level * 6, 0.5) }] } : null]}>
          <Text style={st.orbIcon}>{agentTalking ? "🔊" : state === "live" ? (muted ? "🔇" : "🎤") : "🎙️"}</Text>
        </View>
        <Text style={st.heroText}>
          {state === "idle" ? L("sayAll", { qty: `${stop.ordered_qty} ${unitWord(app.language, stop.lines[0]?.unit ?? "carton")}` })
            : state === "connecting" ? L("connecting")
            : state === "ended" ? L("callEnded")
            : agentTalking ? L("agentSpeaking") : muted ? L("micMuted") : L("listening")}
        </Text>
        {lastMs !== null && <Muted>{L("replyMs", { ms: lastMs })}</Muted>}
      </Card>

      {steps.length > 0 && (
        <View style={st.steps}>{steps.map((s, i) => <Pill key={i} tone="neutral" label={`✓ ${s}`} />)}</View>
      )}

      {lines.length > 0 && (
        <Card style={{ gap: space.sm }}>
          {lines.map((l, i) => (
            <Text key={i} style={l.role === "driver" ? st.driver : l.role === "agent" ? st.agent : st.sys}>
              {l.role === "driver" ? `${L("you")}: ` : l.role === "agent" ? "Pahunch: " : ""}{l.text}
            </Text>
          ))}
        </Card>
      )}

      {state === "live" && (
        <View style={st.typeRow}>
          <TextInput value={typed} onChangeText={setTyped} placeholder={L("typeHere")} style={st.input}
            onSubmitEditing={sendTyped} returnKeyType="send" />
          <Pressable onPress={sendTyped} style={st.send} accessibilityRole="button"><Text style={st.sendText}>{L("send")}</Text></Pressable>
        </View>
      )}

      {delivery && (
        <Card tone={delivery.status === "committed" ? "accent" : undefined} style={{ gap: space.xs }}>
          <View style={st.rowTop}>
            <Label>{delivery.order_code}</Label>
            <Pill tone={delivery.status === "committed" ? "success" : delivery.status === "pending_approval" ? "warning" : "neutral"}
              label={L(`st_${delivery.status}`)} />
          </View>
          <Row label={L("delivered")} value={L("ofTotal", { a: delivery.delivered_qty, b: delivery.ordered_qty })} strong />
          <Row label={L("damaged")} value={String(delivery.damaged_qty)} />
          <Row label={L("cash")} value={formatInr(delivery.cash_paise)} />
          {delivery.upi_paise > 0 && <Row label={delivery.upi_mode === "at_shop" ? L("upiAtShop") : delivery.upi_link?.status === "paid" ? L("upiPaid") : L("upiLink")} value={formatInr(delivery.upi_paise)} />}
          {delivery.short_paise > 0 && <Row label={L("short")} value={formatInr(delivery.short_paise)} tone="warning" />}
          {(delivery as Delivery & { final_summary?: string | null }).final_summary ? <Muted>{(delivery as Delivery & { final_summary?: string | null }).final_summary}</Muted> : delivery.read_back ? <Muted>{delivery.read_back}</Muted> : null}
          {undoLeft > 0 && <Button label={L("undo", { s: undoLeft })} variant="secondary" onPress={undo} />}
          {delivery.status === "undone" && delivery.undo_summary ? <Muted>{delivery.undo_summary}</Muted> : null}
        </Card>
      )}
    </Screen>
  );
}

const STEP_LABEL: Record<string, string> = {
  get_order_details: "Order found", validate_delivery: "Invoice checked", close_delivery: "Delivery recorded",
  undo_delivery_transaction: "Undo", get_company_policy: "Policy checked", request_damage_photo: "Photo requested",
};

const st = StyleSheet.create({
  hero: { alignItems: "center", gap: space.sm, paddingVertical: space.lg },
  orb: { width: 120, height: 120, borderRadius: 60, backgroundColor: color.accentSoft, alignItems: "center", justifyContent: "center" },
  orbAgent: { backgroundColor: "#DCFCE7" },
  orbIcon: { fontSize: 48 },
  heroText: { fontSize: font.body, color: color.ink, textAlign: "center", fontWeight: "600" },
  steps: { flexDirection: "row", flexWrap: "wrap", gap: space.xs },
  driver: { fontSize: font.body, color: color.ink, fontWeight: "600" },
  agent: { fontSize: font.body, color: color.accent },
  sys: { fontSize: font.caption, color: color.muted, fontStyle: "italic" },
  controls: { flexDirection: "row", gap: space.sm },
  rowTop: { flexDirection: "row", justifyContent: "space-between", alignItems: "center" },
  typeRow: { flexDirection: "row", gap: space.sm, alignItems: "center" },
  input: { flex: 1, borderWidth: 1, borderColor: color.line, borderRadius: radius.md, padding: space.sm, fontSize: font.body, backgroundColor: "#fff" },
  send: { paddingHorizontal: space.md, paddingVertical: space.sm, backgroundColor: color.accent, borderRadius: radius.md },
  sendText: { color: "#fff", fontWeight: "700" },
});
