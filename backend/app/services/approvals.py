"""Approval Service – the human in the loop (R11, R12, Phase 5).

Approvals are created by the rules automatically (short payment, damage above ₹5,000, duplicate order,
audio still unclear after a repeat). This module lists them with everything a dispatcher needs to decide
in one click, applies the decision exactly once, expires the ones nobody decides in time, and resumes the
driver's suspended agent session at the step where it stopped.

Guarantees:
* one decision per approval – a repeated identical click is a no-op, a conflicting one is refused (409);
* concurrent clicks are serialised by a row lock (`SELECT … FOR UPDATE`);
* reject and timeout execute nothing: no payment, claim, ledger entry or proof of delivery;
* approve runs the pending closure once (the database allows one committed closure per order);
* approver identity and timestamp are stored on the approval and in the hash-chained audit log.
"""

import asyncio
import contextlib
import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.errors import AppError, ConflictError, NotFoundError
from app.data.models import Approval, Delivery, Dispatcher, Driver
from app.domain.money import format_inr
from app.domain.state_machine import check_approval_transition, check_delivery_transition
from app.events.audit import Actor, commit, record
from app.services import agent_sessions, workflow
from app.services.schemas import ApprovalContext, ApprovalOut, DecisionIn

log = logging.getLogger(__name__)

EXECUTION_STEPS = ("record_cash", "upi_link", "damage_claim", "execute", "payment_settlement")


def _now() -> datetime:
    return datetime.now(UTC)


def _timeout() -> timedelta:
    return timedelta(seconds=get_settings().approval_timeout_seconds)


# ---------------------------------------------------------------- read
def _possessive(name: str) -> str:
    return f"{name}'" if name.endswith("s") else f"{name}'s"


def _action_texts(kind: str, d: Delivery, payload: dict) -> tuple[str, str, str]:
    """(requested action, what approve does, what reject does) – plain words with the real amounts."""
    o, c = d.order, d.order.customer
    if kind == "short_payment":
        after = c.outstanding_paise + d.short_paise
        action = (f"Close {o.code} with {format_inr(d.short_paise)} unpaid (due {format_inr(d.due_paise)}, "
                  f"collected {format_inr(d.cash_paise + d.upi_paise)}) and add it to {_possessive(c.name)} outstanding: "
                  f"{format_inr(c.outstanding_paise)} → {format_inr(after)}"
                  + (f", above the {format_inr(c.credit_limit_paise)} credit limit" if c.credit_limit_paise and after > c.credit_limit_paise else ""))
    elif kind == "high_value_damage":
        action = (f"Accept {d.damaged_qty} damaged unit(s) worth {format_inr(d.damage_value_paise)} (not billed) and file a "
                  f"damage claim for {format_inr(d.damage_value_paise)}")
    elif kind == "duplicate_order":
        others = ", ".join(payload.get("orders") or []) or "an earlier order"
        action = (f"Record this closure for {c.name} although {others} with the same amount was already closed today – "
                  f"collect {format_inr(d.cash_paise + d.upi_paise)}")
    elif kind == "low_confidence":
        action = f"Save what the agent understood (audio confidence {d.confidence:.2f}): {payload.get('read_back') or ''}".strip()
    else:
        action = payload.get("reason") or "Allow this exception"
    on_approve = ("The closure runs once: cash, UPI, damage claim, proof of delivery and ledger. "
                  + ("The driver has already said yes, so it executes immediately." if d.driver_confirmed_at
                     else "The agent reads it back and saves on the driver's yes."))
    on_reject = "Nothing is executed – no payment, claim or ledger entry. The agent tells the driver to call you."
    return action, on_approve, on_reject


async def _to_out(session: AsyncSession, ap: Approval, *, with_context: bool = True) -> ApprovalOut:
    out = ApprovalOut.model_validate(ap)
    out.expires_at = ap.requested_at + _timeout() if ap.requested_at else None
    if ap.decided_by:
        disp = await session.get(Dispatcher, ap.decided_by)
        out.decided_by_name = disp.name if disp else None
    if not with_context:
        return out
    from app.services import deliveries  # local import: deliveries imports this module's neighbours

    d = await deliveries._load_delivery(session, ap.delivery_id)
    driver = await session.get(Driver, d.driver_id)
    dout = await deliveries.to_out(session, d)
    read_back = dout.read_back
    action, on_approve, on_reject = _action_texts(ap.kind, d, {**ap.payload, "read_back": read_back})
    o, c = d.order, d.order.customer
    out.context = ApprovalContext(
        driver_id=driver.id, driver_name=driver.name, driver_code=driver.code, driver_phone=driver.phone,
        customer_name=c.name, order_code=o.code,
        invoice_number=o.invoice.number if o.invoice else None, invoice_paise=o.invoice.amount_paise if o.invoice else None,
        delivery_status=d.status, ordered_qty=dout.ordered_qty,
        delivered_qty=d.delivered_qty, damaged_qty=d.damaged_qty, returned_qty=d.returned_qty,
        due_paise=d.due_paise, cash_paise=d.cash_paise, upi_paise=d.upi_paise, upi_mode=d.upi_mode,
        short_paise=d.short_paise, damage_value_paise=d.damage_value_paise, confidence=d.confidence,
        customer_outstanding_paise=c.outstanding_paise, customer_credit_limit_paise=c.credit_limit_paise,
        driver_confirmed=d.driver_confirmed_at is not None, read_back=read_back,
        requested_action=action, on_approve=on_approve, on_reject=on_reject,
    )
    return out


async def list_approvals(session: AsyncSession, status: str | None = "pending") -> list[ApprovalOut]:
    stmt = select(Approval).order_by(Approval.requested_at.desc()).limit(100)
    if status:
        stmt = stmt.where(Approval.status == status)
    return [await _to_out(session, a) for a in (await session.execute(stmt)).scalars().all()]


async def get(session: AsyncSession, approval_id: uuid.UUID) -> ApprovalOut:
    ap = await session.get(Approval, approval_id)
    if ap is None:
        raise NotFoundError("Approval not found", code="APPROVAL_NOT_FOUND")
    return await _to_out(session, ap)


# ---------------------------------------------------------------- helpers
async def _dispatcher(session: AsyncSession, dispatcher_id: uuid.UUID | None) -> Dispatcher:
    """Who decides. The demo has one signed-in dispatcher; an explicit id must exist."""
    if dispatcher_id is not None:
        disp = await session.get(Dispatcher, dispatcher_id)
        if disp is None:
            raise AppError("Unknown dispatcher", code="DISPATCHER_NOT_FOUND", status_code=422)
        return disp
    disp = (await session.execute(select(Dispatcher).order_by(Dispatcher.created_at).limit(1))).scalar_one_or_none()
    if disp is None:
        raise AppError("No dispatcher on duty", code="DISPATCHER_NOT_FOUND", status_code=422)
    return disp


async def _stop_without_executing(session: AsyncSession, d: Delivery, actor: Actor, detail: dict) -> None:
    """Rejected or timed out: the delivery ends as 'rejected' and none of the execution steps run."""
    check_delivery_transition(d.status, "rejected")
    d.status = "rejected"
    await workflow.mark(session, d.id, "approval", "failed", detail, actor=actor)
    reason = "dispatcher rejected – nothing executed" if detail.get("decision") == "rejected" else "approval timed out – nothing executed"
    for step in EXECUTION_STEPS:
        await workflow.mark(session, d.id, step, "skipped", {"reason": reason}, actor=actor)


def _decided_event(session: AsyncSession, actor: Actor, d: Delivery, ap: Approval, decision: str, note: str | None) -> None:
    """One event the voice gateway and the driver app listen for, so the paused agent can speak again."""
    record(session, actor=actor, action="approval.decided", entity=("delivery", d.id), payload={
        "approval_id": str(ap.id), "kind": ap.kind, "decision": decision, "delivery_status": d.status,
        "session_id": str(d.session_id) if d.session_id else None, "driver_id": str(d.driver_id),
        "order_code": d.order.code, "note": note,
    })


# ---------------------------------------------------------------- decide
async def decide(session: AsyncSession, approval_id: uuid.UUID, decision: DecisionIn) -> ApprovalOut:
    ap = (await session.execute(select(Approval).where(Approval.id == approval_id).with_for_update())).scalar_one_or_none()
    if ap is None:
        raise NotFoundError("Approval not found", code="APPROVAL_NOT_FOUND")
    target = "approved" if decision.decision == "approve" else "rejected"

    if ap.status == target:
        return await _to_out(session, ap)  # the same click again (double click, retry on a bad network): no-op
    if ap.status != "pending":
        who = (await session.get(Dispatcher, ap.decided_by)).name if ap.decided_by else "the system"
        code = "APPROVAL_EXPIRED" if ap.status == "expired" else "APPROVAL_ALREADY_DECIDED"
        raise ConflictError(f"This request is already {ap.status} (by {who}) – it cannot be {target} now", code=code,
                            details={"status": ap.status, "decided_by": who,
                                     "decided_at": ap.decided_at.isoformat() if ap.decided_at else None})
    if _now() >= ap.requested_at + _timeout():
        await expire_overdue(session)  # it ran out while nobody was looking: expire it (and its delivery) now
        raise ConflictError("This request timed out before a decision – nothing was executed", code="APPROVAL_EXPIRED",
                            details={"status": "expired"})
    check_approval_transition(ap.status, target)
    disp = await _dispatcher(session, decision.dispatcher_id)
    note = (decision.note or "").strip()[:500] or None

    now = _now()
    ap.status, ap.decided_at, ap.decided_by, ap.decision_note = target, now, disp.id, note
    actor = Actor.dispatcher(disp.id)
    record(session, actor=actor, action=f"approval.{target}", entity=("approval", ap.id),
           payload={"delivery_id": str(ap.delivery_id), "kind": ap.kind, "note": note,
                    "decided_by": str(disp.id), "decided_by_name": disp.name, "decided_at": now.isoformat()})

    d = (await session.execute(select(Delivery).where(Delivery.id == ap.delivery_id).with_for_update(of=Delivery))).unique().scalar_one()
    # Superseded (expired) approvals from before a correction no longer count.
    siblings = [a for a in (await session.execute(select(Approval).where(Approval.delivery_id == d.id))).scalars()
                if a.status != "expired"]
    if d.status == "pending_approval":
        if target == "rejected":
            for other in siblings:
                if other.status == "pending":
                    other.status, other.decided_at, other.decision_note = "expired", now, "Another approval was rejected"
            await _stop_without_executing(session, d, actor, {"decision": "rejected", "kind": ap.kind, "note": note,
                                                               "by": disp.name})
        elif all(a.status == "approved" for a in siblings):
            check_delivery_transition(d.status, "pending_confirmation")
            d.status = "pending_confirmation"
            await workflow.mark(session, d.id, "approval", "done", {"decision": "approved", "kinds": [a.kind for a in siblings],
                                                                    "note": note, "by": disp.name}, actor=actor)
        else:
            await workflow.mark(session, d.id, "approval", "waiting",
                                {"approved": ap.kind, "still_pending": [a.kind for a in siblings if a.status == "pending"]}, actor=actor)
    # Resume the suspended agent session once no approval is pending any more (R12).
    if d.status in ("pending_confirmation", "rejected"):
        await agent_sessions.resume(session, d.session_id, decision=target, delivery_id=d.id, delivery_status=d.status)
    _decided_event(session, actor, d, ap, target, note)
    await commit(session)
    # Resume without repeating: if the driver already confirmed the read-back, execute the closure now –
    # exactly once (confirm is idempotent and the database allows one committed closure per order).
    if d.status == "pending_confirmation" and d.driver_confirmed_at is not None:
        from app.services import deliveries

        await deliveries.confirm(session, d.id, actor=Actor.system())
    return await _to_out(session, ap)


# ---------------------------------------------------------------- timeout
async def expire_overdue(session: AsyncSession, *, now: datetime | None = None) -> int:
    """Expire every pending approval older than the timeout. The delivery stops ('rejected'), nothing is executed,
    and the driver's agent resumes to say so. Returns how many approvals expired."""
    now = now or _now()
    cutoff = now - _timeout()
    overdue = (await session.execute(select(Approval).where(Approval.status == "pending", Approval.requested_at <= cutoff)
                                     .order_by(Approval.requested_at).with_for_update(skip_locked=True))).scalars().all()
    if not overdue:
        return 0
    minutes = round(_timeout().total_seconds() / 60)
    note = f"No dispatcher decision within {minutes} min – timed out"
    actor = Actor.system()
    for delivery_id in dict.fromkeys(a.delivery_id for a in overdue):
        d = (await session.execute(select(Delivery).where(Delivery.id == delivery_id).with_for_update(of=Delivery))).unique().scalar_one()
        pending = (await session.execute(select(Approval).where(Approval.delivery_id == d.id, Approval.status == "pending"))).scalars().all()
        for ap in pending:
            ap.status, ap.decided_at, ap.decision_note = "expired", now, note
            record(session, actor=actor, action="approval.expired", entity=("approval", ap.id),
                   payload={"delivery_id": str(d.id), "kind": ap.kind, "note": note, "driver_id": str(d.driver_id)})
        if d.status == "pending_approval":
            await _stop_without_executing(session, d, actor, {"decision": "timeout", "kinds": [a.kind for a in pending], "note": note})
            await agent_sessions.resume(session, d.session_id, decision="timeout", delivery_id=d.id, delivery_status=d.status)
        _decided_event(session, actor, d, pending[0], "expired", note)
    await commit(session)
    return len(overdue)


async def sweep_forever() -> None:
    """Background task (started with the app): runs the timeout check every few seconds."""
    from app.data.db import get_sessionmaker

    interval = get_settings().approval_sweep_seconds
    while True:
        await asyncio.sleep(interval)
        with contextlib.suppress(Exception):
            async with get_sessionmaker()() as s:
                n = await expire_overdue(s)
                if n:
                    log.info("expired %d overdue approval(s)", n)
