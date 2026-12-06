import type { Approval, Delivery } from "../../../contracts/src/api";

export interface OpsMetrics {
  committed: number;
  inProgress: number;
  automationRate: number | null;   // committed without any approval / committed
  approvalsPending: number;
  approvalsDecided: number;
  medianDecisionSeconds: number | null;
  medianCloseSeconds: number | null; // proposal → saved (UI flow; voice latency arrives in Phase 3)
  cashPaise: number;
  upiPaise: number;
  shortPaise: number;
  damagePaise: number;
  undone: number;
}

const median = (xs: number[]): number | null => {
  if (xs.length === 0) return null;
  const s = [...xs].sort((a, b) => a - b);
  const m = Math.floor(s.length / 2);
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
};

export function computeMetrics(deliveries: Delivery[], approvals: Approval[]): OpsMetrics {
  const committed = deliveries.filter((d) => d.status === "committed");
  const automated = committed.filter((d) => d.approvals.length === 0);
  const decided = approvals.filter((a) => a.decided_at && (a.status === "approved" || a.status === "rejected"));
  const sum = (f: (d: Delivery) => number) => committed.reduce((t, d) => t + f(d), 0);
  return {
    committed: committed.length,
    inProgress: deliveries.filter((d) => ["needs_clarification", "pending_approval", "pending_confirmation"].includes(d.status)).length,
    automationRate: committed.length ? automated.length / committed.length : null,
    approvalsPending: approvals.filter((a) => a.status === "pending").length,
    approvalsDecided: decided.length,
    medianDecisionSeconds: median(decided.map((a) => (new Date(a.decided_at!).getTime() - new Date(a.requested_at).getTime()) / 1000)),
    medianCloseSeconds: median(committed.map((d) => (new Date(d.committed_at!).getTime() - new Date(d.created_at).getTime()) / 1000)),
    cashPaise: sum((d) => d.cash_paise),
    upiPaise: sum((d) => d.upi_paise),
    shortPaise: sum((d) => d.short_paise),
    damagePaise: sum((d) => d.damage_value_paise),
    undone: deliveries.filter((d) => d.status === "undone").length,
  };
}

export function seconds(s: number | null): string {
  if (s === null) return "–";
  return s < 60 ? `${Math.round(s)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`;
}

export function percent(x: number | null): string {
  return x === null ? "–" : `${Math.round(x * 100)}%`;
}
