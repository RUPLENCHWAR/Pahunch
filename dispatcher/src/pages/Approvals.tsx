import { useState } from "react";

import type { Approval, ApprovalKind } from "../../../contracts/src/api";
import { approvalKindMeta, approvalStatusMeta } from "../../../contracts/src/status";
import { ApprovalCard } from "../components/ApprovalCard";
import { Card, Empty, ErrorBox, Loading, PageHeader, Pill } from "../components/ui";
import { useResource } from "../lib/api";
import { timeAgo } from "../lib/format";

type Filter = "all" | ApprovalKind;

export function Approvals() {
  const { result, reload } = useResource<Approval[]>("/api/v1/approvals?status=all");
  const [filter, setFilter] = useState<Filter>("all");

  if (result.state === "loading") return <Loading />;
  if (result.state === "error") return <ErrorBox message={result.message} onRetry={reload} />;

  const pending = result.data.filter((a) => a.status === "pending" && (filter === "all" || a.kind === filter));
  const decided = result.data.filter((a) => a.status !== "pending").slice(0, 10);
  const counts = (k: ApprovalKind) => result.data.filter((a) => a.status === "pending" && a.kind === k).length;
  const kinds: ApprovalKind[] = ["short_payment", "high_value_damage", "duplicate_order", "low_confidence"];

  return (
    <>
      <PageHeader title="Approvals" subtitle="Drivers are waiting on these. The agent resumes as soon as you decide." />
      <div className="tabs" role="tablist" aria-label="Filter approvals">
        <button role="tab" aria-selected={filter === "all"} className={filter === "all" ? "tab active" : "tab"} onClick={() => setFilter("all")}>
          All pending ({result.data.filter((a) => a.status === "pending").length})
        </button>
        {kinds.map((k) => (
          <button key={k} role="tab" aria-selected={filter === k} className={filter === k ? "tab active" : "tab"} onClick={() => setFilter(k)}>
            {approvalKindMeta[k].label} ({counts(k)})
          </button>
        ))}
      </div>
      {pending.length === 0 ? (
        <Card><Empty title="Queue is clear">No {filter === "all" ? "" : approvalKindMeta[filter].label.toLowerCase() + " "}approvals are waiting.</Empty></Card>
      ) : (
        <div className="approval-grid">
          {pending.map((a) => <ApprovalCard key={a.id} approval={a} />)}
        </div>
      )}
      <Card title="Recently decided" className="mt">
        {decided.length === 0 ? <Empty title="No decisions yet" /> : (
          <table className="table">
            <thead><tr><th>Type</th><th>Order</th><th>Reason</th><th>Decision</th><th>By</th><th>When</th></tr></thead>
            <tbody>
              {decided.map((a) => (
                <tr key={a.id}>
                  <td><Pill tone={approvalKindMeta[a.kind].tone}>{approvalKindMeta[a.kind].label}</Pill></td>
                  <td>{a.context?.order_code ?? String(a.payload.order_code ?? "")}</td>
                  <td className="wrap">{a.reason}</td>
                  <td><Pill tone={approvalStatusMeta[a.status].tone}>{approvalStatusMeta[a.status].label}</Pill>{a.decision_note && <div className="muted small">“{a.decision_note}”</div>}</td>
                  <td>{a.decided_by_name ?? (a.status === "expired" ? "Timed out – nothing executed" : "–")}</td>
                  <td className="muted">{a.decided_at ? `${new Date(a.decided_at).toLocaleTimeString("en-IN")} (${timeAgo(a.decided_at)})` : "–"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </>
  );
}
