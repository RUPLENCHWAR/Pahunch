import { useCallback, useEffect, useState } from "react";

import { apiGet, apiSend, ApiError } from "../../../contracts/src/api";
import { useLive } from "./live-context";

// "same-origin" = the dashboard is served by the backend itself (Cloud Run deployment): talk to wherever it came from.
const RAW_API_URL: string = import.meta.env.VITE_API_URL ?? "http://localhost:8000";
export const API_URL: string = RAW_API_URL === "same-origin" ? window.location.origin : RAW_API_URL;

export type Loadable<T> =
  | { state: "loading" }
  | { state: "ready"; data: T }
  | { state: "error"; message: string };

export function errorMessage(err: unknown): string {
  if (err instanceof ApiError) return err.message;
  return `Can't reach the server at ${API_URL}`;
}

/**
 * GET a resource and refetch automatically whenever a live event arrives,
 * so every screen stays in sync with the driver app without manual refresh.
 */
export function useResource<T>(path: string | null): { result: Loadable<T>; reload: () => void } {
  const { version } = useLive();
  const [result, setResult] = useState<Loadable<T>>({ state: "loading" });
  const [nonce, setNonce] = useState(0);

  useEffect(() => {
    if (!path) return;
    const ctrl = new AbortController();
    apiGet<T>(API_URL, path, ctrl.signal)
      .then((data) => setResult({ state: "ready", data }))
      .catch((err: unknown) => {
        if (!ctrl.signal.aborted) setResult({ state: "error", message: errorMessage(err) });
      });
    return () => ctrl.abort();
  }, [path, version, nonce]);

  const reload = useCallback(() => setNonce((n) => n + 1), []);
  return { result, reload };
}

export function post<T>(path: string, body?: unknown): Promise<T> {
  return apiSend<T>(API_URL, "POST", path, body);
}
