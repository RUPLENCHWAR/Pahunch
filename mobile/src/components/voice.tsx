import { useEffect, useRef } from "react";
import { Animated, Easing, Platform, Pressable, StyleSheet, Text, View } from "react-native";

import type { Segment } from "../demo/scripts";
import { color, font, radius, space, touch } from "../theme";

const native = Platform.OS !== "web";

export type VoiceState = "idle" | "listening" | "thinking" | "speaking" | "paused";

/** The big microphone. Pulses while listening; tapping while the agent speaks = interrupt (barge-in). */
export function MicButton({ state, onPress }: { state: VoiceState; onPress: () => void }) {
  const pulse = useRef(new Animated.Value(0)).current;
  useEffect(() => {
    if (state !== "listening") {
      pulse.stopAnimation();
      pulse.setValue(0);
      return;
    }
    const loop = Animated.loop(Animated.timing(pulse, { toValue: 1, duration: 1400, easing: Easing.out(Easing.quad), useNativeDriver: native }));
    loop.start();
    return () => loop.stop();
  }, [state, pulse]);

  const label =
    state === "listening" ? "Listening – tap to stop" :
    state === "speaking" ? "Agent speaking – tap to interrupt" :
    state === "thinking" ? "Working…" :
    state === "paused" ? "Waiting for dispatcher" : "Tap and speak";
  const bg = state === "listening" ? color.danger : state === "speaking" ? color.info : state === "idle" ? color.accent : color.inkSoft;

  return (
    <View style={s.micWrap}>
      <View style={s.micStage}>
        {state === "listening" && (
          <Animated.View
            pointerEvents="none"
            style={[s.ring, { borderColor: bg, opacity: pulse.interpolate({ inputRange: [0, 1], outputRange: [0.6, 0] }), transform: [{ scale: pulse.interpolate({ inputRange: [0, 1], outputRange: [1, 1.6] }) }] }]}
          />
        )}
        <Pressable
          onPress={onPress}
          disabled={state === "thinking" || state === "paused"}
          accessibilityRole="button"
          accessibilityLabel={label}
          style={({ pressed }) => [s.mic, { backgroundColor: bg }, pressed && { transform: [{ scale: 0.96 }] }]}
        >
          <MicGlyph />
        </Pressable>
      </View>
      <Text style={s.micLabel} accessibilityLiveRegion="polite">{label}</Text>
    </View>
  );
}

function MicGlyph() {
  return (
    <View style={s.glyph} accessibilityElementsHidden importantForAccessibility="no-hide-descendants">
      <View style={s.glyphHead} />
      <View style={s.glyphCup} />
      <View style={s.glyphStem} />
    </View>
  );
}

/** Animated level meter shown while listening. */
export function AudioBars({ active }: { active: boolean }) {
  const bars = useRef([0, 1, 2, 3, 4, 5, 6].map(() => new Animated.Value(0.2))).current;
  useEffect(() => {
    if (!active) {
      bars.forEach((b) => b.setValue(0.2));
      return;
    }
    const loops = bars.map((b, i) =>
      Animated.loop(Animated.sequence([
        Animated.timing(b, { toValue: 0.35 + ((i * 37) % 60) / 100, duration: 260 + i * 40, useNativeDriver: native }),
        Animated.timing(b, { toValue: 0.15, duration: 240 + i * 30, useNativeDriver: native }),
      ])),
    );
    loops.forEach((l) => l.start());
    return () => loops.forEach((l) => l.stop());
  }, [active, bars]);
  return (
    <View style={s.bars} accessibilityLabel={active ? "Audio level" : undefined}>
      {bars.map((b, i) => <Animated.View key={i} style={[s.bar, { opacity: active ? 1 : 0.35, transform: [{ scaleY: b }] }]} />)}
    </View>
  );
}

/** Live transcript. Wrong words are struck through, the spoken correction is highlighted. */
export function TranscriptLine({ segments, revealed, role }: { segments: Segment[]; revealed: number; role: "driver" | "agent" }) {
  let remaining = revealed;
  return (
    <View style={[s.bubble, role === "agent" ? s.agentBubble : s.driverBubble]}>
      <Text style={s.bubbleWho}>{role === "agent" ? "Pahunch agent" : "You"}</Text>
      <Text style={[s.bubbleText, role === "agent" && { color: color.white }]}>
        {segments.map((seg, i) => {
          if (remaining <= 0) return null;
          const shown = seg.text.slice(0, remaining);
          remaining -= seg.text.length;
          const style = seg.kind === "wrong" ? s.wrong : seg.kind === "fix" ? s.fix : undefined;
          return <Text key={i} style={style}>{shown}</Text>;
        })}
        {revealed < segments.reduce((t, x) => t + x.text.length, 0) && <Text style={s.caret}>▍</Text>}
      </Text>
    </View>
  );
}

const s = StyleSheet.create({
  micWrap: { alignItems: "center", gap: space.md, paddingVertical: space.md },
  micStage: { width: touch.mic * 1.7, height: touch.mic * 1.7, alignItems: "center", justifyContent: "center" },
  ring: { position: "absolute", width: touch.mic, height: touch.mic, borderRadius: touch.mic / 2, borderWidth: 6 },
  mic: { width: touch.mic, height: touch.mic, borderRadius: touch.mic / 2, alignItems: "center", justifyContent: "center" },
  micLabel: { fontSize: font.bodyLg, fontWeight: "700", color: color.ink },
  glyph: { alignItems: "center" },
  glyphHead: { width: 28, height: 44, borderRadius: 14, backgroundColor: color.white },
  glyphCup: { width: 44, height: 22, borderBottomLeftRadius: 22, borderBottomRightRadius: 22, borderWidth: 4, borderTopWidth: 0, borderColor: color.white, marginTop: -14 },
  glyphStem: { width: 4, height: 10, backgroundColor: color.white },
  bars: { flexDirection: "row", gap: 6, height: 48, alignItems: "center", justifyContent: "center" },
  bar: { width: 8, height: 48, borderRadius: 4, backgroundColor: color.danger },
  bubble: { borderRadius: radius.lg, padding: space.lg, gap: 4 },
  driverBubble: { backgroundColor: color.card, borderWidth: 1, borderColor: color.line },
  agentBubble: { backgroundColor: color.ink },
  bubbleWho: { fontSize: 12, fontWeight: "700", color: color.muted, textTransform: "uppercase" },
  bubbleText: { fontSize: font.bodyLg, lineHeight: 26, color: color.ink },
  wrong: { textDecorationLine: "line-through", color: color.muted },
  fix: { backgroundColor: color.successSoft, color: color.success, fontWeight: "800" },
  caret: { color: color.accent },
});
