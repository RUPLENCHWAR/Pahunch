import { createContext, useContext } from "react";

import type { AuditEvent } from "../../../contracts/src/api";

export type Connection = "connecting" | "live" | "offline";

export interface LiveState {
  events: AuditEvent[];      // newest first, capped
  version: number;           // bumps on every event – screens refetch on change
  connection: Connection;
}

export const LiveContext = createContext<LiveState>({ events: [], version: 0, connection: "connecting" });

export function useLive(): LiveState {
  return useContext(LiveContext);
}
