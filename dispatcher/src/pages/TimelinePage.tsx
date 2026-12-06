import { useState } from "react";

import type { AuditEvent } from "../../../contracts/src/api";
import { Timeline } from "../components/Timeline";
import { Card, PageHeader } from "../components/ui";
import { useResource } from "../lib/api";
import { useDrivers } from "../lib/drivers";
import { useLive } from "../lib/live-context";

const FILTERS: { key: "all" | AuditEvent["actor_type"]; label: string }[] = [
  { key: "all", label: "Everything" },
  { key: "driver", label: "Drivers" },
  { key: "system", label: "Rules engine" },
  { key: "dispatcher", label: "Dispatchers" },
  { key: "provider", label: "Sandbox systems" },
];

export function TimelinePage() {
  const { events, connection } = useLive();
  const { names } = useDrivers();
  const audit = useResource<{ ok: boolean; events: number; first_broken_event_id: number | null }>("/api/v1/audit/verify");
  const [filter, setFilter] = useState<(typeof FILTERS)[number]["key"]>("all");
  const shown = filter === "all" ? events : events.filter((e) => e.actor_type === filter);

  return (
    <>
      <PageHeader
        title="Live agent action timeline"
        subtitle={connection === "live" ? "Streaming live from every driver" : "Reconnecting to the live feed…"}
        actions={audit.result.state === "ready" && (
          <span className={`audit ${audit.result.data.ok ? "ok" : "bad"}`} title="Every event is hash-chained to the previous one">
            {audit.result.data.ok ? `✓ Audit chain intact · ${audit.result.data.events} events` : `✗ Audit chain broken at event ${audit.result.data.first_broken_event_id}`}
          </span>
        )}
      />
      <div className="tabs" role="tablist" aria-label="Filter by actor">
        {FILTERS.map((f) => (
          <button key={f.key} role="tab" aria-selected={filter === f.key} className={filter === f.key ? "tab active" : "tab"} onClick={() => setFilter(f.key)}>
            {f.label}
          </button>
        ))}
      </div>
      <Card>
        <Timeline events={shown} driverNames={names} />
      </Card>
    </>
  );
}
