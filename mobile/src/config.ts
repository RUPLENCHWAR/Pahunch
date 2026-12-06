/**
 * Runtime configuration. Only public values live here – the Gemini key never reaches the app.
 * Set EXPO_PUBLIC_API_URL to the backend URL (your laptop's LAN IP in dev, Cloud Run URL later).
 */
const configured = process.env.EXPO_PUBLIC_API_URL ?? "http://localhost:8000";
// "same-origin": the app is served by the backend itself (Cloud Run /app/), so call the page's own host.
export const API_URL: string =
  configured === "same-origin" && typeof window !== "undefined" ? window.location.origin : configured;
