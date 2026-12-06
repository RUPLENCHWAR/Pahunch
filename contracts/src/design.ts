/**
 * Pahunch design system – one source of truth for both apps.
 * The dispatcher turns these into CSS variables; the driver app uses them in StyleSheets.
 * Palette: deep ink for structure, one blue accent for actions, semantic colours only for status.
 */

export const color = {
  ink: "#101828",        // primary text, dark surfaces
  inkSoft: "#344054",    // secondary text
  muted: "#667085",      // captions, labels
  line: "#E4E7EC",       // borders, dividers
  surface: "#F5F7FA",    // page background
  card: "#FFFFFF",       // cards
  accent: "#2156E8",     // primary actions, links, focus
  accentSoft: "#E8EEFD",
  success: "#12805C",
  successSoft: "#E3F5EE",
  warning: "#B54708",
  warningSoft: "#FEF0E1",
  danger: "#C4320A",
  dangerSoft: "#FDEBE6",
  info: "#5925DC",
  infoSoft: "#EFEAFD",
  white: "#FFFFFF",
} as const;

export const space = { xs: 4, sm: 8, md: 12, lg: 16, xl: 24, xxl: 32 } as const;
export const radius = { sm: 8, md: 12, lg: 16, pill: 999 } as const;

/** Type scale (px). Body never below 15 on mobile, 14 on desktop. */
export const font = {
  caption: 13,
  body: 15,
  bodyLg: 17,
  title: 20,
  heading: 24,
  display: 32,
  numeral: 40,
} as const;

/** Minimum touch target for the driver app (Android guideline is 48 dp). */
export const touch = { min: 48, primary: 56, mic: 132 } as const;

export type Tone = "neutral" | "accent" | "success" | "warning" | "danger" | "info";

export const toneColors: Record<Tone, { fg: string; bg: string }> = {
  neutral: { fg: color.inkSoft, bg: color.surface },
  accent: { fg: color.accent, bg: color.accentSoft },
  success: { fg: color.success, bg: color.successSoft },
  warning: { fg: color.warning, bg: color.warningSoft },
  danger: { fg: color.danger, bg: color.dangerSoft },
  info: { fg: color.info, bg: color.infoSoft },
};

/** CSS custom properties for web apps: `--pa-ink`, `--pa-accent`, … */
export function cssVariables(): Record<string, string> {
  const vars: Record<string, string> = {};
  for (const [k, v] of Object.entries(color)) vars[`--pa-${k.replace(/[A-Z]/g, (m) => `-${m.toLowerCase()}`)}`] = v;
  for (const [k, v] of Object.entries(space)) vars[`--pa-space-${k}`] = `${v}px`;
  for (const [k, v] of Object.entries(radius)) vars[`--pa-radius-${k}`] = `${v}px`;
  return vars;
}
