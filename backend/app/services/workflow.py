"""Phase 4 – the delivery-closure workflow as explicit, persisted steps.

Each step of the brief's 16-step flow has one row per delivery in `workflow_steps`. Services mark
steps as they happen; every change also writes an audit event. Because completed steps are stored,
a workflow that was suspended for a dispatcher can resume and run only what is left – nothing that
already happened (lookups, the driver's confirmation, money movements) is repeated.

Money-moving steps (record_cash, upi_link, damage_claim, execute) happen together in ONE database
transaction at commit, so they are either all done or none done.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.data.models import WorkflowStep
from app.events.audit import Actor, record


@dataclass(frozen=True)
class StepDef:
    key: str
    label: str


# Order follows the Phase 4 brief. "identify_driver" covers steps 1 (driver + active order).
STEPS: tuple[StepDef, ...] = (
    StepDef("identify_driver", "Identify the driver and active order"),
    StepDef("retrieve_order", "Retrieve the order"),
    StepDef("retrieve_invoice", "Retrieve the invoice"),
    StepDef("capture_quantities", "Understand the (corrected) quantities"),
    StepDef("validate_quantities", "Validate quantities against the invoice"),
    StepDef("compute_balance", "Calculate the payable balance from invoice and payment data"),
    StepDef("policy_check", "Evaluate company policy"),
    StepDef("approval", "Dispatcher approval (only if required)"),
    StepDef("driver_confirmation", "Driver confirms the read-back"),
    StepDef("record_cash", "Record the cash collected"),
    StepDef("upi_link", "Generate the (sandbox) UPI link for the balance"),
    StepDef("damage_claim", "Create the damage claim"),
    StepDef("execute", "Execute: proof of delivery, ledger, statuses"),
    StepDef("payment_settlement", "Payment settlement"),
    StepDef("final_summary", "Final delivery summary"),
)
SEQ = {s.key: i + 1 for i, s in enumerate(STEPS)}
LABEL = {s.key: s.label for s in STEPS}


async def mark(session: AsyncSession, delivery_id: uuid.UUID, step: str, status: str,
               detail: dict[str, Any] | None = None, *, actor: Actor | None = None) -> None:
    """Create or update one step (in the caller's transaction) and audit the change."""
    if step not in SEQ:
        raise ValueError(f"unknown workflow step {step}")
    row = (await session.execute(select(WorkflowStep).where(
        WorkflowStep.delivery_id == delivery_id, WorkflowStep.step == step))).scalar_one_or_none()
    if row is None:
        row = WorkflowStep(delivery_id=delivery_id, step=step, seq=SEQ[step], status=status, detail=detail or {})
        session.add(row)
    elif row.status == status and (detail is None or row.detail == detail):
        return  # no change, no audit noise
    else:
        row.status, row.detail = status, (detail if detail is not None else row.detail)
    record(session, actor=actor or Actor.system(), action=f"workflow.{step}", entity=("delivery", delivery_id),
           payload={"status": status, **({"detail": detail} if detail else {})})


async def mark_many(session: AsyncSession, delivery_id: uuid.UUID, steps: dict[str, tuple[str, dict[str, Any]]],
                    *, actor: Actor | None = None) -> None:
    for key, (status, detail) in steps.items():
        await mark(session, delivery_id, key, status, detail, actor=actor)


async def steps_for(session: AsyncSession, delivery_id: uuid.UUID) -> list[dict[str, Any]]:
    """All 15 steps in order, including ones not reached yet (status 'pending')."""
    rows = {r.step: r for r in (await session.execute(
        select(WorkflowStep).where(WorkflowStep.delivery_id == delivery_id))).scalars()}
    out = []
    for s in STEPS:
        r = rows.get(s.key)
        out.append({"step": s.key, "label": s.label, "status": r.status if r else "pending",
                    "detail": r.detail if r else {}, "at": r.updated_at.isoformat() if r and r.updated_at else None})
    return out


def remaining(steps: list[dict[str, Any]]) -> list[str]:
    return [s["step"] for s in steps if s["status"] in ("pending", "waiting", "blocked")]
