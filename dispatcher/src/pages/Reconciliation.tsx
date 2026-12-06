import { useState } from "react";
import { UpiLinks } from "../components/UpiLinks";

import type { ReconciliationRecord, ReconciliationRow } from "../../../contracts/src/api";
import { Card, Empty, ErrorBox, Kpi, Loading, PageHeader, Pill } from "../components/ui";
import { errorMessage, post, useResource } from "../lib/api";
import { formatInr } from "../lib/format";

export function Reconciliation() {
  const { result, reload } = useResource<ReconciliationRow[]>("/api/v1/reconciliation");
  const records = useResource<ReconciliationRecord[]>("/api/v1/reconciliation/records");
  const [closing, setClosing] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const closed = new Map((records.result.state === "ready" ? records.result.data : []).map((r) => [r.driver_id, r]));
  const closeDay = async (driverId: string) => {
    setClosing(driverId); setError(null);
    try { await post("/api/v1/reconciliation/close-day", { driver_id: driverId }); records.reload(); }
    catch (e) { setError(errorMessage(e)); }
    finally { setClosing(null); }
  };
  if (result.state === "loading") return <Loading />;
  if (result.state === "error") return <ErrorBox message={result.message} onRetry={reload} />;
  const rows = result.data;
  const total = (k: keyof ReconciliationRow) => rows.reduce((t, r) => t + (r[k] as number), 0);
  const due = total("due_paise");
  const collected = total("cash_paise") + total("upi_received_paise");

  return (
    <>
      <PageHeader title="Cash reconciliation" subtitle="Expected vs collected for today – same-day, not T+2" />
      <UpiLinks onChange={reload} />
      <div className="kpis">
        <Kpi label="Expected (saved deliveries)" value={formatInr(due)} />
        <Kpi label="Cash collected" value={formatInr(total("cash_paise"))} tone="success" />
        <Kpi label="UPI received" value={formatInr(total("upi_received_paise"))} tone="success" />
        <Kpi label="UPI pending" value={formatInr(total("upi_pending_paise"))} tone={total("upi_pending_paise") ? "warning" : "neutral"} />
        <Kpi label="Short (approved)" value={formatInr(total("short_paise"))} tone={total("short_paise") ? "danger" : "neutral"} />
      </div>
      <Card title="By driver">
        {rows.length === 0 ? <Empty title="No routes today" /> : (
          <table className="table">
            <thead>
              <tr><th>Driver</th><th className="num">Deliveries</th><th className="num">Expected</th><th className="num">Cash</th><th className="num">UPI received</th><th className="num">UPI pending</th><th className="num">Short</th><th className="num">Cash in hand</th><th>Status</th><th>Day</th></tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const gap = r.due_paise - (r.cash_paise + r.upi_received_paise);
                const state = r.deliveries === 0 ? { tone: "neutral" as const, label: "Not started" }
                  : gap === 0 ? { tone: "success" as const, label: "Reconciled" }
                  : r.upi_pending_paise > 0 ? { tone: "warning" as const, label: "UPI pending" }
                  : { tone: "danger" as const, label: "Short" };
                return (
                  <tr key={r.driver_id}>
                    <td><strong>{r.driver_name}</strong></td>
                    <td className="num">{r.deliveries}</td>
                    <td className="num">{formatInr(r.due_paise)}</td>
                    <td className="num">{formatInr(r.cash_paise)}</td>
                    <td className="num">{formatInr(r.upi_received_paise)}</td>
                    <td className="num">{formatInr(r.upi_pending_paise)}</td>
                    <td className="num">{formatInr(r.short_paise)}</td>
                    <td className="num">{formatInr(r.cash_in_hand_paise)}</td>
                    <td><Pill tone={state.tone}>{state.label}</Pill></td>
                    <td>{closed.has(r.driver_id)
                      ? <span className="muted small">Closed ✓</span>
                      : <button className="btn btn-sm" onClick={() => closeDay(r.driver_id)} disabled={closing !== null || r.deliveries === 0}>
                          {closing === r.driver_id ? "Closing…" : "Close day"}</button>}</td>
                  </tr>
                );
              })}
            </tbody>
            <tfoot>
              <tr><td>Total</td><td className="num">{total("deliveries")}</td><td className="num">{formatInr(due)}</td><td className="num">{formatInr(total("cash_paise"))}</td><td className="num">{formatInr(total("upi_received_paise"))}</td><td className="num">{formatInr(total("upi_pending_paise"))}</td><td className="num">{formatInr(total("short_paise"))}</td><td className="num">{formatInr(total("cash_in_hand_paise"))}</td><td>{due === collected ? "✓" : ""}</td><td /></tr>
            </tfoot>
          </table>
        )}
        {error && <div className="error-inline" role="alert">{error}</div>}
      </Card>
      <Card title="Closed days (frozen records)" className="mt">
        {closed.size === 0 ? <Empty title="No day closed yet">Use “Close day” to freeze a driver's numbers.</Empty> : (
          <table className="table">
            <thead><tr><th>Date</th><th>Driver</th><th className="num">Expected</th><th className="num">Cash</th><th className="num">UPI received</th><th className="num">UPI pending</th><th>Status</th></tr></thead>
            <tbody>
              {[...closed.values()].map((r) => (
                <tr key={r.id}>
                  <td>{r.route_date}</td>
                  <td>{rows.find((x) => x.driver_id === r.driver_id)?.driver_name ?? r.driver_id.slice(0, 8)}</td>
                  <td className="num">{formatInr(r.expected_paise)}</td><td className="num">{formatInr(r.cash_paise)}</td>
                  <td className="num">{formatInr(r.upi_received_paise)}</td><td className="num">{formatInr(r.upi_pending_paise)}</td>
                  <td><Pill tone={r.status === "reconciled" ? "success" : r.status === "upi_pending" ? "warning" : r.status === "short" ? "danger" : "neutral"}>{r.status.replace("_", " ")}</Pill></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </>
  );
}
