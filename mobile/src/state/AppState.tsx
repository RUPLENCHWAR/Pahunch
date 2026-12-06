import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from "react";

import type { Delivery, Driver, LanguageCode, Route, Stop } from "../../../contracts/src/api";

/** Screens of the driver app, in the order a delivery flows through them. */
export type ScreenName = "home" | "delivery" | "voice" | "live" | "summary" | "confirm" | "final";

export interface ScreenEntry {
  name: ScreenName;
}

interface AppState {
  driver: Driver | null;
  setDriver: (d: Driver) => void;
  language: LanguageCode;
  setLanguage: (l: LanguageCode) => void;
  route: Route | null;
  setRoute: (r: Route | null) => void;
  stop: Stop | null;            // the stop being worked on
  setStop: (s: Stop | null) => void;
  delivery: Delivery | null;    // the closure in progress (server copy)
  setDelivery: (d: Delivery | null) => void;
  stack: ScreenEntry[];
  push: (name: ScreenName) => void;
  back: () => void;
  goHome: () => void;
}

const Ctx = createContext<AppState | null>(null);

export function AppStateProvider({ children }: { children: ReactNode }) {
  const [driver, setDriverState] = useState<Driver | null>(null);
  const [language, setLanguage] = useState<LanguageCode>("hinglish");
  const [route, setRoute] = useState<Route | null>(null);
  const [stop, setStop] = useState<Stop | null>(null);
  const [delivery, setDelivery] = useState<Delivery | null>(null);
  const [stack, setStack] = useState<ScreenEntry[]>([{ name: "home" }]);

  const setDriver = useCallback((d: Driver) => {
    setDriverState(d);
    setLanguage(d.preferred_language);
    setRoute(null);
  }, []);
  const push = useCallback((name: ScreenName) => setStack((s) => [...s, { name }]), []);
  const back = useCallback(() => {
    setStack((s) => {
      const next = s.length > 1 ? s.slice(0, -1) : s;
      if (next[next.length - 1].name === "home") {
        // Leaving a delivery: forget it and reload the route so stop statuses are fresh.
        setDelivery(null);
        setStop(null);
        setRoute(null);
      }
      return next;
    });
  }, []);
  const goHome = useCallback(() => {
    setStack([{ name: "home" }]);
    setDelivery(null);
    setStop(null);
    setRoute(null); // forces a fresh route load
  }, []);

  const value = useMemo<AppState>(() => ({
    driver, setDriver, language, setLanguage, route, setRoute, stop, setStop, delivery, setDelivery, stack, push, back, goHome,
  }), [driver, setDriver, language, route, stop, delivery, stack, push, back, goHome]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useApp(): AppState {
  const v = useContext(Ctx);
  if (!v) throw new Error("useApp must be used inside AppStateProvider");
  return v;
}
