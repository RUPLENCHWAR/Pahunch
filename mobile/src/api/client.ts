import { Asset } from "expo-asset";
import { Platform } from "react-native";

import { apiGet, apiSend, ApiError, newIdempotencyKey } from "../../../contracts/src/api";
import type { AgentSession, Claim, Delivery, Driver, LanguageCode, ProposeDeliveryBody, Route } from "../../../contracts/src/api";
import { API_URL } from "../config";

/** DEMO MODE: a bundled, clearly labelled illustration stands in for the phone camera. */
async function demoPhotoForm(): Promise<FormData> {
  const asset = Asset.fromModule(require("../../assets/demo/damaged-carton.jpg"));
  await asset.downloadAsync();
  const uri = asset.localUri ?? asset.uri;
  const form = new FormData();
  if (Platform.OS === "web") {
    const blob = await (await fetch(uri)).blob();
    form.append("photo", new Blob([blob], { type: "image/jpeg" }), "damaged-carton.jpg");
  } else {
    // React Native's FormData accepts a file descriptor object.
    form.append("photo", { uri, name: "damaged-carton.jpg", type: "image/jpeg" } as unknown as Blob);
  }
  return form;
}

async function uploadClaimPhoto(claimId: string, driverId: string): Promise<Claim> {
  const res = await fetch(`${API_URL}/api/v1/claims/${claimId}/photo?driver_id=${driverId}`, {
    method: "POST",
    headers: { "Idempotency-Key": newIdempotencyKey("photo") },
    body: await demoPhotoForm(),
  });
  const body = await res.json();
  if (!res.ok) throw new ApiError(res.status, body?.error?.code ?? `HTTP_${res.status}`, body?.error?.message ?? "Upload failed", body?.correlation_id ?? null);
  return body as Claim;
}

/** Every call the driver app makes. Writes always carry an idempotency key (safe retries on 4G). */
export const api = {
  drivers: () => apiGet<Driver[]>(API_URL, "/api/v1/drivers"),
  startSession: (driverId: string, orderId: string, language: LanguageCode) =>
    apiSend<AgentSession>(API_URL, "POST", "/api/v1/agent/sessions", { driver_id: driverId, order_id: orderId, language, channel: "demo" }),
  session: (id: string) => apiGet<AgentSession>(API_URL, `/api/v1/agent/sessions/${id}`),
  endSession: (id: string) => apiSend<AgentSession>(API_URL, "POST", `/api/v1/agent/sessions/${id}/end`),
  uploadDemoPhoto: uploadClaimPhoto,
  route: (driverId: string) => apiGet<Route>(API_URL, `/api/v1/drivers/${driverId}/route`),
  delivery: (id: string) => apiGet<Delivery>(API_URL, `/api/v1/deliveries/${id}`),
  propose: (body: ProposeDeliveryBody) => apiSend<Delivery>(API_URL, "POST", "/api/v1/deliveries/propose", body),
  revise: (id: string, body: Partial<ProposeDeliveryBody>) => apiSend<Delivery>(API_URL, "PATCH", `/api/v1/deliveries/${id}`, body),
  confirm: (id: string) => apiSend<Delivery>(API_URL, "POST", `/api/v1/deliveries/${id}/confirm`),
  cancel: (id: string) => apiSend<Delivery>(API_URL, "POST", `/api/v1/deliveries/${id}/cancel`),
  deliveries: () => apiGet<Delivery[]>(API_URL, "/api/v1/deliveries"),
  undo: (id: string) => apiSend<Delivery>(API_URL, "POST", `/api/v1/deliveries/${id}/undo`),
};

export function errorText(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  return `Can't reach the server at ${API_URL}. Check your connection and try again.`;
}
