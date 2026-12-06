import type { ReactNode } from "react";
import { ActivityIndicator, Platform, Pressable, ScrollView, StyleSheet, Text, View, type ViewStyle } from "react-native";

import { color, font, radius, space, toneColors, touch, type Tone } from "../theme";
import { t } from "../i18n";
import { useApp } from "../state/AppState";

export function Screen({ title, onBack, right, children, footer }: {
  title: string;
  onBack?: () => void;
  right?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
}) {
  return (
    <View style={s.screen}>
      <View style={s.header}>
        {onBack ? (
          <Pressable onPress={onBack} style={s.back} accessibilityRole="button" accessibilityLabel="Back" hitSlop={8}>
            <Text style={s.backText}>‹</Text>
          </Pressable>
        ) : <View style={s.backSpacer} />}
        <Text style={s.title} numberOfLines={1} accessibilityRole="header">{title}</Text>
        <View style={s.right}>{right}</View>
      </View>
      <DemoBanner />
      <ScrollView contentContainerStyle={s.body} keyboardShouldPersistTaps="handled">{children}</ScrollView>
      {footer && <View style={s.footer}>{footer}</View>}
    </View>
  );
}

export function DemoBanner() {
  const { language } = useApp();
  return (
    <View style={s.demo} accessibilityRole="text">
      <Text style={s.demoText}>
        {t(language, "banner")}
      </Text>
    </View>
  );
}

export function Button({ label, onPress, variant = "primary", disabled, loading, style, accessibilityHint }: {
  label: string;
  onPress: () => void;
  variant?: "primary" | "secondary" | "danger" | "success";
  disabled?: boolean;
  loading?: boolean;
  style?: ViewStyle;
  accessibilityHint?: string;
}) {
  const v = variants[variant];
  return (
    <Pressable
      onPress={onPress}
      disabled={disabled || loading}
      accessibilityRole="button"
      accessibilityState={{ disabled: !!(disabled || loading), busy: !!loading }}
      accessibilityHint={accessibilityHint}
      style={({ pressed }) => [s.btn, { backgroundColor: v.bg, borderColor: v.border }, (disabled || loading) && s.btnDisabled, pressed && s.btnPressed, style]}
    >
      {loading ? <ActivityIndicator color={v.fg} /> : <Text style={[s.btnText, { color: v.fg }]}>{label}</Text>}
    </Pressable>
  );
}

const variants = {
  primary: { bg: color.accent, fg: color.white, border: color.accent },
  secondary: { bg: color.card, fg: color.ink, border: color.line },
  danger: { bg: color.card, fg: color.danger, border: "#F4C3B6" },
  success: { bg: color.success, fg: color.white, border: color.success },
};

export function Card({ children, style, tone }: { children: ReactNode; style?: ViewStyle; tone?: Tone }) {
  return <View style={[s.card, tone && { backgroundColor: toneColors[tone].bg, borderColor: toneColors[tone].bg }, style]}>{children}</View>;
}

export function Pill({ tone, label }: { tone: Tone; label: string }) {
  return (
    <View style={[s.pill, { backgroundColor: toneColors[tone].bg }]}>
      <Text style={[s.pillText, { color: toneColors[tone].fg }]}>{label}</Text>
    </View>
  );
}

export function Row({ label, value, strong, tone }: { label: string; value: string; strong?: boolean; tone?: Tone }) {
  return (
    <View style={s.row}>
      <Text style={s.rowLabel}>{label}</Text>
      <Text style={[s.rowValue, strong && s.rowStrong, tone && { color: toneColors[tone].fg }]}>{value}</Text>
    </View>
  );
}

export function Label({ children }: { children: ReactNode }) {
  return <Text style={s.label}>{children}</Text>;
}

export function Muted({ children, style }: { children: ReactNode; style?: object }) {
  return <Text style={[s.muted, style]}>{children}</Text>;
}

export function ErrorNote({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <Card tone="danger" style={{ gap: space.sm }}>
      <Text style={{ color: color.danger, fontSize: font.body, fontWeight: "600" }} accessibilityRole="alert">{message}</Text>
      {onRetry && <Button label="Try again" variant="secondary" onPress={onRetry} />}
    </Card>
  );
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <View style={s.loading} accessibilityLiveRegion="polite">
      <ActivityIndicator color={color.accent} />
      <Text style={s.muted}>{label}</Text>
    </View>
  );
}

const shadow = Platform.select<ViewStyle>({
  web: { boxShadow: "0 1px 2px rgba(16,24,40,.06)" } as ViewStyle,
  default: { elevation: 1 },
});

const s = StyleSheet.create({
  screen: { flex: 1, backgroundColor: color.surface, maxWidth: 520, width: "100%", alignSelf: "center" },
  header: { flexDirection: "row", alignItems: "center", paddingHorizontal: space.md, paddingTop: Platform.OS === "web" ? space.md : 48, paddingBottom: space.md, backgroundColor: color.ink },
  back: { width: touch.min, height: touch.min, alignItems: "center", justifyContent: "center" },
  backText: { color: color.white, fontSize: 34, lineHeight: 36, marginTop: -4 },
  backSpacer: { width: space.sm },
  title: { flex: 1, color: color.white, fontSize: font.title, fontWeight: "700" },
  right: { minWidth: touch.min, alignItems: "flex-end" },
  demo: { backgroundColor: color.infoSoft, paddingHorizontal: space.lg, paddingVertical: 6 },
  demoText: { color: color.info, fontSize: 12 },
  demoStrong: { fontWeight: "800" },
  body: { padding: space.lg, gap: space.lg, paddingBottom: space.xxl },
  footer: { padding: space.lg, gap: space.sm, borderTopWidth: 1, borderTopColor: color.line, backgroundColor: color.card },
  btn: { minHeight: touch.primary, borderRadius: radius.md, borderWidth: 1, alignItems: "center", justifyContent: "center", paddingHorizontal: space.lg },
  btnText: { fontSize: font.bodyLg, fontWeight: "700" },
  btnDisabled: { opacity: 0.5 },
  btnPressed: { opacity: 0.85, transform: [{ scale: 0.99 }] },
  card: { backgroundColor: color.card, borderRadius: radius.lg, borderWidth: 1, borderColor: color.line, padding: space.lg, ...shadow },
  pill: { alignSelf: "flex-start", borderRadius: radius.pill, paddingHorizontal: 12, paddingVertical: 4 },
  pillText: { fontSize: font.caption, fontWeight: "700" },
  row: { flexDirection: "row", justifyContent: "space-between", alignItems: "baseline", paddingVertical: 10, borderBottomWidth: 1, borderBottomColor: color.line },
  rowLabel: { fontSize: font.body, color: color.inkSoft },
  rowValue: { fontSize: font.bodyLg, color: color.ink, fontWeight: "600", fontVariant: ["tabular-nums"] },
  rowStrong: { fontSize: font.title, fontWeight: "800" },
  label: { fontSize: font.caption, color: color.muted, fontWeight: "700", textTransform: "uppercase", letterSpacing: 0.4 },
  muted: { fontSize: font.body, color: color.muted },
  loading: { flexDirection: "row", gap: space.md, alignItems: "center", padding: space.lg },
});
