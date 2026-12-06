import { useEffect, useRef, useState, type ReactNode } from "react";

import type { DispatcherSocketMessage } from "../../../contracts/src/api";
import { API_URL } from "./api";
import { LiveContext, type LiveState } from "./live-context";

const WS_URL = API_URL.replace(/^http/, "ws") + "/ws/dispatcher";

/** One WebSocket to /ws/dispatcher for the whole console, with automatic reconnect. */
export function LiveProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<LiveState>({ events: [], version: 0, connection: "connecting" });
  const retry = useRef(0);

  useEffect(() => {
    let ws: WebSocket | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let closed = false;

    const connect = () => {
      ws = new WebSocket(WS_URL);
      ws.onopen = () => {
        retry.current = 0;
        setState((s) => ({ ...s, connection: "live" }));
      };
      ws.onmessage = (msg) => {
        const data = JSON.parse(String(msg.data)) as DispatcherSocketMessage;
        setState((s) => {
          if (data.type === "history") {
            return { ...s, events: [...data.events].reverse(), version: s.version + 1 };
          }
          return { ...s, events: [data.event, ...s.events].slice(0, 300), version: s.version + 1 };
        });
      };
      ws.onclose = () => {
        if (closed) return;
        setState((s) => ({ ...s, connection: "offline" }));
        retry.current = Math.min(retry.current + 1, 5);
        timer = setTimeout(connect, 1000 * retry.current);
      };
    };
    connect();
    return () => {
      closed = true;
      if (timer) clearTimeout(timer);
      ws?.close();
    };
  }, []);

  return <LiveContext.Provider value={state}>{children}</LiveContext.Provider>;
}
