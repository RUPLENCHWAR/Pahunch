"""Delivery Service: get order/invoice, validate quantities, close a delivery, detect duplicates, undo.

Flow: propose → (revise) → (dispatcher approval) → confirm → (undo within 60 s).
These functions are the only way delivery state changes – used by the REST API now and by the agent's
tools in the next phase. Each one validates server-side, moves through the state machine, runs in one
database transaction, writes audit events, logs agent actions when a session is attached, and is safe
to retry (idempotent).
"""

import math
import uuid
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.errors import AppError, ConflictError, NotFoundError
from app.data.models import (
    IN_PROGRESS_STATUSES,
    Approval,
    Customer,
    DamageClaim,
    Delivery,
    DeliveryItem,
    Driver,
    LedgerEntry,
    Order,
    Payment,
    UndoTransaction,
)
from app.domain import rules
from app.domain.money import format_inr
from app.domain.state_machine import check_delivery_transition
from app.events.audit import Actor, commit, record
from app import providers
from app.providers import sandbox
from app.services import agent_sessions, workflow
from app.services.agent_sessions import Stopwatch, log_action
from app.services.schemas import (
    ConfirmationOut,
    PaymentSettlementOut,
    SettlementOut,
    WorkflowStepOut,
    ApprovalOut,
    AssessmentOut,
    ClaimOut,
    DeliveryItemIn,
    DeliveryItemOut,
    DeliveryOut,
    InvoiceOut,
    IssueOut,
    OrderLineOut,
    OrderOut,
    PaymentOut,
    ProposeDeliveryIn,
    ReviseDeliveryIn,
    UpiLinkOut,
)

_UPI_STATUS_FOR_APP = {"link_sent": "sent", "reported": "reported", "paid": "paid", "cancelled": "cancelled", "expired": "expired", "reversed": "cancelled"}


# ---------------------------------------------------------------- helpers
def _now() -> datetime:
    return datetime.now(UTC)


def _thresholds() -> rules.Thresholds:
    s = get_settings()
    return rules.Thresholds(high_value_damage_paise=s.high_value_damage_paise, low_confidence=s.low_confidence_threshold)


def order_facts(order: Order) -> rules.OrderFacts:
    qty = sum(line.qty for line in order.lines)
    invoice = order.invoice.amount_paise
    unit = invoice // qty if qty else 0  # weighted; exact per-line prices are used via LineFacts
    return rules.OrderFacts(ordered_qty=qty, unit_price_paise=unit, invoice_paise=invoice)


async def load_order(session: AsyncSession, order_id: uuid.UUID, *, lock: bool = False) -> Order:
    stmt = select(Order).where(Order.id == order_id)
    if lock:
        stmt = stmt.with_for_update(of=Order)
    order = (await session.execute(stmt)).unique().scalar_one_or_none()
    if order is None:
        raise NotFoundError("Order not found", code="ORDER_NOT_FOUND")
    return order


async def _load_delivery(session: AsyncSession, delivery_id: uuid.UUID, *, lock: bool = False) -> Delivery:
    stmt = select(Delivery).where(Delivery.id == delivery_id).execution_options(populate_existing=True)
    if lock:
        stmt = stmt.with_for_update(of=Delivery)
    d = (await session.execute(stmt)).unique().scalar_one_or_none()
    if d is None:
        raise NotFoundError("Delivery not found", code="DELIVERY_NOT_FOUND")
    return d


def _build_items(order: Order, totals: tuple[int, int, int], items: list[DeliveryItemIn] | None) -> list[DeliveryItem]:
    """Per-line quantities. Single-product orders derive them from the totals; multi-product orders must send them."""
    lines = {line.sku: line for line in order.lines}
    if items is None:
        if len(order.lines) != 1:
            raise AppError("This order has several products – send quantities per product (items)",
                           code="ITEMS_REQUIRED", status_code=422, details={"skus": list(lines)})
        line = order.lines[0]
        delivered, damaged, returned = totals
        return [DeliveryItem(order_line_id=line.id, sku=line.sku, ordered_qty=line.qty, delivered_qty=delivered,
                             damaged_qty=damaged, returned_qty=returned, unit_price_paise=line.unit_price_paise)]
    seen: set[str] = set()
    built: list[DeliveryItem] = []
    for it in items:
        if it.sku not in lines:
            raise AppError(f"{it.sku} is not on this order", code="ITEM_NOT_ON_ORDER", status_code=422, details={"sku": it.sku})
        if it.sku in seen:
            raise AppError(f"{it.sku} appears twice", code="DUPLICATE_ITEM", status_code=422, details={"sku": it.sku})
        seen.add(it.sku)
        line = lines[it.sku]
        if it.delivered_qty + it.damaged_qty + it.returned_qty > line.qty:
            raise AppError(f"{it.sku}: more units than were ordered ({line.qty})", code="ITEM_QTY_EXCEEDS_ORDER",
                           status_code=422, details={"sku": it.sku, "ordered": line.qty})
        built.append(DeliveryItem(order_line_id=line.id, sku=line.sku, ordered_qty=line.qty, delivered_qty=it.delivered_qty,
                                  damaged_qty=it.damaged_qty, returned_qty=it.returned_qty, unit_price_paise=line.unit_price_paise))
    for sku, line in lines.items():  # lines not mentioned count as nothing delivered yet
        if sku not in seen:
            built.append(DeliveryItem(order_line_id=line.id, sku=sku, ordered_qty=line.qty, delivered_qty=0,
                                      damaged_qty=0, returned_qty=0, unit_price_paise=line.unit_price_paise))
    return built


def _line_facts(items: list[DeliveryItem]) -> list[rules.LineFacts]:
    return [rules.LineFacts(sku=i.sku, ordered_qty=i.ordered_qty, unit_price_paise=i.unit_price_paise,
                            delivered_qty=i.delivered_qty, damaged_qty=i.damaged_qty, returned_qty=i.returned_qty) for i in items]


def _totals_from(items: list[DeliveryItem]) -> tuple[int, int, int]:
    return (sum(i.delivered_qty for i in items), sum(i.damaged_qty for i in items), sum(i.returned_qty for i in items))


async def _duplicate_facts(session: AsyncSession, order: Order, collected_paise: int, exclude_id: uuid.UUID | None) -> rules.DuplicateFacts:
    committed_same_order = (await session.execute(
        select(func.count()).select_from(Delivery).where(
            Delivery.order_id == order.id, Delivery.status == "committed",
            Delivery.id != (exclude_id or uuid.uuid4()),
        )
    )).scalar_one()
    same_amount = (await session.execute(
        select(Order.code).join(Delivery, Delivery.order_id == Order.id).where(
            Order.customer_id == order.customer_id, Order.id != order.id, Order.route_date == order.route_date,
            Delivery.status == "committed", (Delivery.cash_paise + Delivery.upi_paise) == collected_paise, collected_paise > 0,
        )
    )).scalars().all()
    return rules.DuplicateFacts(order_already_closed=committed_same_order > 0, same_customer_amount_today=sorted(set(same_amount)))


def _customer_facts(order: Order) -> rules.CustomerFacts:
    return rules.CustomerFacts(outstanding_paise=order.customer.outstanding_paise, credit_limit_paise=order.customer.credit_limit_paise)


def _read_back(d: Delivery, order: Order, ordered_qty: int) -> str:
    unit = order.lines[0].product.unit if order.lines else "unit"
    parts = [f"{order.customer.name}: {d.delivered_qty} of {ordered_qty} {unit}s accepted in good condition"]
    if d.damaged_qty:
        parts.append(f"{d.damaged_qty} damaged – not billed, claim {format_inr(d.damage_value_paise)}")
    if d.returned_qty:
        parts.append(f"{d.returned_qty} returned")
    if d.cash_paise:
        parts.append(f"{format_inr(d.cash_paise)} cash")
    if d.upi_paise and d.upi_mode == "at_shop":
        parts.append(f"{format_inr(d.upi_paise)} collected by UPI at the shop (as you reported – matched with the bank later)")
    elif d.upi_paise:
        parts.append(f"sandbox UPI link for {format_inr(d.upi_paise)} will be sent (a payment request, not a payment)")
    if d.short_paise:
        parts.append(f"short by {format_inr(d.short_paise)}")
    return ", ".join(parts) + "."


KIND_WORDS = {"short_payment": "short payment", "high_value_damage": "damage above ₹5,000", "duplicate_order": "possible duplicate",
              "low_confidence": "unclear audio", "policy_exception": "policy exception"}


def _confirmation(d: Delivery, order: Order, approvals: list[Approval], claim: DamageClaim | None) -> ConfirmationOut:
    """Delivered, damaged, cash, UPI requested, pending approvals, claim status – always all six, even when zero."""
    unit = order.lines[0].product.unit if order.lines else "unit"
    upi_kind = "none" if not d.upi_paise else ("paid_at_shop" if d.upi_mode == "at_shop" else "sandbox_link")
    pending = [KIND_WORDS.get(a.kind, a.kind) for a in approvals if a.status == "pending"]
    approved = [KIND_WORDS.get(a.kind, a.kind) for a in approvals if a.status == "approved"]
    if pending:
        approval = "waiting for the dispatcher (" + ", ".join(pending) + ")"
    elif approved:
        approval = "approved by the dispatcher (" + ", ".join(approved) + ")"
    elif d.status == "rejected":
        approval = "rejected – nothing saved"
    else:
        approval = "none needed"
    if not d.damaged_qty:
        claim_status = "none"
    elif claim is None:
        claim_status = f"{format_inr(d.damage_value_paise)} – filed when you confirm"
    else:
        claim_status = f"{format_inr(claim.amount_paise)} – {claim.status}"
    upi_text = {"none": "no UPI", "sandbox_link": f"UPI request {format_inr(d.upi_paise)} (sandbox link – not a payment)",
                "paid_at_shop": f"UPI {format_inr(d.upi_paise)} collected at the shop (bank match later)"}[upi_kind]
    spoken = (f"{d.delivered_qty} {unit}s delivered, {d.damaged_qty} damaged, cash {format_inr(d.cash_paise)}, {upi_text}, "
              f"approval: {approval}, claim: {claim_status}.")
    return ConfirmationOut(delivered_qty=d.delivered_qty, damaged_qty=d.damaged_qty, unit=unit, cash_paise=d.cash_paise,
                           upi_requested_paise=d.upi_paise if upi_kind == "sandbox_link" else 0, upi_kind=upi_kind,
                           pending_approvals=pending, approval_status=approval, claim_status=claim_status, spoken=spoken)


def _undo_summary(u: UndoTransaction | None, d: Delivery) -> str | None:
    if d.status != "undone" or u is None:
        return None
    parts = [f"{d.order.code} undone with {u.seconds_left} s left"]
    if d.cash_paise:
        parts.append(f"cash entry {format_inr(d.cash_paise)} reversed (no longer recorded – keep the cash aside until the delivery is saved again)")
    if u.cancelled_payment_ids and d.upi_paise:
        parts.append(f"UPI {format_inr(d.upi_paise)} request cancelled" if d.upi_mode == "link" else f"reported UPI {format_inr(d.upi_paise)} reversed")
    if u.withdrawn_claim_ids:
        parts.append(f"damage claim {format_inr(d.damage_value_paise)} withdrawn")
    if u.voided_pod_ref:
        parts.append("proof of delivery voided")
    if d.short_paise:
        parts.append(f"short {format_inr(d.short_paise)} removed from the shop's balance")
    parts.append(f"{len(u.reversed_ledger_ids)} ledger entr{'y' if len(u.reversed_ledger_ids) == 1 else 'ies'} reversed with compensating entries – "
                 "originals kept; the order is open again")
    return "; ".join(parts) + "."


def _confirm_tail(c: ConfirmationOut) -> str:
    return f"Approval: {c.approval_status}. Claim: {c.claim_status}."


def claim_out(c: DamageClaim) -> ClaimOut:
    out = ClaimOut.model_validate(c)
    out.has_photo = c.photo_uri is not None
    return out


def _settlement(d: Delivery, order: Order, payments: list[Payment], claim: DamageClaim | None) -> SettlementOut:
    """Delivery completion, damage claim and payment settlement are reported separately (Phase 4 rule)."""
    cash = sum(p.amount_paise for p in payments if p.method == "cash" and p.status == "received")
    links = [p for p in payments if p.method == "upi" and p.provider != "driver_reported"]
    upi_req = sum(p.amount_paise for p in links if p.status in ("link_sent", "paid"))
    upi_paid = sum(p.amount_paise for p in payments if p.method == "upi" and p.status == "paid")
    reported = sum(p.amount_paise for p in payments if p.method == "upi" and p.status == "reported")
    pending = sum(p.amount_paise for p in links if p.status == "link_sent") + reported
    not_received = sum(p.amount_paise for p in payments if p.provider == "driver_reported" and p.status == "cancelled")
    short_total = d.short_paise + (not_received if d.status == "committed" else 0)
    if d.status == "undone":
        delivery, pay_status = "reversed", "reversed"
    elif d.status == "committed":
        delivery = "completed"
        pay_status = ("short" if short_total else "pending_verification" if reported else
                      "pending_upi" if pending else "settled")
    else:
        delivery, pay_status = "not_completed", "not_started"
    claim_state = (claim.status if claim else ("to_be_created" if d.damaged_qty and d.status != "committed" else "none"))
    if claim_state not in ("none", "to_be_created", "submitted", "approved", "rejected", "withdrawn"):
        claim_state = "submitted"
    line = order.lines[0] if order.lines else None
    unit = line.product.unit if line else "unit"
    price = format_inr(line.unit_price_paise) if line else "?"
    basis = (f"Invoice {order.invoice.number}: {format_inr(order.invoice.amount_paise)}; billed {d.delivered_qty} accepted {unit}s × {price} "
             f"= {format_inr(d.due_paise)}; cash {format_inr(d.cash_paise)}; balance {format_inr(max(d.due_paise - d.cash_paise, 0))}")
    return SettlementOut(
        delivery=delivery, accepted_qty=d.delivered_qty, damaged_qty=d.damaged_qty, returned_qty=d.returned_qty,
        claim=claim_state,  # type: ignore[arg-type]
        payment=PaymentSettlementOut(due_paise=d.due_paise, cash_received_paise=cash, upi_requested_paise=upi_req,
                                     upi_reported_paise=reported,
                                     upi_received_paise=upi_paid, upi_pending_paise=pending, short_paise=short_total,
                                     status=pay_status),  # type: ignore[arg-type]
        reconciled=delivery == "completed" and pay_status == "settled", basis=basis,
    )


def _final_summary(d: Delivery, order: Order, st: SettlementOut, claim: DamageClaim | None) -> str | None:
    if d.status != "committed":
        return None
    unit = order.lines[0].product.unit if order.lines else "unit"
    parts = [f"{order.code} {order.customer.name}: delivery completed – {st.accepted_qty} {unit}s accepted"]
    if st.damaged_qty:
        parts.append(f"{st.damaged_qty} damaged, claim {claim.provider_ref if claim else ''} {st.claim} for {format_inr(d.damage_value_paise)}".replace("  ", " "))
    if st.returned_qty:
        parts.append(f"{st.returned_qty} returned")
    pay = st.payment
    money = [f"cash {format_inr(pay.cash_received_paise)} received"]
    if pay.upi_reported_paise:
        money.append(f"UPI {format_inr(pay.upi_reported_paise)} collected at the shop (reported by the driver – matched with "
                     "the bank later; not a pending link)")
    link_pending = pay.upi_pending_paise - pay.upi_reported_paise
    if link_pending:
        money.append(f"UPI link for {format_inr(link_pending)} sent – payment pending, NOT yet received")
    if pay.upi_received_paise:
        money.append(f"UPI {format_inr(pay.upi_received_paise)} received")
    if d.short_paise:
        money.append(f"short {format_inr(d.short_paise)} approved on credit")
    if pay.short_paise > d.short_paise:
        money.append(f"UPI {format_inr(pay.short_paise - d.short_paise)} reported but NOT received – owed by the shop")
    parts.append(", ".join(money))
    parts.append("fully reconciled" if st.reconciled else "not yet reconciled")
    return "; ".join(parts) + "."


async def to_out(session: AsyncSession, d: Delivery) -> DeliveryOut:
    order = d.order
    facts = order_facts(order)
    approvals = (await session.execute(select(Approval).where(Approval.delivery_id == d.id).order_by(Approval.requested_at))).scalars().all()
    payments = (await session.execute(select(Payment).where(Payment.delivery_id == d.id).order_by(Payment.created_at))).scalars().all()
    claim = (await session.execute(
        select(DamageClaim).where(DamageClaim.delivery_id == d.id).order_by(DamageClaim.created_at.desc()).limit(1)
    )).scalar_one_or_none()
    driver = await session.get(Driver, d.driver_id)
    assert driver is not None
    now = _now()
    undo_tx = (await session.execute(select(UndoTransaction).where(UndoTransaction.delivery_id == d.id, UndoTransaction.status == "completed")
                                     .order_by(UndoTransaction.created_at.desc()).limit(1))).scalar_one_or_none() if d.status == "undone" else None
    upi = next((p for p in reversed(payments) if p.method == "upi"), None)
    return DeliveryOut(
        id=d.id, order_id=order.id, order_code=order.code, customer_name=order.customer.name,
        driver_id=driver.id, driver_name=driver.name, driver_vehicle=driver.vehicle_number, status=d.status,
        ordered_qty=facts.ordered_qty, delivered_qty=d.delivered_qty, damaged_qty=d.damaged_qty,
        returned_qty=d.returned_qty, due_paise=d.due_paise, cash_paise=d.cash_paise, upi_paise=d.upi_paise,
        short_paise=d.short_paise, damage_value_paise=d.damage_value_paise, confidence=d.confidence, pod_ref=d.pod_ref,
        issues=[IssueOut(**i) for i in d.issues],
        items=[DeliveryItemOut.model_validate(i) for i in d.items],
        approvals=[ApprovalOut.model_validate(a) for a in approvals],
        payments=[PaymentOut.model_validate(p) for p in payments],
        upi_link=UpiLinkOut(provider=upi.provider or "", provider_ref=upi.provider_ref or "", short_url=upi.short_url or "",
                            amount_paise=upi.amount_paise, status=_UPI_STATUS_FOR_APP.get(upi.status, upi.status)) if upi else None,
        claim=claim_out(claim) if claim else None,
        session_id=d.session_id,
        created_at=d.created_at, committed_at=d.committed_at, undo_until=d.undo_until,
        read_back=_read_back(d, order, facts.ordered_qty) + " " + _confirm_tail(conf := _confirmation(d, order, list(approvals), claim)),
        confirmation=conf,
        undo_seconds_left=(max(0, math.ceil((d.undo_until - now).total_seconds())) if d.status == "committed" and d.undo_until else None),
        undo_summary=_undo_summary(undo_tx, d), server_time=now,
        driver_confirmed_at=d.driver_confirmed_at, upi_mode=d.upi_mode, upi_reference=d.upi_reference,  # type: ignore[arg-type]
        settlement=(st := _settlement(d, order, list(payments), claim)),
        workflow=[WorkflowStepOut(**w) for w in await workflow.steps_for(session, d.id)],
        final_summary=_final_summary(d, order, st, claim),
    )


async def _assess(session: AsyncSession, d: Delivery, order: Order) -> rules.Assessment:
    with session.no_autoflush:  # a new delivery must never reach the database before it has a status
        dup = await _duplicate_facts(session, order, d.cash_paise + d.upi_paise, exclude_id=d.id)
    return rules.assess(order_facts(order), rules.ProposalFacts(
        delivered_qty=d.delivered_qty, damaged_qty=d.damaged_qty, returned_qty=d.returned_qty,
        cash_paise=d.cash_paise, upi_paise=d.upi_paise, confidence=d.confidence,
    ), dup, _thresholds(), lines=_line_facts(d.items), customer=_customer_facts(order),
        unclear_before=any(i.get("kind") == "low_confidence" for i in (d.issues or [])))


async def _apply_assessment(session: AsyncSession, d: Delivery, order: Order) -> bool:
    """Run the rules on the delivery's current values and set status + approvals accordingly.

    Returns True when approvals were requested (the caller then suspends the agent session)."""
    a = await _assess(session, d, order)
    d.due_paise, d.short_paise, d.damage_value_paise = a.due_paise, a.short_paise, a.damage_value_paise
    d.issues = [i.as_dict() for i in a.issues]
    target = "needs_clarification" if a.needs_clarification else "pending_approval" if a.needs_approval else "pending_confirmation"
    if d.status:
        check_delivery_transition(d.status, target)
    d.status = target
    session.add(d)

    await session.flush()
    await _mark_draft_steps(session, d, order, a, target)
    if target == "pending_approval":
        for issue in a.approval_issues:
            ap = Approval(delivery_id=d.id, kind=issue.kind.value, reason=issue.message,
                          payload={**issue.details, "order_code": order.code, "customer": order.customer.name,
                                   "driver_id": str(d.driver_id)})
            session.add(ap)
            await session.flush()
            record(session, actor=Actor.system(), action="approval.requested", entity=("approval", ap.id),
                   payload={"delivery_id": str(d.id), "kind": ap.kind, "reason": ap.reason, "order_code": order.code,
                            "driver_id": str(d.driver_id), "session_id": str(d.session_id) if d.session_id else None})
        return True
    return False


async def _mark_draft_steps(session: AsyncSession, d: Delivery, order: Order, a: rules.Assessment, target: str) -> None:
    """Record steps 1–8 of the workflow from the facts the rules just used (nothing is guessed)."""
    facts = order_facts(order)
    clarify = [i.message for i in a.issues if i.severity == rules.Severity.CLARIFY]
    approve = [{"kind": i.kind.value, "reason": i.message} for i in a.approval_issues]
    await workflow.mark_many(session, d.id, {
        "identify_driver": ("done", {"driver_id": str(d.driver_id), "order": order.code, "session_id": str(d.session_id) if d.session_id else None}),
        "retrieve_order": ("done", {"order": order.code, "customer": order.customer.name, "ordered_qty": facts.ordered_qty}),
        "retrieve_invoice": ("done", {"invoice": order.invoice.number, "amount_paise": order.invoice.amount_paise}),
        "capture_quantities": ("done", {"accepted": d.delivered_qty, "damaged": d.damaged_qty, "returned": d.returned_qty,
                                        "confidence": d.confidence}),
        "validate_quantities": ("blocked" if clarify else "done", {"issues": clarify} if clarify else
                                {"accepted_plus_damaged_plus_returned": d.delivered_qty + d.damaged_qty + d.returned_qty,
                                 "ordered": facts.ordered_qty}),
        "compute_balance": ("done", {"due_paise": a.due_paise, "cash_paise": d.cash_paise, "upi_paise": d.upi_paise,
                                     "short_paise": a.short_paise, "damage_value_paise": a.damage_value_paise}),
        "policy_check": ("done", {"approval_needed": approve, "policies": ["PAY-SHORT-01", "DMG-CLAIM-01", "CASH-LIMIT-01"]}),
        "approval": ("waiting", {"needed": approve}) if target == "pending_approval" else ("skipped", {"reason": "not required"}),
    })


async def _expire_pending_approvals(session: AsyncSession, delivery_id: uuid.UUID, note: str) -> None:
    for ap in (await session.execute(select(Approval).where(Approval.delivery_id == delivery_id, Approval.status == "pending"))).scalars():
        ap.status, ap.decided_at, ap.decision_note = "expired", _now(), note
        record(session, actor=Actor.system(), action="approval.expired", entity=("approval", ap.id), payload={"note": note})


def _snapshot(d: Delivery) -> dict[str, object]:
    return {"status": d.status, "delivered": d.delivered_qty, "damaged": d.damaged_qty, "returned": d.returned_qty,
            "cash_paise": d.cash_paise, "upi_paise": d.upi_paise, "upi_mode": d.upi_mode, "short_paise": d.short_paise,
            "issues": [i["kind"] for i in d.issues]}


# ---------------------------------------------------------------- read
async def get_order(session: AsyncSession, order_id: uuid.UUID) -> OrderOut:
    o = await load_order(session, order_id)
    return OrderOut(
        id=o.id, code=o.code, status=o.status, route_date=o.route_date, stop_seq=o.stop_seq, driver_id=o.driver_id,
        customer_id=o.customer_id, customer_name=o.customer.name,
        lines=[OrderLineOut(sku=line.sku, name=line.product.name, unit=line.product.unit, qty=line.qty,
                            unit_price_paise=line.unit_price_paise) for line in o.lines],
        ordered_qty=sum(line.qty for line in o.lines), invoice_number=o.invoice.number,
        invoice_paise=o.invoice.amount_paise, invoice_status=o.invoice.status,
    )


async def get_invoice(session: AsyncSession, order_id: uuid.UUID) -> InvoiceOut:
    return InvoiceOut.model_validate((await load_order(session, order_id)).invoice)


async def validate(session: AsyncSession, data: ProposeDeliveryIn) -> AssessmentOut:
    """Dry run: what would happen if this were proposed? Nothing is written."""
    order = await load_order(session, data.order_id)
    if order.driver_id != data.driver_id:
        raise AppError("This order is not on your route", code="ORDER_NOT_ASSIGNED_TO_DRIVER", status_code=403)
    items = _build_items(order, (data.delivered_qty, data.damaged_qty, data.returned_qty), data.items)
    delivered, damaged, returned = _totals_from(items)
    lines = _line_facts(items)
    upi = rules.balance_for_upi(order_facts(order), delivered, data.cash_paise, lines) if data.upi_for_balance else (data.upi_paise or 0)
    dup = await _duplicate_facts(session, order, data.cash_paise + upi, exclude_id=None)
    a = rules.assess(order_facts(order), rules.ProposalFacts(delivered, damaged, returned, data.cash_paise, upi, data.confidence),
                     dup, _thresholds(), lines=lines, customer=_customer_facts(order))
    outcome = "needs_clarification" if a.needs_clarification else "pending_approval" if a.needs_approval else "pending_confirmation"
    return AssessmentOut(order_code=order.code, ordered_qty=order_facts(order).ordered_qty, due_paise=a.due_paise, upi_paise=upi,
                         short_paise=a.short_paise, damage_value_paise=a.damage_value_paise, outcome=outcome,
                         issues=[IssueOut(**i.as_dict()) for i in a.issues])


# ---------------------------------------------------------------- write
async def propose(session: AsyncSession, data: ProposeDeliveryIn, *, idempotency_key: str, actor: Actor | None = None) -> DeliveryOut:
    existing = (await session.execute(select(Delivery).where(Delivery.idempotency_key == idempotency_key))).unique().scalar_one_or_none()
    if existing:
        return await to_out(session, existing)

    watch = Stopwatch()
    actor = actor or Actor.driver(data.driver_id)
    order = await load_order(session, data.order_id, lock=True)
    if order.driver_id != data.driver_id:
        raise AppError("This order is not on your route", code="ORDER_NOT_ASSIGNED_TO_DRIVER", status_code=403)
    await agent_sessions.require_active(session, data.session_id, data.driver_id)

    closed = (await session.execute(
        select(Delivery).where(Delivery.order_id == order.id, Delivery.status == "committed"))).unique().scalar_one_or_none()
    if closed:
        record(session, actor=actor, action="delivery.duplicate_blocked", entity=("order", order.id),
               payload={"order_code": order.code, "existing_delivery_id": str(closed.id), "session_id": str(data.session_id) if data.session_id else None})
        log_action(session, session_id=data.session_id, action="propose_delivery", delivery_id=closed.id,
                   input={"order": order.code}, output={"code": "ORDER_ALREADY_CLOSED"}, status="error")
        await commit(session)
        raise ConflictError(f"{order.code} was already closed – it cannot be closed twice",
                            code="ORDER_ALREADY_CLOSED", details={"delivery_id": str(closed.id), "order_code": order.code})

    in_progress = (await session.execute(
        select(Delivery).where(Delivery.order_id == order.id, Delivery.status.in_(IN_PROGRESS_STATUSES))
    )).unique().scalar_one_or_none()
    if in_progress:
        raise ConflictError("A closure for this order is already in progress – revise it instead",
                            code="DELIVERY_IN_PROGRESS", details={"delivery_id": str(in_progress.id)})

    items = _build_items(order, (data.delivered_qty, data.damaged_qty, data.returned_qty), data.items)
    delivered, damaged, returned = _totals_from(items)
    upi = (rules.balance_for_upi(order_facts(order), delivered, data.cash_paise, _line_facts(items))
           if data.upi_for_balance else (data.upi_paise or 0))
    d = Delivery(order_id=order.id, driver_id=data.driver_id, session_id=data.session_id, delivered_qty=delivered,
                 upi_mode="at_shop" if data.upi_paid_at_shop else "link", upi_reference=data.upi_reference,
                 damaged_qty=damaged, returned_qty=returned, cash_paise=data.cash_paise, upi_paise=upi,
                 confidence=data.confidence, notes=data.notes, due_paise=0, status="", idempotency_key=idempotency_key)
    d.order = order
    d.items = items
    needs_approval = await _apply_assessment(session, d, order)
    record(session, actor=actor, action="delivery.proposed", entity=("delivery", d.id), payload={"order_code": order.code, **_snapshot(d)},
           duration_ms=watch.ms)
    log_action(session, session_id=d.session_id, action="propose_delivery", delivery_id=d.id,
               input=data.model_dump(mode="json", exclude={"driver_id", "session_id"}), output=_snapshot(d), duration_ms=watch.ms)
    if needs_approval:
        await agent_sessions.suspend(session, d.session_id, reason="Waiting for dispatcher approval", delivery_id=d.id)
    await commit(session)
    return await to_out(session, d)


async def revise(session: AsyncSession, delivery_id: uuid.UUID, changes: ReviseDeliveryIn, *, actor: Actor | None = None) -> DeliveryOut:
    """Apply a spoken correction ('40… nahi, 38') and re-run every check (R3)."""
    watch = Stopwatch()
    d = await _load_delivery(session, delivery_id, lock=True)
    if d.status not in IN_PROGRESS_STATUSES:
        raise ConflictError(f"Cannot change a delivery that is {d.status}", code="DELIVERY_NOT_EDITABLE")
    actor = actor or Actor.driver(d.driver_id)
    before = _snapshot(d)

    for field in ("delivered_qty", "damaged_qty", "returned_qty", "cash_paise", "upi_paise", "confidence", "notes"):
        value = getattr(changes, field)
        if value is not None:
            setattr(d, field, value)
    new_items = _build_items(d.order, (d.delivered_qty, d.damaged_qty, d.returned_qty), changes.items)
    d.items.clear()
    await session.flush()
    d.items.extend(new_items)
    d.delivered_qty, d.damaged_qty, d.returned_qty = _totals_from(new_items)
    if changes.upi_for_balance:
        d.upi_paise = rules.balance_for_upi(order_facts(d.order), d.delivered_qty, d.cash_paise, _line_facts(new_items))
    mode_before = d.upi_mode
    if changes.upi_paid_at_shop is not None:
        d.upi_mode = "at_shop" if changes.upi_paid_at_shop else "link"
    if changes.upi_reference is not None:
        d.upi_reference = changes.upi_reference

    if d.driver_confirmed_at is not None and ((d.delivered_qty, d.damaged_qty, d.returned_qty, d.cash_paise, d.upi_paise) != (
            before["delivered"], before["damaged"], before["returned"], before["cash_paise"], before["upi_paise"]) or d.upi_mode != mode_before):
        d.driver_confirmed_at = None   # the driver confirmed different numbers – ask again
        await workflow.mark(session, d.id, "driver_confirmation", "pending", {"reason": "numbers changed after confirmation"}, actor=actor)
    was_waiting = d.status == "pending_approval"
    if was_waiting:
        await _expire_pending_approvals(session, d.id, "Superseded by a correction")
        d.status = "pending_confirmation"  # re-assessed immediately below
    needs_approval = await _apply_assessment(session, d, d.order)
    after = _snapshot(d)
    changed = {k: [before[k], after[k]] for k in ("delivered", "damaged", "returned", "cash_paise", "upi_paise") if before[k] != after[k]}
    record(session, actor=actor, action="delivery.revised", entity=("delivery", d.id),
           payload={"order_code": d.order.code, "changed": changed, "status": d.status, "issues": after["issues"]}, duration_ms=watch.ms)
    log_action(session, session_id=d.session_id, action="revise_delivery", delivery_id=d.id,
               input=changes.model_dump(mode="json", exclude_none=True), output={"changed": changed, **after}, duration_ms=watch.ms)
    if needs_approval and not was_waiting:
        await agent_sessions.suspend(session, d.session_id, reason="Waiting for dispatcher approval", delivery_id=d.id)
    elif was_waiting and not needs_approval:
        await agent_sessions.resume(session, d.session_id, decision="corrected", delivery_id=d.id, delivery_status=d.status)
    await commit(session)
    return await to_out(session, d)


async def driver_confirm(session: AsyncSession, delivery_id: uuid.UUID, *, actor: Actor | None = None) -> DeliveryOut:
    """The driver said yes to the read-back.

    * ready (pending_confirmation) → execute everything now (confirm);
    * waiting for a dispatcher → remember the yes; the closure executes automatically, once, on approval;
    * already saved → return it (never close twice, never repeat);
    * needs clarification → refuse."""
    d = await _load_delivery(session, delivery_id, lock=True)
    actor = actor or Actor.driver(d.driver_id)
    if d.status == "committed":
        return await to_out(session, d)
    if d.status == "pending_confirmation":
        return await confirm(session, delivery_id, actor=actor)
    if d.status == "pending_approval":
        if d.driver_confirmed_at is None:
            d.driver_confirmed_at = _now()
            await workflow.mark(session, d.id, "driver_confirmation", "done",
                                {"at": d.driver_confirmed_at.isoformat(), "executes_on_approval": True}, actor=actor)
            record(session, actor=actor, action="delivery.driver_confirmed", entity=("delivery", d.id),
                   payload={"order_code": d.order.code, "waiting_for": "dispatcher approval"})
            log_action(session, session_id=d.session_id, action="driver_confirmed", delivery_id=d.id,
                       output={"status": d.status, "executes_on_approval": True})
            await commit(session)
        return await to_out(session, d)
    raise ConflictError(f"The delivery is '{d.status}' and can't be confirmed", code="DELIVERY_NOT_READY",
                        details={"status": d.status})


async def confirm(session: AsyncSession, delivery_id: uuid.UUID, *, actor: Actor | None = None) -> DeliveryOut:
    """Driver said yes after the read-back (R13): POD, ledger, payments, claim; opens the undo window."""
    watch = Stopwatch()
    d = await _load_delivery(session, delivery_id, lock=True)
    if d.status == "committed":
        return await to_out(session, d)  # idempotent retry
    check_delivery_transition(d.status, "committed")
    actor = actor or Actor.driver(d.driver_id)
    order = d.order
    facts = order_facts(order)
    customer = await session.get(Customer, order.customer_id, with_for_update=True)
    driver = await session.get(Driver, d.driver_id, with_for_update=True)
    assert customer and driver
    key = f"delivery:{d.id}"

    pod_ref = await sandbox.tms.record_pod(session, order_code=order.code, idempotency_key=f"{key}:pod", payload={
        "items": [{"sku": i.sku, "delivered": i.delivered_qty, "damaged": i.damaged_qty, "returned": i.returned_qty} for i in d.items],
    })
    record(session, actor=Actor.provider(sandbox.tms.name), action="tms.pod_recorded", entity=("order", order.id),
           payload={"order_code": order.code, "pod_ref": pod_ref})

    def ledger(kind: str, amount: int) -> None:
        session.add(LedgerEntry(delivery_id=d.id, driver_id=d.driver_id, customer_id=customer.id, kind=kind,
                                amount_paise=amount, idempotency_key=f"{key}:{kind}"))
        record(session, actor=actor, action=f"ledger.{kind}", entity=("delivery", d.id), payload={"amount_paise": amount, "order_code": order.code})

    if d.cash_paise:
        session.add(Payment(delivery_id=d.id, customer_id=customer.id, method="cash", amount_paise=d.cash_paise, status="received",
                            payer_name=customer.name, paid_at=_now(), idempotency_key=f"{key}:cash"))
        ledger("cash_collected", d.cash_paise)
        driver.cash_in_hand_paise += d.cash_paise
    if d.short_paise:
        ledger("short_payment", d.short_paise)
        customer.outstanding_paise += d.short_paise
    if d.upi_paise and d.upi_mode == "at_shop":
        ref = f"shop:{(d.upi_reference or '').strip() or d.id.hex[:12]}"
        session.add(Payment(delivery_id=d.id, customer_id=customer.id, method="upi", amount_paise=d.upi_paise, status="reported",
                            provider="driver_reported", provider_ref=ref, payer_name=customer.name, idempotency_key=f"{key}:upi"))
        ledger("upi_reported", d.upi_paise)
        record(session, actor=actor, action="upi.reported_paid_at_shop", entity=("delivery", d.id),
               payload={"amount_paise": d.upi_paise, "reference": d.upi_reference, "order_code": order.code,
                        "verified": False})
    elif d.upi_paise:
        link = await providers.upi().create_link(session, amount_paise=d.upi_paise, payer_name=customer.name,
                                             description=f"{order.code} balance", idempotency_key=f"{key}:upi")
        session.add(Payment(delivery_id=d.id, customer_id=customer.id, method="upi", amount_paise=link.amount_paise,
                            status="link_sent", provider=providers.upi().name, provider_ref=link.ref, short_url=link.short_url,
                            payer_name=customer.name, expires_at=link.expires_at, idempotency_key=f"{key}:upi"))
        ledger("upi_requested", d.upi_paise)
        record(session, actor=Actor.provider(providers.upi().name), action="upi.link_created", entity=("delivery", d.id),
               payload={"ref": link.ref, "amount_paise": link.amount_paise, "order_code": order.code})
    if d.damaged_qty:
        high_value_ok = (await session.execute(select(func.count()).select_from(Approval).where(
            Approval.delivery_id == d.id, Approval.kind == "high_value_damage", Approval.status == "approved"))).scalar_one()
        claim_ref = await sandbox.claims.open_claim(session, idempotency_key=f"{key}:claim", payload={
            "order_code": order.code, "damaged_qty": d.damaged_qty, "amount_paise": d.damage_value_paise})
        claim = DamageClaim(delivery_id=d.id, damaged_qty=d.damaged_qty, amount_paise=d.damage_value_paise,
                            provider_ref=claim_ref, status="approved" if high_value_ok else "submitted")
        session.add(claim)
        await session.flush()
        record(session, actor=actor, action="claim.opened", entity=("claim", claim.id),
               payload={"delivery_id": str(d.id), "order_code": order.code, "damaged_qty": d.damaged_qty,
                        "amount_paise": d.damage_value_paise, "provider_ref": claim_ref, "status": claim.status})

    order.status = "delivered" if d.delivered_qty == facts.ordered_qty else "partially_delivered" if d.delivered_qty else "failed"
    order.invoice.status = "settled" if (d.upi_paise == 0 and d.short_paise == 0) else "partially_settled"
    now = _now()
    if d.driver_confirmed_at is None:
        d.driver_confirmed_at = now
    claim_row = (await session.execute(select(DamageClaim).where(DamageClaim.delivery_id == d.id)
                                       .order_by(DamageClaim.created_at.desc()).limit(1))).scalar_one_or_none()
    await session.flush()
    upi_row = (await session.execute(select(Payment).where(Payment.delivery_id == d.id, Payment.method == "upi")
                                     .order_by(Payment.created_at.desc()).limit(1))).scalar_one_or_none()
    await workflow.mark_many(session, d.id, {
        "driver_confirmation": ("done", {"at": d.driver_confirmed_at.isoformat()}),
        "record_cash": ("done", {"amount_paise": d.cash_paise}) if d.cash_paise else ("skipped", {"reason": "no cash"}),
        "upi_link": ("skipped", {"reason": "paid by UPI at the shop (reported) – no link needed",
                                 "reported_paise": d.upi_paise, "ref": upi_row.provider_ref if upi_row else None})
                    if d.upi_paise and d.upi_mode == "at_shop" else
                    ("done", {"amount_paise": d.upi_paise, "ref": upi_row.provider_ref if upi_row else None, "status": "link_sent"})
                    if d.upi_paise else ("skipped", {"reason": "no balance requested by UPI"}),
        "damage_claim": ("done", {"qty": d.damaged_qty, "amount_paise": d.damage_value_paise,
                                  "ref": claim_row.provider_ref if claim_row else None, "status": claim_row.status if claim_row else None})
                        if d.damaged_qty else ("skipped", {"reason": "no damage"}),
        "execute": ("done", {"pod_ref": pod_ref, "order_status": order.status, "invoice_status": order.invoice.status}),
        "payment_settlement": ("waiting", {"upi_reported_paise": d.upi_paise, "needs": "verification"})
                              if d.upi_paise and d.upi_mode == "at_shop" else
                              ("waiting", {"upi_pending_paise": d.upi_paise}) if d.upi_paise else
                              ("done", {"short_paise": d.short_paise, "on_credit": True}) if d.short_paise else
                              ("done", {"settled": True}),
        "final_summary": ("done", {}),
    }, actor=actor)
    d.status, d.committed_at, d.pod_ref = "committed", now, pod_ref
    d.undo_until = now + timedelta(seconds=get_settings().undo_window_seconds)
    record(session, actor=actor, action="delivery.committed", entity=("delivery", d.id), payload={
        "order_code": order.code, "cash_paise": d.cash_paise, "upi_paise": d.upi_paise, "short_paise": d.short_paise,
        "damaged": d.damaged_qty, "undo_until": d.undo_until.isoformat(), "pod_ref": pod_ref,
    }, duration_ms=watch.ms)
    log_action(session, session_id=d.session_id, action="confirm_delivery", delivery_id=d.id,
               output={"status": "committed", "pod_ref": pod_ref, "undo_until": d.undo_until.isoformat()}, duration_ms=watch.ms)
    await commit(session)
    return await to_out(session, d)


async def cancel(session: AsyncSession, delivery_id: uuid.UUID, *, actor: Actor | None = None, reason: str = "Cancelled by driver") -> DeliveryOut:
    d = await _load_delivery(session, delivery_id, lock=True)
    if d.status == "cancelled":
        return await to_out(session, d)
    check_delivery_transition(d.status, "cancelled")
    was_waiting = d.status == "pending_approval"
    await _expire_pending_approvals(session, d.id, reason)
    d.status = "cancelled"
    if was_waiting:
        await agent_sessions.resume(session, d.session_id, decision="cancelled", delivery_id=d.id, delivery_status="cancelled")
    record(session, actor=actor or Actor.driver(d.driver_id), action="delivery.cancelled", entity=("delivery", d.id),
           payload={"order_code": d.order.code, "reason": reason})
    log_action(session, session_id=d.session_id, action="cancel_delivery", delivery_id=d.id, output={"reason": reason})
    await commit(session)
    return await to_out(session, d)


async def _refuse_undo(session: AsyncSession, d: Delivery, actor: Actor, *, code: str, message: str,
                       seconds_left: int | None, details: dict[str, object] | None = None) -> None:
    """Record the refused undo (so the audit shows it was asked for), then raise. Nothing was changed yet."""
    session.add(UndoTransaction(delivery_id=d.id, requested_by_type=actor.type, requested_by_id=actor.id, status="refused",
                                reason=message, seconds_left=seconds_left))
    record(session, actor=actor, action="delivery.undo_refused", entity=("delivery", d.id), payload={"code": code, "reason": message})
    log_action(session, session_id=d.session_id, action="undo_delivery", delivery_id=d.id, status="error", output={"code": code})
    await commit(session)
    raise ConflictError(message, code=code, details=details or {})


async def undo(session: AsyncSession, delivery_id: uuid.UUID, *, actor: Actor | None = None, now: datetime | None = None) -> DeliveryOut:
    """Reverse a committed delivery within the undo window using compensating entries (R14)."""
    watch = Stopwatch()
    d = await _load_delivery(session, delivery_id, lock=True)
    if d.status == "undone":
        return await to_out(session, d)
    check_delivery_transition(d.status, "undone")
    now = now or _now()
    actor = actor or Actor.driver(d.driver_id)
    assert d.undo_until is not None
    seconds_left = int((d.undo_until - now).total_seconds())
    if now > d.undo_until:
        await _refuse_undo(session, d, actor, code="UNDO_WINDOW_EXPIRED", message="The 60-second undo window has closed",
                           seconds_left=0, details={"undo_until": d.undo_until.isoformat()})
    payments = (await session.execute(select(Payment).where(Payment.delivery_id == d.id).with_for_update())).scalars().all()
    if any(p.method == "upi" and p.status == "paid" for p in payments):
        await _refuse_undo(session, d, actor, code="UNDO_BLOCKED_UPI_PAID",
                           message=("This UPI payment is already settled – undo never reverses a completed payment. "
                                    "Ask the dispatcher for a refund instead"), seconds_left=seconds_left)

    order = d.order
    customer = await session.get(Customer, order.customer_id, with_for_update=True)
    driver = await session.get(Driver, d.driver_id, with_for_update=True)
    assert customer and driver
    cancelled: list[str] = []
    for p in payments:
        if p.method == "upi" and p.provider == "driver_reported":
            p.status = "reversed"
        elif p.method == "upi" and p.provider_ref:
            await providers.upi().cancel_link(session, p.provider_ref)
            p.status = "cancelled"
            record(session, actor=Actor.provider(providers.upi().name), action="upi.link_cancelled", entity=("delivery", d.id),
                   payload={"ref": p.provider_ref})
        elif p.method == "cash":
            p.status = "reversed"
        cancelled.append(str(p.id))

    entries = (await session.execute(select(LedgerEntry).where(LedgerEntry.delivery_id == d.id, LedgerEntry.kind != "reversal"))).scalars().all()
    reversed_ids: list[str] = []
    for e in entries:
        session.add(LedgerEntry(delivery_id=d.id, driver_id=e.driver_id, customer_id=e.customer_id, kind="reversal",
                                amount_paise=e.amount_paise, reverses_id=e.id, idempotency_key=f"undo:{e.id}"))
        reversed_ids.append(str(e.id))
        record(session, actor=actor, action="ledger.reversal", entity=("delivery", d.id),
               payload={"reverses": e.kind, "amount_paise": e.amount_paise})
    driver.cash_in_hand_paise -= d.cash_paise
    customer.outstanding_paise -= d.short_paise

    withdrawn: list[str] = []
    for claim in (await session.execute(select(DamageClaim).where(DamageClaim.delivery_id == d.id))).scalars():
        if claim.provider_ref:
            await sandbox.claims.withdraw_claim(session, claim.provider_ref)
        claim.status = "withdrawn"
        withdrawn.append(str(claim.id))
        record(session, actor=actor, action="claim.withdrawn", entity=("claim", claim.id), payload={"delivery_id": str(d.id)})

    if d.pod_ref:
        await sandbox.tms.void_pod(session, d.pod_ref)
        record(session, actor=Actor.provider(sandbox.tms.name), action="tms.pod_voided", entity=("order", order.id), payload={"pod_ref": d.pod_ref})
    order.status = "assigned"
    order.invoice.status = "open"
    d.status = "undone"
    done_steps = {w["step"] for w in await workflow.steps_for(session, d.id) if w["status"] in ("done", "waiting")}
    await workflow.mark_many(session, d.id, {
        k: ("reversed", {"by": "undo", "seconds_left": seconds_left})
        for k in ("record_cash", "upi_link", "damage_claim", "execute", "payment_settlement", "final_summary") if k in done_steps
    }, actor=actor)
    session.add(UndoTransaction(delivery_id=d.id, requested_by_type=actor.type, requested_by_id=actor.id, status="completed",
                                seconds_left=seconds_left, reversed_ledger_ids=reversed_ids, cancelled_payment_ids=cancelled,
                                withdrawn_claim_ids=withdrawn, voided_pod_ref=d.pod_ref))
    record(session, actor=actor, action="delivery.undone", entity=("delivery", d.id),
           payload={"order_code": order.code, "seconds_left": seconds_left, "reversed_entries": len(reversed_ids)}, duration_ms=watch.ms)
    log_action(session, session_id=d.session_id, action="undo_delivery", delivery_id=d.id,
               output={"status": "undone", "seconds_left": seconds_left})
    await commit(session)
    return await to_out(session, d)


async def get(session: AsyncSession, delivery_id: uuid.UUID) -> DeliveryOut:
    return await to_out(session, await _load_delivery(session, delivery_id))


async def history(session: AsyncSession, *, route_date: date | None = None, driver_id: uuid.UUID | None = None,
                  limit: int = 100) -> list[DeliveryOut]:
    stmt = select(Delivery).join(Order, Delivery.order_id == Order.id).order_by(Delivery.created_at.desc()).limit(limit)
    if route_date:
        stmt = stmt.where(Order.route_date == route_date)
    if driver_id:
        stmt = stmt.where(Delivery.driver_id == driver_id)
    rows = (await session.execute(stmt)).unique().scalars().all()
    return [await to_out(session, d) for d in rows]


async def request_approval(session: AsyncSession, delivery_id: uuid.UUID, *, kind: str, reason: str,
                           actor: Actor | None = None) -> DeliveryOut:
    """Ask a dispatcher to decide on an in-progress closure (e.g. audio stayed unclear, or a policy exception).

    Approvals for short payments, big damage and duplicates are created by the rules automatically;
    this is for the cases the rules can't settle on their own.
    """
    if kind not in ("low_confidence", "policy_exception"):
        raise AppError("Only low_confidence or policy_exception approvals can be requested directly",
                       code="APPROVAL_KIND_NOT_ALLOWED", status_code=422)
    reason = reason.strip()
    if len(reason) < 5:
        raise AppError("Give the dispatcher a short reason", code="APPROVAL_REASON_REQUIRED", status_code=422)
    d = await _load_delivery(session, delivery_id, lock=True)
    if d.status == "pending_approval":
        return await to_out(session, d)  # already waiting – nothing new to ask
    check_delivery_transition(d.status, "pending_approval")
    actor = actor or Actor.driver(d.driver_id)
    ap = Approval(delivery_id=d.id, kind=kind, reason=reason[:500],
                  payload={"order_code": d.order.code, "customer": d.order.customer.name, "driver_id": str(d.driver_id),
                           "requested_by": actor.type})
    session.add(ap)
    d.status = "pending_approval"
    await session.flush()
    record(session, actor=actor, action="approval.requested", entity=("approval", ap.id),
           payload={"delivery_id": str(d.id), "kind": kind, "reason": ap.reason, "order_code": d.order.code,
                    "driver_id": str(d.driver_id), "session_id": str(d.session_id) if d.session_id else None})
    log_action(session, session_id=d.session_id, action="request_approval", delivery_id=d.id, input={"kind": kind, "reason": ap.reason})
    await agent_sessions.suspend(session, d.session_id, reason="Waiting for dispatcher approval", delivery_id=d.id)
    await commit(session)
    return await to_out(session, d)
