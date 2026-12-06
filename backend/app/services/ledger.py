"""Ledger Service: cash entries, customer outstanding balance and day-end reconciliation records."""

import uuid
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.data.models import Customer, Driver, LedgerEntry, Payment, ReconciliationRecord
from app.data.seed import today_ist
from app.events.audit import Actor, commit, record
from app.services import routes
from app.services.schemas import CloseDayIn, CustomerBalanceOut, LedgerEntryOut, ReconciliationRecordOut


async def entries(session: AsyncSession, *, delivery_id: uuid.UUID | None = None, driver_id: uuid.UUID | None = None,
                  limit: int = 200) -> list[LedgerEntryOut]:
    stmt = select(LedgerEntry).order_by(LedgerEntry.created_at.desc()).limit(limit)
    if delivery_id:
        stmt = stmt.where(LedgerEntry.delivery_id == delivery_id)
    if driver_id:
        stmt = stmt.where(LedgerEntry.driver_id == driver_id)
    return [LedgerEntryOut.model_validate(e) for e in (await session.execute(stmt)).scalars()]


async def customer_balance(session: AsyncSession, customer_id: uuid.UUID) -> CustomerBalanceOut:
    c = await session.get(Customer, customer_id)
    if c is None:
        raise NotFoundError("Customer not found", code="CUSTOMER_NOT_FOUND")
    upi_pending = (await session.execute(select(func.coalesce(func.sum(Payment.amount_paise), 0)).where(
        Payment.customer_id == customer_id, Payment.method == "upi", Payment.status == "link_sent"))).scalar_one()
    exposure = c.outstanding_paise + int(upi_pending)
    return CustomerBalanceOut(
        customer_id=c.id, customer_name=c.name, credit_limit_paise=c.credit_limit_paise, outstanding_paise=c.outstanding_paise,
        upi_pending_paise=int(upi_pending), total_exposure_paise=exposure,
        available_credit_paise=max(c.credit_limit_paise - exposure, 0), over_limit=c.credit_limit_paise > 0 and exposure > c.credit_limit_paise,
    )


def _status(deliveries: int, expected: int, cash: int, upi_received: int, upi_pending: int) -> str:
    if deliveries == 0:
        return "not_started"
    if expected == cash + upi_received:
        return "reconciled"
    return "upi_pending" if upi_pending > 0 else "short"


async def close_day(session: AsyncSession, data: CloseDayIn) -> ReconciliationRecordOut:
    """Freeze a driver's numbers for the day. Calling it again returns the same record."""
    route_date = data.route_date or today_ist()
    existing = (await session.execute(select(ReconciliationRecord).where(
        ReconciliationRecord.driver_id == data.driver_id, ReconciliationRecord.route_date == route_date))).scalar_one_or_none()
    if existing:
        return ReconciliationRecordOut.model_validate(existing)
    if await session.get(Driver, data.driver_id) is None:
        raise NotFoundError("Driver not found", code="DRIVER_NOT_FOUND")
    row = next((r for r in await routes.reconciliation(session, route_date) if r.driver_id == data.driver_id), None)
    if row is None:
        raise NotFoundError("This driver has no route on that day", code="NO_ROUTE")
    rec = ReconciliationRecord(
        driver_id=data.driver_id, route_date=route_date, deliveries=row.deliveries, expected_paise=row.due_paise,
        cash_paise=row.cash_paise, upi_received_paise=row.upi_received_paise, upi_pending_paise=row.upi_pending_paise,
        short_paise=row.short_paise, cash_in_hand_paise=row.cash_in_hand_paise, closed_by=data.dispatcher_id,
        status=_status(row.deliveries, row.due_paise, row.cash_paise, row.upi_received_paise, row.upi_pending_paise),
    )
    session.add(rec)
    await session.flush()
    record(session, actor=Actor.dispatcher(data.dispatcher_id), action="reconciliation.closed", entity=("driver", data.driver_id),
           payload={"route_date": route_date.isoformat(), "status": rec.status, "expected_paise": rec.expected_paise})
    await commit(session)
    return ReconciliationRecordOut.model_validate(rec)


async def records(session: AsyncSession, route_date: date | None = None) -> list[ReconciliationRecordOut]:
    stmt = select(ReconciliationRecord).order_by(ReconciliationRecord.route_date.desc(), ReconciliationRecord.created_at)
    if route_date:
        stmt = stmt.where(ReconciliationRecord.route_date == route_date)
    return [ReconciliationRecordOut.model_validate(r) for r in (await session.execute(stmt)).scalars()]

