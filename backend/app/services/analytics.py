"""Operational analytics (Phase 7): the event timeline and the ten dashboard numbers, computed on the server
from the database – never estimated, and never mixing simulated latency into measured latency."""

import uuid
from datetime import date
from statistics import mean, median
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.data.models import Approval, DamageClaim, Delivery, OpsEvent, Order, Payment
from app.data.seed import today_ist
from app.events import ops


class LatencyOut(BaseModel):
    measured_count: int = Field(description="First replies from real Gemini Live sessions")
    p50_ms: int | None
    p90_ms: int | None
    avg_ms: int | None
    simulated_count: int = Field(description="Replies from the offline fake – shown separately, never counted as measured")
    note: str


class OpsMetricsOut(BaseModel):
    day: date
    deliveries_completed: int
    approvals_pending: int
    cash_collected_paise: int
    upi_outstanding_paise: int
    damage_claims: int
    avg_closure_seconds: float | None
    closure_sample: int
    first_reply_latency: LatencyOut
    human_intervention_pct: float | None
    workflow_failure_rate_pct: float | None
    workflow_events: int
    workflow_failures: int
    events_by_type: dict[str, int]
    last_seq: int
    definitions: dict[str, str]


DEFINITIONS = {
    "deliveries_completed": "Deliveries committed today (undone ones excluded).",
    "approvals_pending": "Approval requests waiting for a dispatcher right now.",
    "cash_collected_paise": "Cash payments recorded as received for today's committed deliveries (reversed cash excluded).",
    "upi_outstanding_paise": "UPI not yet received: sandbox links sent but unpaid + UPI reported at the shop but not verified.",
    "damage_claims": "Damage claims for today's deliveries that were not withdrawn.",
    "avg_closure_seconds": "Mean time from the first proposal to the save, for deliveries committed today.",
    "first_reply_latency": "Server-side time from the driver's last voiced audio frame to Gemini's first reply audio, real Gemini only.",
    "human_intervention_pct": "Share of deliveries that ended today (committed or rejected) where a dispatcher decided an approval.",
    "workflow_failure_rate_pct": "Failed workflow events ÷ all workflow events today (backend steps: proposals, validation, "
                                 "money, claims, approvals, undo). Voice-turn and lookup events are excluded.",
}

WORKFLOW_TYPES = ("delivery_record_created", "invoice_validated", "cash_logged", "upi_link_generated", "damage_claim_created",
                  "approval_requested", "approval_granted", "approval_rejected", "approval_expired", "workflow_resumed",
                  "delivery_confirmed", "undo_requested", "undo_completed", "correction_detected")


async def events(session: AsyncSession, *, after_seq: int = 0, before_seq: int | None = None, limit: int = 200,
                 delivery_id: uuid.UUID | None = None, newest_first: bool = False) -> list[dict[str, Any]]:
    stmt = select(OpsEvent).where(OpsEvent.seq > after_seq)
    if before_seq is not None:
        stmt = stmt.where(OpsEvent.seq < before_seq)
    if delivery_id is not None:
        stmt = stmt.where(OpsEvent.delivery_id == delivery_id)
    stmt = stmt.order_by(OpsEvent.seq.desc() if newest_first else OpsEvent.seq).limit(limit)
    return [ops.to_dict(e) for e in (await session.execute(stmt)).scalars()]


async def metrics(session: AsyncSession, day: date | None = None) -> OpsMetricsOut:
    day = day or today_ist()
    todays = select(Delivery.id).join(Order, Delivery.order_id == Order.id).where(Order.route_date == day)
    committed = (await session.execute(
        select(Delivery.created_at, Delivery.committed_at).join(Order, Delivery.order_id == Order.id)
        .where(Order.route_date == day, Delivery.status == "committed"))).all()
    closures = [(c - p).total_seconds() for p, c in committed if c and p]

    cash = (await session.execute(select(func.coalesce(func.sum(Payment.amount_paise), 0)).where(
        Payment.delivery_id.in_(todays), Payment.method == "cash", Payment.status == "received"))).scalar_one()
    upi_out = (await session.execute(select(func.coalesce(func.sum(Payment.amount_paise), 0)).where(
        Payment.delivery_id.in_(todays), Payment.method == "upi", Payment.status.in_(("link_sent", "reported"))))).scalar_one()
    claims = (await session.execute(select(func.count()).select_from(DamageClaim).where(
        DamageClaim.delivery_id.in_(todays), DamageClaim.status != "withdrawn"))).scalar_one()
    pending = (await session.execute(select(func.count()).select_from(Approval).where(Approval.status == "pending"))).scalar_one()

    ended = (await session.execute(select(Delivery.id).join(Order, Delivery.order_id == Order.id).where(
        Order.route_date == day, Delivery.status.in_(("committed", "rejected"))))).scalars().all()
    decided = set((await session.execute(select(Approval.delivery_id).where(
        Approval.delivery_id.in_(ended), Approval.status.in_(("approved", "rejected"))))).scalars().all()) if ended else set()

    replies = (await session.execute(select(OpsEvent.duration_ms, OpsEvent.meta).where(
        OpsEvent.type == "first_reply", func.date(func.timezone("Asia/Kolkata", OpsEvent.ts)) == day))).all()
    measured = sorted(ms for ms, m in replies if ms is not None and (m or {}).get("measured") is True)
    simulated = sum(1 for _, m in replies if (m or {}).get("measured") is not True)

    def pct(xs: list[int], q: float) -> int:
        return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))]

    by_type = dict((await session.execute(select(OpsEvent.type, func.count()).where(
        func.date(func.timezone("Asia/Kolkata", OpsEvent.ts)) == day).group_by(OpsEvent.type))).all())
    wf = (await session.execute(select(OpsEvent.status, func.count()).where(
        OpsEvent.type.in_(WORKFLOW_TYPES), func.date(func.timezone("Asia/Kolkata", OpsEvent.ts)) == day)
        .group_by(OpsEvent.status))).all()
    wf_total = sum(n for _, n in wf)
    wf_fail = sum(n for s, n in wf if s == "error")
    last_seq = (await session.execute(select(func.coalesce(func.max(OpsEvent.seq), 0)))).scalar_one()

    return OpsMetricsOut(
        day=day, deliveries_completed=len(committed), approvals_pending=pending, cash_collected_paise=cash,
        upi_outstanding_paise=upi_out, damage_claims=claims,
        avg_closure_seconds=round(mean(closures), 1) if closures else None, closure_sample=len(closures),
        first_reply_latency=LatencyOut(
            measured_count=len(measured), p50_ms=int(median(measured)) if measured else None,
            p90_ms=pct(measured, 0.9) if measured else None, avg_ms=int(mean(measured)) if measured else None,
            simulated_count=simulated,
            note=("Measured live from real Gemini sessions today." if measured else
                  "No measured Gemini replies today yet – nothing is estimated.")),
        human_intervention_pct=round(100 * len(decided) / len(ended), 1) if ended else None,
        workflow_failure_rate_pct=round(100 * wf_fail / wf_total, 1) if wf_total else None,
        workflow_events=wf_total, workflow_failures=wf_fail, events_by_type=by_type, last_seq=last_seq,
        definitions=DEFINITIONS,
    )
