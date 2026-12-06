import { useEffect, useMemo, useRef, useState } from "react";
import { StyleSheet, Text, View } from "react-native";

import type { Segment } from "../demo/scripts";
import { agentLine, scriptFor } from "../demo/scripts";
import { api, errorText } from "../api/client";
import { AudioBars, MicButton, TranscriptLine, type VoiceState } from "../components/voice";
import { Button, Card, ErrorNote, Muted, Pill, Screen } from "../components/ui";
import { LANGUAGES } from "../../../contracts/src/status";
import { useApp } from "../state/AppState";
import { color, font, space } from "../theme";

const CHAR_MS = 28; // reveal speed of the simulated transcript

/** Screens 3–5 – voice assistant, listening state and live transcript with visible corrections. */
export function VoiceScreen() {
  const app = useApp();
  const stop = app.stop!;
  // Only a closure for THIS stop counts (never a leftover from another stop).
  const current = app.delivery && app.delivery.order_id === stop.order_id ? app.delivery : null;
  const script = useMemo(() => scriptFor(stop, app.language), [stop, app.language]);
  const driverLen = script.segments.reduce((t, s) => t + s.text.length, 0);

  const [state, setState] = useState<VoiceState>("idle");
  const [revealed, setRevealed] = useState(0);
  const [agent, setAgent] = useState<{ text: string; shown: number } | null>(null);
  const [correctionShown, setCorrectionShown] = useState(false);
  const [backendMs, setBackendMs] = useState<number | null>(null);
  const [interrupted, setInterrupted] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);

  const clear = () => { if (timer.current) clearInterval(timer.current); timer.current = null; };
  useEffect(() => clear, []);

  // Listening: reveal the driver's words; at the correction point flag it.
  useEffect(() => {
    if (state !== "listening") return;
    clear();
    timer.current = setInterval(() => {
      setRevealed((r) => {
        const next = Math.min(r + 2, driverLen);
        if (next >= driverLen) { clear(); setState("thinking"); }
        return next;
      });
    }, CHAR_MS);
    return clear;
  }, [state, driverLen]);

  useEffect(() => {
    if (!script.correction) return;
    const fixAt = script.segments.findIndex((s) => s.kind === "fix");
    const before = script.segments.slice(0, fixAt + 1).reduce((t, s) => t + s.text.length, 0);
    if (revealed >= before) setCorrectionShown(true);
  }, [revealed, script]);

  // Thinking: send what was understood to the real backend (rules, approvals, ledger are genuine).
  useEffect(() => {
    if (state !== "thinking") return;
    let live = true;
    const started = Date.now();
    (async () => {
      try {
        // Every conversation is an agent session, so its steps are logged and it can pause for approvals.
        const session = await api.startSession(app.driver!.id, stop.order_id, app.language);
        let d = await api.propose({ driver_id: app.driver!.id, order_id: stop.order_id, session_id: session.id,
                                    confidence: script.confidence, ...script.propose });
        if (script.revise) d = await api.revise(d.id, script.revise);
        if (!live) return;
        setBackendMs(Date.now() - started);
        app.setDelivery(d);
        setAgent({ text: agentLine(app.language, d, stop.lines[0]?.unit ?? "carton"), shown: 0 });
        setState("speaking");
      } catch (e) {
        if (live) { setError(errorText(e)); setState("idle"); }
      }
    })();
    return () => { live = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state]);

  // Speaking: reveal the agent's reply.
  useEffect(() => {
    if (state !== "speaking" || !agent) return;
    clear();
    timer.current = setInterval(() => {
      setAgent((a) => {
        if (!a) return a;
        const shown = Math.min(a.shown + 2, a.text.length);
        if (shown >= a.text.length) { clear(); setState("idle"); }
        return { ...a, shown };
      });
    }, CHAR_MS);
    return clear;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state]);

  const onMic = () => {
    setError(null);
    if (state === "idle" && !current) { setRevealed(0); setState("listening"); return; }
    if (state === "listening") { clear(); setRevealed(driverLen); setState("thinking"); return; }     // driver stops talking
    if (state === "speaking") { clear(); setInterrupted(true); setState("idle"); return; }            // barge-in
    if (state === "idle" && current) app.push("summary");
  };

  const lang = LANGUAGES.find((l) => l.code === app.language);
  const agentSegments: Segment[] = agent ? [{ text: agent.text }] : [];

  return (
    <Screen
      title="Voice assistant"
      onBack={state === "listening" || state === "thinking" ? undefined : app.back}
      right={<Pill tone="info" label={lang?.label ?? ""} />}
      footer={current && state === "idle" ? <Button label="Review delivery summary" onPress={() => app.push("summary")} /> : undefined}
    >
      <Card style={{ gap: 4 }}>
        <Text style={st.stopName}>{stop.customer_name}</Text>
        <Text style={st.meta}>{stop.order_code} · {stop.ordered_qty} {stop.lines[0]?.unit}s · collect ₹{(stop.invoice_paise / 100).toLocaleString("en-IN")}</Text>
      </Card>

      <MicButton state={state} onPress={onMic} />
      <AudioBars active={state === "listening"} />

      {script.fallbackFrom && <Muted style={{ textAlign: "center" }}>Demo script for this stop is in Hinglish.</Muted>}
      {state === "idle" && revealed === 0 && !error && (
        <Muted style={{ textAlign: "center" }}>Tap the microphone. In demo mode a scripted driver sentence plays as if spoken in {lang?.english}.</Muted>
      )}

      {revealed > 0 && <TranscriptLine segments={script.segments} revealed={revealed} role="driver" />}

      {correctionShown && script.correction && (
        <View style={st.correction} accessibilityLiveRegion="polite">
          <Text style={st.correctionText}>↺ Correction understood: {script.correction.from} → {script.correction.to}</Text>
        </View>
      )}

      {state === "thinking" && <Muted style={{ textAlign: "center" }}>Checking against invoice and rules…</Muted>}
      {agent && <TranscriptLine segments={agentSegments} revealed={agent.shown} role="agent" />}
      {interrupted && <Muted style={{ textAlign: "center" }}>You interrupted the agent – it stopped speaking.</Muted>}

      {backendMs !== null && (
        <View style={st.latency}>
          <Text style={st.latencyText}>⚡ Backend {backendMs} ms</Text>
          <Text style={st.latencyNote}>Voice latency is measured once Gemini Live is connected</Text>
        </View>
      )}
      {error && <ErrorNote message={error} onRetry={() => { setError(null); setState("thinking"); }} />}
    </Screen>
  );
}

const st = StyleSheet.create({
  stopName: { fontSize: font.title, fontWeight: "800", color: color.ink },
  meta: { fontSize: font.body, color: color.muted },
  correction: { alignSelf: "center", backgroundColor: color.successSoft, borderRadius: 999, paddingHorizontal: space.lg, paddingVertical: 8 },
  correctionText: { color: color.success, fontWeight: "800", fontSize: font.body },
  latency: { alignItems: "center", gap: 2 },
  latencyText: { fontSize: font.body, fontWeight: "800", color: color.success },
  latencyNote: { fontSize: 12, color: color.muted },
});
