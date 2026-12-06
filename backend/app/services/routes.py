"""Driver route context and spoken-name → order matching."""

import re
import unicodedata
import uuid
from datetime import date
from difflib import SequenceMatcher

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.data.models import Delivery, Driver, LedgerEntry, Order
from app.services.schemas import OrderLineOut, OrderMatch, ReconciliationRow, RouteOut, StopOut

_HONORIFICS = {
    # Latin script / Hinglish
    "ji", "bhai", "bhaiya", "sahab", "saheb", "seth", "anna", "kaka", "ka", "ki", "ke", "ko", "wale", "waale",
    "shop", "store", "stores", "traders", "the",
    # Devanagari (Hindi, Marathi)
    "जी", "भाई", "भैया", "साहब", "सेठ", "काका", "का", "की", "के", "वाले",
    # Gujarati
    "ભાઈ", "શેઠ", "જી",
}


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower()
    words = re.findall(r"[\wऀ-෿]+", text)
    return " ".join(w for w in words if w not in _HONORIFICS)


def match_score(hint: str, candidates: list[str]) -> float:
    """Best similarity between a spoken hint and a customer's name/aliases (0–1)."""
    h = _norm(hint)
    if not h:
        return 0.0
    best = 0.0
    for c in candidates:
        n = _norm(c)
        if not n:
            continue
        if h == n or h in n.split() or n in h:
            best = max(best, 0.95)
        best = max(best, SequenceMatcher(None, h, n).ratio())
    return round(best, 3)


async def _driver(session: AsyncSession, driver_id: uuid.UUID) -> Driver:
    d = await session.get(Driver, driver_id)
    if d is None:
        raise NotFoundError("Driver not found", code="DRIVER_NOT_FOUND")
    return d


async def route(session: AsyncSession, driver_id: uuid.UUID, route_date: date) -> RouteOut:
    driver = await _driver(session, driver_id)
    orders = (await session.execute(
        select(Order).where(Order.driver_id == driver_id, Order.route_date == route_date).order_by(Order.stop_seq)
    )).unique().scalars().all()
    stops = [
        StopOut(
            order_id=o.id, order_code=o.code, stop_seq=o.stop_seq, status=o.status,
            customer_id=o.customer.id, customer_name=o.customer.name, customer_aliases=o.customer.aliases,
            city=o.customer.city,
            lines=[OrderLineOut(sku=line.sku, name=line.product.name, unit=line.product.unit, qty=line.qty,
                                unit_price_paise=line.unit_price_paise) for line in o.lines],
            ordered_qty=sum(line.qty for line in o.lines),
            invoice_number=o.invoice.number, invoice_paise=o.invoice.amount_paise, invoice_status=o.invoice.status,
        )
        for o in orders
    ]
    return RouteOut(driver_id=driver.id, driver_name=driver.name, preferred_language=driver.preferred_language,
                    route_date=route_date, cash_in_hand_paise=driver.cash_in_hand_paise, stops=stops)


async def find_orders(session: AsyncSession, driver_id: uuid.UUID, route_date: date, hint: str, limit: int = 3) -> list[OrderMatch]:
    """Resolve 'Sharma ji', 'शर्मा ट्रेडर्स' or 'ORD-1042' to today's orders, best first."""
    orders = (await session.execute(
        select(Order).where(Order.driver_id == driver_id, Order.route_date == route_date)
    )).unique().scalars().all()
    matches = []
    for o in orders:
        score = 1.0 if hint.strip().upper() == o.code else match_score(hint, [o.customer.name, *o.customer.aliases])
        matches.append(OrderMatch(order_id=o.id, order_code=o.code, customer_name=o.customer.name, score=score))
    matches.sort(key=lambda m: m.score, reverse=True)
    return [m for m in matches if m.score >= 0.5][:limit]


async def reconciliation(session: AsyncSession, route_date: date) -> list[ReconciliationRow]:
    """Expected vs collected per driver for a day – committed deliveries only, reversals netted out."""
    signed = case((LedgerEntry.kind == "reversal", -LedgerEntry.amount_paise), else_=LedgerEntry.amount_paise)
    rows: list[ReconciliationRow] = []
    drivers = (await session.execute(
        select(Driver).join(Order, Order.driver_id == Driver.id).where(Order.route_date == route_date).distinct().order_by(Driver.name)
    )).scalars().all()
    for drv in drivers:
        committed = (await session.execute(
            select(func.count(), func.coalesce(func.sum(Delivery.due_paise), 0))
            .select_from(Delivery).join(Order, Delivery.order_id == Order.id)
            .where(Delivery.driver_id == drv.id, Order.route_date == route_date, Delivery.status == "committed")
        )).one()

        async def total(kind: str, _drv: Driver = drv) -> int:
            # Each entry counts once; its reversal (if any) subtracts it again.
            originals = select(LedgerEntry.id).join(Delivery, LedgerEntry.delivery_id == Delivery.id).join(
                Order, Delivery.order_id == Order.id).where(
                LedgerEntry.driver_id == _drv.id, LedgerEntry.kind == kind, Order.route_date == route_date)
            value = (await session.execute(select(func.coalesce(func.sum(signed), 0)).where(
                (LedgerEntry.id.in_(originals)) | (LedgerEntry.reverses_id.in_(originals))))).scalar_one()
            return int(value)

        upi_req, upi_rec = await total("upi_requested"), await total("upi_received")
        rows.append(ReconciliationRow(
            driver_id=drv.id, driver_name=drv.name, deliveries=committed[0], due_paise=int(committed[1]),
            cash_paise=await total("cash_collected"), upi_requested_paise=upi_req, upi_received_paise=upi_rec,
            upi_pending_paise=max(upi_req - upi_rec, 0), short_paise=await total("short_payment"),
            cash_in_hand_paise=drv.cash_in_hand_paise,
        ))
    return rows
