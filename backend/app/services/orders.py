"""Order Service: the dispatcher adds delivery orders during the day (Phase 10).

A new order goes to the end of the driver's route for today, with its order line and invoice, and is written to
the audit log. The driver app picks it up live; the voice agent finds it through the normal order lookup.
"""

import uuid
from datetime import date

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, NotFoundError
from app.data.models import Customer, Dispatcher, Driver, Invoice, Order, OrderLine, Product
from app.data.seed import today_ist
from app.events.audit import Actor, commit, record
from app.services import deliveries
from app.services.schemas import OrderOut


class CustomerOut(BaseModel):
    id: uuid.UUID
    name: str
    aliases: list[str]
    city: str
    credit_limit_paise: int
    outstanding_paise: int


class ProductOut(BaseModel):
    sku: str
    name: str
    unit: str
    unit_price_paise: int


class NewOrderIn(BaseModel):
    customer_id: uuid.UUID
    driver_id: uuid.UUID
    sku: str = Field(min_length=1, max_length=40)
    qty: int = Field(gt=0, le=10_000)
    route_date: date | None = None


async def list_customers(session: AsyncSession) -> list[CustomerOut]:
    rows = (await session.execute(select(Customer).order_by(Customer.name))).scalars()
    return [CustomerOut(id=c.id, name=c.name, aliases=c.aliases or [], city=c.city, credit_limit_paise=c.credit_limit_paise,
                        outstanding_paise=c.outstanding_paise) for c in rows]


async def list_products(session: AsyncSession) -> list[ProductOut]:
    rows = (await session.execute(select(Product).order_by(Product.name))).scalars()
    return [ProductOut(sku=p.sku, name=p.name, unit=p.unit, unit_price_paise=p.unit_price_paise) for p in rows]


async def _next_code(session: AsyncSession) -> str:
    codes = (await session.execute(select(Order.code))).scalars().all()
    nums = [int(c[4:]) for c in codes if c.startswith("ORD-") and c[4:].isdigit() and int(c[4:]) > 6000]
    return f"ORD-{max(nums, default=6000) + 1}"   # dispatcher-added orders: ORD-6001, ORD-6002, …


async def create_order(session: AsyncSession, data: NewOrderIn) -> OrderOut:
    customer = await session.get(Customer, data.customer_id)
    if customer is None:
        raise NotFoundError("Customer not found", code="CUSTOMER_NOT_FOUND")
    driver = await session.get(Driver, data.driver_id)
    if driver is None or not driver.active:
        raise NotFoundError("Driver not found", code="DRIVER_NOT_FOUND")
    product = await session.get(Product, data.sku)
    if product is None:
        raise NotFoundError("Product not found", code="PRODUCT_NOT_FOUND")
    route_date = data.route_date or today_ist()
    if route_date < today_ist():
        raise AppError("Orders can only be added for today or later", code="ORDER_DATE_IN_PAST", status_code=422)
    last = (await session.execute(select(func.max(Order.stop_seq)).where(
        Order.driver_id == driver.id, Order.route_date == route_date))).scalar_one()
    code = await _next_code(session)
    o = Order(code=code, distributor_id=customer.distributor_id, customer_id=customer.id, driver_id=driver.id,
              route_date=route_date, stop_seq=(last or 0) + 1, status="assigned")
    session.add(o)
    await session.flush()
    amount = data.qty * product.unit_price_paise
    session.add(OrderLine(order_id=o.id, sku=product.sku, qty=data.qty, unit_price_paise=product.unit_price_paise))
    session.add(Invoice(order_id=o.id, number=code.replace("ORD", "INV"), amount_paise=amount))
    disp = (await session.execute(select(Dispatcher).where(Dispatcher.distributor_id == customer.distributor_id).limit(1))).scalar_one_or_none()
    record(session, actor=Actor.dispatcher(disp.id if disp else None), action="order.created",
           entity=("order", o.id), payload={"code": code, "customer": customer.name, "driver": driver.name, "sku": product.sku,
                                            "qty": data.qty, "amount_paise": amount, "stop_seq": o.stop_seq,
                                            "created_by": disp.name if disp else "dispatcher"})
    await commit(session)
    return await deliveries.get_order(session, o.id)


class OrderRow(BaseModel):
    id: uuid.UUID
    code: str
    status: str
    stop_seq: int
    route_date: date
    customer_name: str
    driver_id: uuid.UUID
    driver_name: str
    qty: int
    unit: str
    invoice_paise: int


class AssignIn(BaseModel):
    driver_id: uuid.UUID


class NewDriverIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    phone: str = Field(min_length=6, max_length=20)
    preferred_language: str = Field(pattern="^(hinglish|hi-IN|en-IN|mr-IN|gu-IN)$")
    vehicle_number: str | None = Field(default=None, max_length=20)
    vehicle_type: str | None = Field(default=None, max_length=40)


async def list_orders(session: AsyncSession, route_date: date | None = None) -> list[OrderRow]:
    d = route_date or today_ist()
    rows = (await session.execute(
        select(Order, Customer.name, Driver.name, OrderLine.qty, Product.unit, Invoice.amount_paise)
        .join(Customer, Customer.id == Order.customer_id).join(Driver, Driver.id == Order.driver_id)
        .join(OrderLine, OrderLine.order_id == Order.id).join(Product, Product.sku == OrderLine.sku)
        .join(Invoice, Invoice.order_id == Order.id)
        .where(Order.route_date == d).order_by(Driver.code, Order.stop_seq))).unique().all()
    return [OrderRow(id=o.id, code=o.code, status=o.status, stop_seq=o.stop_seq, route_date=o.route_date, customer_name=cn,
                     driver_id=o.driver_id, driver_name=dn, qty=q, unit=u, invoice_paise=amt) for o, cn, dn, q, u, amt in rows]


async def assign_order(session: AsyncSession, order_id: uuid.UUID, data: AssignIn) -> OrderRow:
    """Move an open order to another delivery partner (end of their route)."""
    o = (await session.execute(select(Order).where(Order.id == order_id).with_for_update(of=Order))).unique().scalar_one_or_none()
    if o is None:
        raise NotFoundError("Order not found", code="ORDER_NOT_FOUND")
    if o.status != "assigned":
        raise AppError("Only orders that are not delivered yet can be reassigned", code="ORDER_NOT_OPEN", status_code=409)
    driver = await session.get(Driver, data.driver_id)
    if driver is None or not driver.active:
        raise NotFoundError("Driver not found", code="DRIVER_NOT_FOUND")
    from app.data.models import Delivery
    from app.data.models import IN_PROGRESS_STATUSES
    busy = (await session.execute(select(func.count()).select_from(Delivery).where(
        Delivery.order_id == o.id, Delivery.status.in_(IN_PROGRESS_STATUSES)))).scalar_one()
    if busy:
        raise AppError("A closure for this order is in progress – finish or cancel it first", code="ORDER_IN_PROGRESS", status_code=409)
    if driver.id != o.driver_id:
        old = await session.get(Driver, o.driver_id)
        last = (await session.execute(select(func.max(Order.stop_seq)).where(
            Order.driver_id == driver.id, Order.route_date == o.route_date))).scalar_one()
        o.driver_id, o.stop_seq = driver.id, (last or 0) + 1
        disp = (await session.execute(select(Dispatcher).limit(1))).scalar_one_or_none()
        record(session, actor=Actor.dispatcher(disp.id if disp else None), action="order.reassigned", entity=("order", o.id),
               payload={"code": o.code, "from": old.name if old else None, "to": driver.name})
        await commit(session)
    return next(r for r in await list_orders(session, o.route_date) if r.id == o.id)


async def create_driver(session: AsyncSession, data: NewDriverIn) -> Driver:
    from app.data.seed import hash_pin
    from app.data.models import Distributor
    dist = (await session.execute(select(Distributor).limit(1))).scalar_one()
    codes = (await session.execute(select(Driver.code))).scalars().all()
    n = max([int(c[2:]) for c in codes if c.startswith("D-") and c[2:].isdigit()], default=100) + 1
    d = Driver(code=f"D-{n}", distributor_id=dist.id, name=data.name, phone=data.phone, preferred_language=data.preferred_language,
               vehicle_number=data.vehicle_number, vehicle_type=data.vehicle_type, pin_hash=hash_pin("1234", f"D-{n}"))
    session.add(d)
    await session.flush()
    disp = (await session.execute(select(Dispatcher).limit(1))).scalar_one_or_none()
    record(session, actor=Actor.dispatcher(disp.id if disp else None), action="driver.created", entity=("driver", d.id),
           payload={"code": d.code, "name": d.name})
    await commit(session)
    return d


class NewCustomerIn(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    owner: str | None = Field(default=None, max_length=80, description="Owner's name as drivers say it, e.g. 'Kaushal ji'")
    city: str = Field(default="Indore", min_length=2, max_length=80)
    phone: str | None = Field(default=None, max_length=20)
    credit_limit_rupees: int = Field(default=50_000, ge=0, le=10_000_000)
    cheque_allowed: bool = False


class NewProductIn(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    unit: str = Field(pattern="^(carton|tin|box|bag|piece|crate|bottle|packet)$")
    price_rupees: int = Field(gt=0, le=1_000_000)
    sku: str | None = Field(default=None, max_length=40, pattern="^[A-Z0-9_-]+$")


async def create_customer(session: AsyncSession, data: NewCustomerIn) -> CustomerOut:
    from app.data.models import Distributor
    name = data.name.strip()
    if (await session.execute(select(Customer).where(func.lower(Customer.name) == name.lower()))).first():
        raise AppError("A shop with this name already exists", code="CUSTOMER_EXISTS", status_code=409)
    dist = (await session.execute(select(Distributor).limit(1))).scalar_one()
    first = name.split()[0]
    aliases = [a for a in dict.fromkeys([name, first, f"{first} ji", *( [data.owner.strip(), f"{data.owner.strip().split()[0]} ji"] if data.owner else [])]) if a]
    c = Customer(distributor_id=dist.id, name=name, aliases=aliases, city=data.city.strip(), phone=data.phone,
                 credit_limit_paise=data.credit_limit_rupees * 100, outstanding_paise=0, cheque_allowed=data.cheque_allowed)
    session.add(c)
    await session.flush()
    disp = (await session.execute(select(Dispatcher).limit(1))).scalar_one_or_none()
    record(session, actor=Actor.dispatcher(disp.id if disp else None), action="customer.created", entity=("customer", c.id),
           payload={"name": c.name, "aliases": aliases})
    await commit(session)
    return CustomerOut(id=c.id, name=c.name, aliases=c.aliases, city=c.city, credit_limit_paise=c.credit_limit_paise,
                       outstanding_paise=c.outstanding_paise)


async def create_product(session: AsyncSession, data: NewProductIn) -> ProductOut:
    import re
    sku = data.sku or (re.sub(r"[^A-Z0-9]", "", data.name.upper())[:10] or "ITEM")
    base, n = sku, 1
    while await session.get(Product, sku) is not None:
        if data.sku:
            raise AppError("A product with this SKU already exists", code="PRODUCT_EXISTS", status_code=409)
        n += 1
        sku = f"{base}{n}"
    p = Product(sku=sku, name=data.name.strip(), unit=data.unit, unit_price_paise=data.price_rupees * 100)
    session.add(p)
    disp = (await session.execute(select(Dispatcher).limit(1))).scalar_one_or_none()
    record(session, actor=Actor.dispatcher(disp.id if disp else None), action="product.created", entity=("product", sku),
           payload={"name": p.name, "unit": p.unit, "price_paise": p.unit_price_paise})
    await commit(session)
    return ProductOut(sku=p.sku, name=p.name, unit=p.unit, unit_price_paise=p.unit_price_paise)
