import { Link } from "react-router-dom";

import type { AuditEvent } from "../../../contracts/src/api";
import type { Tone } from "../../../contracts/src/design";
import { describeEvent } from "../../../contracts/src/status";
import { clock } from "../lib/format";
import { Empty } from "./ui";

const ACTOR_LABEL: Record<AuditEvent["actor_type"], string> = {
  driver: "Driver",
  agent: "Agent",
  dispatcher: "Dispatcher",
  system: "Rules engine",
  provider: "Sandbox system",
};

function tone(e: AuditEvent): Tone {
  if (e.action.startsWith("approval.requested")) return "info";
  if (e.action.endsWith("rejected") || e.action.includes("reversal") || e.action.endsWith("undone")) return "danger";
  if (e.action.endsWith("committed") || e.action.endsWith("approved") || e.action.includes("payment_received")) return "success";
  if (e.action.startsWith("ledger") || e.action.startsWith("upi")) return "accent";
  return "neutral";
}

export function Timeline({ events, driverNames, compact = false }: {
  events: AuditEvent[];
  driverNames: Record<string, string>;
  compact?: boolean;
}) {
  if (events.length === 0) {
    return <Empty title="No activity yet">Actions from drivers, the rules engine and sandbox systems will stream here live.</Empty>;
  }
  return (
    <ol className={`timeline${compact ? " compact" : ""}`} aria-live="polite">
      {events.map((e) => {
        const who = e.actor_type === "driver" && e.actor_id ? driverNames[e.actor_id] ?? "Driver" : ACTOR_LABEL[e.actor_type];
        const deliveryId = e.entity_type === "delivery" ? e.entity_id : typeof e.payload.delivery_id === "string" ? e.payload.delivery_id : null;
        return (
          <li key={e.id} className={`tl-item tl-${tone(e)}`}>
            <span className="tl-dot" aria-hidden />
            <div className="tl-body">
              <div className="tl-text">{describeEvent(e.action, e.payload)}</div>
              <div className="tl-meta">
                <span>{clock(e.ts)}</span>
                <span>· {who}</span>
                {!compact && <code>{e.action}</code>}
                {deliveryId && <Link to={`/deliveries/${deliveryId}`}>open</Link>}
              </div>
            </div>
          </li>
        );
      })}
    </ol>
  );
}
