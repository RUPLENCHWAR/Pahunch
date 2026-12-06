"""UPI Service: simulated payment links (sandbox) and their status. No real money moves."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.data.models import Customer, Delivery, LedgerEntry, Payment
from app.events.audit import Actor, commit, record
from app import providers
from app.providers import sandbox
from app.services import workflow
from app.services.schemas import PaymentOut, VerifyUpiIn


async def get_payment(session: AsyncSession, payment_id: uuid.UUID) -> PaymentOut:
    p = await session.get(Payment, payment_id)
    if p is None:
        raise NotFoundError("Payment not found", code="PAYMENT_NOT_FOUND")
    return PaymentOut.model_validate(p)


async def by_reference(session: AsyncSession, provider_ref: str) -> PaymentOut:
    p = (await session.execute(select(Payment).where(Payment.provider_ref == provider_ref))).scalar_one_or_none()
    if p is None:
        raise NotFoundError("Payment link not found", code="UPI_LINK_NOT_FOUND")
    return PaymentOut.model_validate(p)


async def simulate_upi_payment(session: AsyncSession, provider_ref: str) -> PaymentOut:
    """Demo control standing in for the gateway's 'payment.captured' webhook (mock provider only)."""
    if providers.upi().name != sandbox.upi.name:
        raise ConflictError("With Razorpay test mode, pay on the test checkout page – the status comes from Razorpay",
                            code="UPI_SIMULATE_NOT_ALLOWED")
    return await confirm_link_paid(session, provider_ref)


async def sync_from_provider(session: AsyncSession, provider_ref: str) -> PaymentOut:
    """Ask the gateway (Razorpay test mode) whether the link was paid; record it if so. Safe to call repeatedly."""
    up = providers.upi()
    if not hasattr(up, "fetch_status"):
        raise ConflictError("The mock provider has nothing to sync", code="UPI_SYNC_NOT_SUPPORTED")
    if await up.fetch_status(provider_ref) == "paid":
        return await confirm_link_paid(session, provider_ref)
    return await by_reference(session, provider_ref)


async def confirm_link_paid(session: AsyncSession, provider_ref: str) -> PaymentOut:
    """The gateway confirmed the payment (webhook, sync or the mock's simulate). Idempotent."""
    p = (await session.execute(select(Payment).where(Payment.provider_ref == provider_ref).with_for_update())).scalar_one_or_none()
    if p is None or p.method != "upi":
        raise NotFoundError("Payment link not found", code="UPI_LINK_NOT_FOUND")
    if p.status == "paid":
        return PaymentOut.model_validate(p)  # webhooks can arrive twice
    if p.status != "link_sent":
        raise ConflictError(f"Link is {p.status}, it can't be paid", code="UPI_LINK_NOT_PAYABLE")
    await providers.upi().mark_paid(session, provider_ref)
    p.status, p.paid_at = "paid", datetime.now(UTC)
    d = (await session.execute(select(Delivery).where(Delivery.id == p.delivery_id))).unique().scalar_one()
    session.add(LedgerEntry(delivery_id=d.id, driver_id=d.driver_id, customer_id=p.customer_id, kind="upi_received",
                            amount_paise=p.amount_paise, idempotency_key=f"upi-paid:{provider_ref}"))
    if d.short_paise == 0:
        d.order.invoice.status = "settled"
    await workflow.mark(session, d.id, "payment_settlement", "done",
                        {"upi_received_paise": p.amount_paise, "ref": provider_ref, "settled": d.short_paise == 0},
                        actor=Actor.provider(providers.upi().name))
    record(session, actor=Actor.provider(providers.upi().name), action="upi.payment_received", entity=("delivery", d.id),
           payload={"ref": provider_ref, "amount_paise": p.amount_paise, "order_code": d.order.code})
    await commit(session)
    return PaymentOut.model_validate(p)


async def verify_reported_upi(session: AsyncSession, payment_id: uuid.UUID, data: VerifyUpiIn) -> PaymentOut:
    """A UPI payment the driver reported as paid at the shop is checked (dispatcher / bank statement).

    received     → 'paid': ledger upi_received, invoice settled (if nothing else is owed), workflow settled.
    not_received → 'cancelled': the amount becomes money the shop still owes (short payment on its account).
    Repeating the same decision is a no-op (idempotent)."""
    p = (await session.execute(select(Payment).where(Payment.id == payment_id).with_for_update())).scalar_one_or_none()
    if p is None or p.method != "upi" or p.provider != "driver_reported":
        raise NotFoundError("Reported UPI payment not found", code="REPORTED_UPI_NOT_FOUND")
    target = "paid" if data.decision == "received" else "cancelled"
    if p.status == target:
        return PaymentOut.model_validate(p)
    if p.status != "reported":
        raise ConflictError(f"Payment is {p.status} and can't be verified", code="UPI_NOT_VERIFIABLE")
    actor = Actor.dispatcher(data.dispatcher_id)
    d = (await session.execute(select(Delivery).where(Delivery.id == p.delivery_id).with_for_update(of=Delivery))).unique().scalar_one()
    if target == "paid":
        p.status, p.paid_at = "paid", datetime.now(UTC)
        session.add(LedgerEntry(delivery_id=d.id, driver_id=d.driver_id, customer_id=p.customer_id, kind="upi_received",
                                amount_paise=p.amount_paise, idempotency_key=f"upi-verified:{p.id}"))
        if d.short_paise == 0:
            d.order.invoice.status = "settled"
        await workflow.mark(session, d.id, "payment_settlement", "done",
                            {"upi_verified_paise": p.amount_paise, "by": "dispatcher", "note": data.note}, actor=actor)
    else:
        p.status = "cancelled"
        customer = await session.get(Customer, p.customer_id, with_for_update=True)
        assert customer is not None
        customer.outstanding_paise += p.amount_paise
        session.add(LedgerEntry(delivery_id=d.id, driver_id=d.driver_id, customer_id=p.customer_id, kind="short_payment",
                                amount_paise=p.amount_paise, idempotency_key=f"upi-not-received:{p.id}"))
        await workflow.mark(session, d.id, "payment_settlement", "failed",
                            {"upi_not_received_paise": p.amount_paise, "now_owed_by_shop": True, "note": data.note}, actor=actor)
    record(session, actor=actor, action=f"upi.reported_{'verified' if target == 'paid' else 'not_received'}",
           entity=("delivery", d.id), payload={"payment_id": str(p.id), "amount_paise": p.amount_paise,
                                               "order_code": d.order.code, "note": data.note})
    await commit(session)
    return PaymentOut.model_validate(p)
