import { useState } from "react";
import { useNavigate } from "react-router-dom";

import type { Delivery, DeliveryStatus } from "../../../contracts/src/api";
import { deliveryStatusMeta } from "../../../contracts/src/status";
import { Card, Empty, ErrorBox, Loading, PageHeader, Pill } from "../components/ui";
import { useResource } from "../lib/api";
import { clock, formatInr } from "../lib/format";

export function History() {
  const { result, reload } = useResource<Delivery[]>("/api/v1/deliveries");
  const [status, setStatus] = useState<"all" | DeliveryStatus>("all");
  const navigate = useNavigate();

  if (result.state === "loading") return <Loading />;
  if (result.state === "error") return <ErrorBox message={result.message} onRetry={reload} />;
  const rows = result.data.filter((d) => status === "all" || d.status === status);

  return (
    <>
      <PageHeader title="Delivery history" subtitle="Every closure attempt today, newest first" />
      <div className="toolbar">
        <label>
          Status{" "}
          <select value={status} onChange={(e) => setStatus(e.target.value as typeof status)}>
            <option value="all">All</option>
            {(Object.keys(deliveryStatusMeta) as DeliveryStatus[]).map((s) => <option key={s} value={s}>{deliveryStatusMeta[s].label}</option>)}
          </select>
        </label>
        <span className="muted">{rows.length} shown</span>
      </div>
      <Card>
        {rows.length === 0 ? (
          <Empty title="No deliveries yet">Close a delivery from the driver app and it appears here instantly.</Empty>
        ) : (
          <table className="table clickable">
            <thead>
              <tr><th>Time</th><th>Order</th><th>Customer</th><th>Driver</th><th>Qty</th><th className="num">Cash</th><th className="num">UPI</th><th className="num">Short</th><th>Status</th></tr>
            </thead>
            <tbody>
              {rows.map((d) => (
                <tr key={d.id} onClick={() => navigate(`/deliveries/${d.id}`)} tabIndex={0}
                    onKeyDown={(e) => { if (e.key === "Enter") navigate(`/deliveries/${d.id}`); }}>
                  <td>{clock(d.created_at)}</td>
                  <td><strong>{d.order_code}</strong></td>
                  <td>{d.customer_name}</td>
                  <td>{d.driver_name}</td>
                  <td>{d.delivered_qty}/{d.ordered_qty}{d.damaged_qty ? <span className="text-danger"> · {d.damaged_qty} dmg</span> : null}</td>
                  <td className="num">{formatInr(d.cash_paise)}</td>
                  <td className="num">{formatInr(d.upi_paise)}</td>
                  <td className="num">{d.short_paise ? <span className="text-warning">{formatInr(d.short_paise)}</span> : "–"}</td>
                  <td><Pill tone={deliveryStatusMeta[d.status].tone}>{deliveryStatusMeta[d.status].label}</Pill></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </>
  );
}
