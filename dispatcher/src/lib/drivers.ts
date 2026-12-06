import { useMemo } from "react";

import type { Driver } from "../../../contracts/src/api";
import { useResource } from "./api";

export function useDrivers(): { drivers: Driver[]; names: Record<string, string> } {
  const { result } = useResource<Driver[]>("/api/v1/drivers");
  return useMemo(() => {
    const drivers = result.state === "ready" ? result.data : [];
    return { drivers, names: Object.fromEntries(drivers.map((d) => [d.id, d.name])) };
  }, [result]);
}
