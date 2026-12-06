import { useState } from "react";

import { formatInr, type Delivery } from "../../../contracts/src/api";
import { errorMessage, post, useResource } from "../lib/api";
import { Card, Pill } from "./ui";

/** UPI links the customer has not paid yet, with a manual "mark paid" for payments checked in the bank / UPI app. */
export function UpiLinks({ onChange }: { onChange?: () => void }) {
  const { result, reload } = useResource<Delivery[]>("/api/v1/deliveries");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  if (result.state !== "ready") return null;
  const links = result.data.filter((d) => d.status === "committed" && d.upi_link && d.upi_link.status !== "paid" && d.upi_link.status !== "cancelled");
  const paid = result.data.filter((d) => d.status === "committed" && d.upi_link?.status === "paid");

  const mark = async (ref: string) => {
    if (!window.confirm("Mark this UPI payment as received? Do this only after you see the money in the bank / UPI app.")) return;
    setBusy(ref); setError(null);
    try { await post(`/api/v1/payments/by-ref/${ref}/mark-paid`); reload(); onChange?.(); }
    catch (e) { setError(errorMessage(e)); }
    finally { setBusy(null); }
  };

  return (
    <Card title={`UPI links waiting for payment (${links.length})`}>
      {error && <div className="error-inline" role="alert">{error}</div>}
      {links.length === 0 ? <p className="muted">No unpaid UPI links.</p> : (
        <table className="table">
          <thead><tr><th>Order</th><th>Shop</th><th>Driver</th><th>Amount</th><th>Reference</th><th></th></tr></thead>
          <tbody>
            {links.map((d) => (
              <tr key={d.id}>
                <td>{d.order_code}</td><td>{d.customer_name}</td><td>{d.driver_name}</td><td>{formatInr(d.upi_link!.amount_paise)}</td>
                <td className="muted">{d.upi_link!.provider_ref}</td>
                <td><button className="btn btn-primary" disabled={busy === d.upi_link!.provider_ref} onClick={() => mark(d.upi_link!.provider_ref)}>
                  {busy === d.upi_link!.provider_ref ? "Saving…" : "Mark paid"}</button></td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {paid.length > 0 && (
        <p className="muted">Paid: {paid.map((d) => <Pill key={d.id} tone="success">{d.order_code} {formatInr(d.upi_link!.amount_paise)}</Pill>)}</p>
      )}
    </Card>
  );
}
