import { useState } from "react";
import { UpiLinks } from "../components/UpiLinks";
import { Link } from "react-router-dom";

import type { Approval, Delivery, ReconciliationRow } from "../../../contracts/src/api";
import { ApprovalCard } from "../components/ApprovalCard";
import { Timeline } from "../components/Timeline";
import { Card, Empty, ErrorBox, Kpi, Loading, PageHeader } from "../components/ui";
import { useResource } from "../lib/api";
import { useDrivers } from "../lib/drivers";
import { formatInr } from "../lib/format";
import { useLive } from "../lib/live-context";
import { computeMetrics, percent } from "../lib/metrics";

export function Overview() {
  const deliveries = useResource<Delivery[]>("/api/v1/deliveries");
  const approvals = useResource<Approval[]>("/api/v1/approvals?status=all");
  const recon = useResource<ReconciliationRow[]>("/api/v1/reconciliation");
  const { events } = useLive();
  const { names } = useDrivers();
  const [today] = useState(() => new Date().toLocaleDateString("en-IN", { weekday: "long", day: "numeric", month: "long" }));

  if (deliveries.result.state === "error") return <ErrorBox message={deliveries.result.message} onRetry={deliveries.reload} />;
  if (deliveries.result.state === "loading" || approvals.result.state !== "ready") return <Loading />;

  const all = approvals.result.data;
  const pending = all.filter((a) => a.status === "pending");
  const m = computeMetrics(deliveries.result.data, all);
  const upiPending = recon.result.state === "ready" ? recon.result.data.reduce((t, r) => t + r.upi_pending_paise, 0) : 0;
  // UPI collected = paid at the shop (driver reported, bank match later) + links the customer has paid.
  const upiCollected = deliveries.result.data.filter((d) => d.status === "committed")
    .reduce((t, d) => t + (d.upi_mode === "at_shop" || d.upi_link?.status === "paid" ? d.upi_paise : 0), 0);

  return (
    <>
      <PageHeader title="Overview" subtitle={`Indore Central Depot · ${today}`} />
      <div className="kpis">
        <Kpi label="Deliveries closed" value={m.committed} hint={`${m.inProgress} in progress`} />
        <Kpi label="Waiting for you" value={m.approvalsPending} tone={m.approvalsPending ? "info" : "neutral"} hint="approvals" />
        <Kpi label="Cash collected" value={formatInr(m.cashPaise)} tone="success" />
        <Kpi label="UPI collected" value={formatInr(upiCollected)} tone={upiCollected ? "success" : "neutral"} hint="paid at shop or link paid" />
        <Kpi label="UPI links unpaid" value={formatInr(upiPending)} tone={upiPending ? "warning" : "neutral"} hint="link sent, customer not paid yet" />
        <Kpi label="Closed with no human step" value={percent(m.automationRate)} hint="target > 90%" />
      </div>
      <UpiLinks onChange={() => { deliveries.reload(); recon.reload(); }} />
      <div className="two-col">
        <Card title="Needs your approval" action={<Link to="/approvals">View all</Link>}>
          {pending.length === 0 ? (
            <Empty title="Nothing waiting">Short payments, big damage claims and possible duplicates will appear here.</Empty>
          ) : (
            <div className="stack">
              {pending.slice(0, 2).map((a) => (
                <ApprovalCard key={a.id} approval={a} driverName={names[String(a.payload.driver_id ?? "")]} />
              ))}
            </div>
          )}
        </Card>
        <Card title="Live agent activity" action={<Link to="/timeline">Full timeline</Link>}>
          <Timeline events={events.slice(0, 8)} driverNames={names} compact />
        </Card>
      </div>
    </>
  );
}
