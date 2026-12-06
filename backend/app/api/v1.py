"""REST API v1 – thin layer: parse, call one service, return. No business rules here.

Interactive documentation: /docs (Swagger UI) and /redoc. Every write needs an `Idempotency-Key` header.
"""

import asyncio
import os
import uuid
from datetime import date
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, Header, Query, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.errors import AppError
from app.data.db import get_session, get_sessionmaker
from app.data.models import AuditLog, Driver, Order, UndoTransaction
from app.data.models import OpsEvent as OpsEventRow
from app.data.seed import reset_demo_data, today_ist
from app.events.audit import Actor, bus, event_to_dict, record, verify_chain
from app.services import analytics, agent_sessions, approvals, claims, deliveries, idempotency, ledger, orders, payments, policies, routes
from app.services.schemas import (
    ProposeDeliveryIn,
    VerifyUpiIn,
    ApprovalOut,
    AssessmentOut,
    ClaimOut,
    CloseDayIn,
    CustomerBalanceOut,
    DecisionIn,
    DeliveryOut,
    DriverOut,
    InvoiceOut,
    LedgerEntryOut,
    OrderMatch,
    OrderOut,
    PaymentOut,
    PolicyAskIn,
    PolicyAskOut,
    PolicyCheckIn,
    PolicyCheckOut,
    PolicyOut,
    ProposeDeliveryIn,
    ReconciliationRecordOut,
    ReconciliationRow,
    ReviseDeliveryIn,
    RouteOut,
    SessionIn,
    SessionOut,
    UndoTransactionOut,
)


class ErrorDetail(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = {}


class ErrorOut(BaseModel):
    """Every error uses this shape."""

    error: ErrorDetail
    correlation_id: str | None


ERRORS: dict[int | str, dict[str, Any]] = {
    code: {"model": ErrorOut, "description": text}
    for code, text in {400: "Business rule refused the request", 403: "Not allowed", 404: "Not found",
                       409: "Conflict / illegal state change", 422: "Validation failed or idempotency key reused"}.items()
}

router = APIRouter(prefix="/api/v1", responses=ERRORS)
sandbox_router = APIRouter(prefix="/sandbox", tags=["sandbox (mock external systems)"], responses=ERRORS)
ws_router = APIRouter()

Session = Annotated[AsyncSession, Depends(get_session)]
IdemKey = Annotated[str, Header(alias="Idempotency-Key", min_length=8, max_length=120,
                                description="Unique per intended action; retries with the same key return the first result")]


def _tag(request: Request, session: AsyncSession) -> None:
    session.info["correlation_id"] = getattr(request.state, "correlation_id", None)


# ================================================================ drivers and routes
@router.get("/drivers", response_model=list[DriverOut], tags=["drivers"], summary="Active drivers")
async def list_drivers(session: Session) -> list[DriverOut]:
    rows = (await session.execute(select(Driver).where(Driver.active.is_(True)).order_by(Driver.code))).scalars()
    return [DriverOut.model_validate(d) for d in rows]


@router.get("/drivers/{driver_id}/route", response_model=RouteOut, tags=["drivers"], summary="A driver's stops for a day")
async def get_route(driver_id: uuid.UUID, session: Session, route_date: date | None = Query(None, alias="date")) -> RouteOut:
    return await routes.route(session, driver_id, route_date or today_ist())


@router.get("/drivers/{driver_id}/orders/search", response_model=list[OrderMatch], tags=["drivers"],
            summary="Match a spoken shop name to today's orders", description="Handles honorifics and Devanagari/Gujarati script.")
async def search_orders(driver_id: uuid.UUID, session: Session, q: str = Query(min_length=1, max_length=80),
                        route_date: date | None = Query(None, alias="date")) -> list[OrderMatch]:
    return await routes.find_orders(session, driver_id, route_date or today_ist(), q)


# ================================================================ order service (dispatcher adds orders live)
@router.get("/customers", response_model=list[orders.CustomerOut], tags=["order service"], summary="Customers (shops)")
async def list_customers(session: Session) -> list[orders.CustomerOut]:
    return await orders.list_customers(session)


@router.post("/customers", response_model=orders.CustomerOut, status_code=201, tags=["order service"], summary="Add a shop")
async def create_customer(data: orders.NewCustomerIn, request: Request, session: Session) -> orders.CustomerOut:
    _tag(request, session)
    return await orders.create_customer(session, data)


@router.post("/products", response_model=orders.ProductOut, status_code=201, tags=["order service"], summary="Add a product")
async def create_product(data: orders.NewProductIn, request: Request, session: Session) -> orders.ProductOut:
    _tag(request, session)
    return await orders.create_product(session, data)


@router.get("/products", response_model=list[orders.ProductOut], tags=["order service"], summary="Products with prices")
async def list_products(session: Session) -> list[orders.ProductOut]:
    return await orders.list_products(session)


@router.post("/orders", response_model=OrderOut, status_code=201, tags=["order service"],
             summary="Add a delivery order to a driver's route (dispatcher)",
             description="Goes to the end of the driver's route for the day, with order line and invoice. Audited; the driver app "
                         "shows it within seconds and the voice agent can close it.")
async def create_order(data: orders.NewOrderIn, request: Request, session: Session, key: IdemKey) -> Any:
    _tag(request, session)
    return await idempotency.run_once(session, key=key, scope="create-order", body=data.model_dump(mode="json"),
                                      work=lambda: orders.create_order(session, data))


@router.get("/orders", response_model=list[orders.OrderRow], tags=["order service"], summary="All orders for a day (all drivers)")
async def list_orders(session: Session, route_date: date | None = Query(None, alias="date")) -> list[orders.OrderRow]:
    return await orders.list_orders(session, route_date)


@router.post("/orders/{order_id}/assign", response_model=orders.OrderRow, tags=["order service"],
             summary="Assign an open order to another delivery partner")
async def assign_order(order_id: uuid.UUID, data: orders.AssignIn, request: Request, session: Session) -> orders.OrderRow:
    _tag(request, session)
    return await orders.assign_order(session, order_id, data)


@router.post("/drivers", response_model=DriverOut, status_code=201, tags=["drivers"], summary="Add a delivery partner")
async def create_driver(data: orders.NewDriverIn, request: Request, session: Session) -> DriverOut:
    _tag(request, session)
    return DriverOut.model_validate(await orders.create_driver(session, data))


# ================================================================ delivery service
@router.get("/orders/{order_id}", response_model=OrderOut, tags=["delivery service"], summary="Get order")
async def get_order(order_id: uuid.UUID, session: Session) -> OrderOut:
    return await deliveries.get_order(session, order_id)


@router.get("/orders/{order_id}/invoice", response_model=InvoiceOut, tags=["delivery service"], summary="Get invoice")
async def get_invoice(order_id: uuid.UUID, session: Session) -> InvoiceOut:
    return await deliveries.get_invoice(session, order_id)


@router.post("/deliveries/validate", response_model=AssessmentOut, tags=["delivery service"],
             summary="Validate delivered quantities (dry run)", description="Runs every rule, including duplicate detection, and saves nothing.")
async def validate_delivery(body: ProposeDeliveryIn, session: Session) -> AssessmentOut:
    return await deliveries.validate(session, body)


@router.post("/deliveries/propose", response_model=DeliveryOut, tags=["delivery service"], summary="Propose a delivery closure",
             description="Creates a delivery attempt. Rules decide: needs_clarification, pending_approval or pending_confirmation.")
async def propose_delivery(body: ProposeDeliveryIn, request: Request, session: Session, key: IdemKey) -> Any:
    _tag(request, session)
    return await deliveries.propose(session, body, idempotency_key=key)


@router.patch("/deliveries/{delivery_id}", response_model=DeliveryOut, tags=["delivery service"], summary="Correct a proposal")
async def revise_delivery(delivery_id: uuid.UUID, body: ReviseDeliveryIn, request: Request, session: Session, key: IdemKey) -> Any:
    _tag(request, session)
    return await idempotency.run_once(session, key=key, scope=f"revise:{delivery_id}", body=body,
                                      work=lambda: deliveries.revise(session, delivery_id, body))


@router.post("/deliveries/{delivery_id}/confirm", response_model=DeliveryOut, tags=["delivery service"], summary="Close the delivery",
             description="The driver confirmed the read-back. If ready: records POD, payments, ledger and claim in one transaction and "
                         "opens a 60 s undo window. If a dispatcher must still approve: the confirmation is stored and the "
                         "closure executes automatically, once, on approval. Already closed: returns the saved closure.")
async def confirm_delivery(delivery_id: uuid.UUID, request: Request, session: Session, key: IdemKey) -> Any:
    _tag(request, session)
    return await idempotency.run_once(session, key=key, scope=f"confirm:{delivery_id}", body={},
                                      work=lambda: deliveries.driver_confirm(session, delivery_id))


@router.post("/deliveries/{delivery_id}/cancel", response_model=DeliveryOut, tags=["delivery service"], summary="Cancel a proposal")
async def cancel_delivery(delivery_id: uuid.UUID, request: Request, session: Session, key: IdemKey) -> Any:
    _tag(request, session)
    return await idempotency.run_once(session, key=key, scope=f"cancel:{delivery_id}", body={},
                                      work=lambda: deliveries.cancel(session, delivery_id))


@router.post("/deliveries/{delivery_id}/undo", response_model=DeliveryOut, tags=["delivery service"], summary="Undo within 60 seconds",
             description="Compensating reversal of every entry. Refused (and recorded) after 60 s or once UPI is paid.")
async def undo_delivery(delivery_id: uuid.UUID, request: Request, session: Session, key: IdemKey) -> Any:
    _tag(request, session)
    return await idempotency.run_once(session, key=key, scope=f"undo:{delivery_id}", body={},
                                      work=lambda: deliveries.undo(session, delivery_id))


@router.get("/deliveries/{delivery_id}", response_model=DeliveryOut, tags=["delivery service"], summary="Get a delivery attempt")
async def get_delivery(delivery_id: uuid.UUID, session: Session) -> DeliveryOut:
    return await deliveries.get(session, delivery_id)


@router.get("/deliveries/{delivery_id}/undo-transactions", response_model=list[UndoTransactionOut], tags=["delivery service"],
            summary="Undo history of a delivery")
async def undo_transactions(delivery_id: uuid.UUID, session: Session) -> list[UndoTransactionOut]:
    rows = (await session.execute(select(UndoTransaction).where(UndoTransaction.delivery_id == delivery_id)
                                  .order_by(UndoTransaction.created_at))).scalars()
    return [UndoTransactionOut.model_validate(r) for r in rows]


@router.get("/deliveries", response_model=list[DeliveryOut], tags=["delivery service"], summary="Delivery history")
async def list_deliveries(session: Session, route_date: date | None = Query(None, alias="date"),
                          driver_id: uuid.UUID | None = None) -> list[DeliveryOut]:
    return await deliveries.history(session, route_date=route_date, driver_id=driver_id)


# ================================================================ UPI service
@router.get("/payments/{payment_id}", response_model=PaymentOut, tags=["upi service"], summary="Payment status")
async def get_payment(payment_id: uuid.UUID, session: Session) -> PaymentOut:
    return await payments.get_payment(session, payment_id)


@router.post("/payments/by-ref/{provider_ref}/mark-paid", response_model=PaymentOut, tags=["upi service"],
             summary="Dispatcher marks a UPI link as paid (checked in the bank / UPI app)",
             description="For when the customer paid but no gateway callback arrived. Records UPI received in the ledger, "
                         "settles the delivery and tells the driver's app. Safe to repeat.")
async def mark_upi_paid(provider_ref: str, request: Request, session: Session) -> PaymentOut:
    _tag(request, session)
    from app.data.models import Dispatcher as _Disp
    disp = (await session.execute(select(_Disp).limit(1))).scalar_one_or_none()
    record(session, actor=Actor.dispatcher(disp.id if disp else None), action="payment.marked_paid", entity=("payment", provider_ref),
           payload={"provider_ref": provider_ref, "by": disp.name if disp else "dispatcher"})
    return await payments.confirm_link_paid(session, provider_ref)


@router.get("/payments/by-reference/{provider_ref}", response_model=PaymentOut, tags=["upi service"], summary="UPI link status")
async def payment_by_ref(provider_ref: str, session: Session) -> PaymentOut:
    return await payments.by_reference(session, provider_ref)


# ================================================================ ledger service
@router.get("/ledger", response_model=list[LedgerEntryOut], tags=["ledger service"], summary="Cash book entries")
async def ledger_entries(session: Session, delivery_id: uuid.UUID | None = None, driver_id: uuid.UUID | None = None) -> list[LedgerEntryOut]:
    return await ledger.entries(session, delivery_id=delivery_id, driver_id=driver_id)


@router.get("/customers/{customer_id}/balance", response_model=CustomerBalanceOut, tags=["ledger service"], summary="Outstanding balance")
async def customer_balance(customer_id: uuid.UUID, session: Session) -> CustomerBalanceOut:
    return await ledger.customer_balance(session, customer_id)


@router.get("/reconciliation", response_model=list[ReconciliationRow], tags=["ledger service"], summary="Live reconciliation by driver")
async def reconciliation(session: Session, route_date: date | None = Query(None, alias="date")) -> list[ReconciliationRow]:
    return await routes.reconciliation(session, route_date or today_ist())


@router.post("/reconciliation/close-day", response_model=ReconciliationRecordOut, tags=["ledger service"],
             summary="Freeze a driver's day into a reconciliation record")
async def close_day(body: CloseDayIn, request: Request, session: Session, key: IdemKey) -> Any:
    _tag(request, session)
    return await idempotency.run_once(session, key=key, scope="close-day", body=body, work=lambda: ledger.close_day(session, body))


@router.get("/reconciliation/records", response_model=list[ReconciliationRecordOut], tags=["ledger service"], summary="Frozen records")
async def reconciliation_records(session: Session, route_date: date | None = Query(None, alias="date")) -> list[ReconciliationRecordOut]:
    return await ledger.records(session, route_date)


# ================================================================ claims service
@router.get("/claims", response_model=list[ClaimOut], tags=["claims service"], summary="Damage claims")
async def list_claims(session: Session, status: str | None = None) -> list[ClaimOut]:
    return await claims.list_claims(session, status)


@router.get("/claims/{claim_id}", response_model=claims.ClaimDetail, tags=["claims service"], summary="Claim with approval status")
async def get_claim(claim_id: uuid.UUID, session: Session) -> claims.ClaimDetail:
    return await claims.get(session, claim_id)


@router.post("/claims/{claim_id}/photo", response_model=ClaimOut, tags=["claims service"], summary="Upload the damage photo",
             description="JPEG, PNG or WebP up to 8 MB. Uploading the same photo again is a no-op.")
async def upload_claim_photo(claim_id: uuid.UUID, request: Request, session: Session,
                             photo: Annotated[UploadFile, File(description="The damage photo")],
                             driver_id: uuid.UUID | None = Query(None)) -> ClaimOut:
    _tag(request, session)
    data = await photo.read(get_settings().max_photo_bytes + 1)
    return await claims.upload_photo(session, claim_id, data=data, content_type=photo.content_type or "",
                                     actor=Actor.driver(driver_id) if driver_id else Actor.system())


@router.get("/claims/{claim_id}/photo", tags=["claims service"], summary="Download the damage photo", response_class=FileResponse)
async def get_claim_photo(claim_id: uuid.UUID, session: Session) -> FileResponse:
    path, content_type = await claims.photo_path(session, claim_id)
    return FileResponse(path, media_type=content_type, headers={"Cache-Control": "private, max-age=300"})


# ================================================================ approval service
@router.get("/approvals", response_model=list[ApprovalOut], tags=["approval service"], summary="Approval queue")
async def list_approvals(session: Session, status: str | None = "pending") -> list[ApprovalOut]:
    return await approvals.list_approvals(session, None if status == "all" else status)


@router.get("/approvals/{approval_id}", response_model=ApprovalOut, tags=["approval service"], summary="One approval with full context")
async def get_approval(approval_id: uuid.UUID, session: Session) -> ApprovalOut:
    return await approvals.get(session, approval_id)


@router.post("/approvals/{approval_id}/decision", response_model=ApprovalOut, tags=["approval service"], summary="Approve or reject",
             description="One click: the delivery details come from the database. Moves the delivery on and resumes the driver's "
                         "suspended agent session. Same decision again = no-op; a different decision after one was made, "
                         "or after the timeout = 409 (APPROVAL_ALREADY_DECIDED / APPROVAL_EXPIRED).")
async def decide(approval_id: uuid.UUID, body: DecisionIn, request: Request, session: Session, key: IdemKey) -> Any:
    _tag(request, session)
    return await idempotency.run_once(session, key=key, scope=f"decide:{approval_id}", body=body,
                                      work=lambda: approvals.decide(session, approval_id, body))


@router.post("/payments/by-ref/{provider_ref}/sync", response_model=PaymentOut, tags=["upi service"],
             summary="Ask the gateway (Razorpay test mode) whether the link was paid")
async def sync_payment(provider_ref: str, request: Request, session: Session, key: IdemKey) -> Any:
    _tag(request, session)
    return await payments.sync_from_provider(session, provider_ref)


@router.post("/webhooks/razorpay", tags=["upi service"], summary="Razorpay test-mode webhook (payment_link.paid)",
             description="Signature (X-Razorpay-Signature, HMAC-SHA256 of the raw body) is checked; unsigned or wrongly signed calls are refused.")
async def razorpay_webhook(request: Request, session: Session) -> dict[str, Any]:
    from app import providers

    up = providers.upi()
    raw = await request.body()
    if not hasattr(up, "verify_webhook") or not up.verify_webhook(raw, request.headers.get("X-Razorpay-Signature", "")):
        raise AppError("Webhook signature invalid", code="WEBHOOK_SIGNATURE_INVALID", status_code=401)
    import json as _json

    body = _json.loads(raw or b"{}")
    if body.get("event") != "payment_link.paid":
        return {"ok": True, "ignored": body.get("event")}
    ref = body.get("payload", {}).get("payment_link", {}).get("entity", {}).get("id")
    out = await payments.confirm_link_paid(session, ref)
    return {"ok": True, "payment": out.model_dump(mode="json")}


# ================================================================ policy service
@router.get("/policies", response_model=list[PolicyOut], tags=["policy service"], summary="Company rules")
async def list_policies(session: Session, category: str | None = None) -> list[PolicyOut]:
    return await policies.list_policies(session, category)


@router.get("/policies/{code}", response_model=PolicyOut, tags=["policy service"], summary="One rule with its source")
async def get_policy(code: str, session: Session) -> PolicyOut:
    return await policies.get_policy(session, code)


@router.post("/policies/ask", response_model=PolicyAskOut, tags=["policy service"], summary="Answer a question from company rules",
             description="Returns matching rules with a summary in the asked language and the document + section.")
async def ask_policy(body: PolicyAskIn, session: Session) -> PolicyAskOut:
    return await policies.ask(session, body)


@router.post("/policies/{code}/check", response_model=PolicyCheckOut, tags=["policy service"],
             summary="Check a rule's conditions for a concrete case")
async def check_policy(code: str, body: PolicyCheckIn, session: Session) -> PolicyCheckOut:
    return await policies.check(session, code, body)


# ================================================================ agent sessions
@router.post("/agent/sessions", response_model=SessionOut, tags=["agent"], summary="Start an agent session")
async def start_session(body: SessionIn, request: Request, session: Session, key: IdemKey) -> Any:
    _tag(request, session)
    return await idempotency.run_once(session, key=key, scope="session", body=body, work=lambda: agent_sessions.start(session, body))


@router.get("/agent/sessions/{session_id}", response_model=SessionOut, tags=["agent"], summary="Session status and actions")
async def get_session_status(session_id: uuid.UUID, session: Session) -> SessionOut:
    return await agent_sessions.get(session, session_id)


@router.post("/agent/sessions/{session_id}/end", response_model=SessionOut, tags=["agent"], summary="End a session")
async def end_session(session_id: uuid.UUID, request: Request, session: Session, key: IdemKey) -> Any:
    _tag(request, session)
    return await idempotency.run_once(session, key=key, scope=f"end:{session_id}", body={}, work=lambda: agent_sessions.end(session, session_id))


# ================================================================ ops
class AuditCheck(BaseModel):
    ok: bool
    first_broken_event_id: int | None
    events: int


@router.get("/timeline", tags=["ops"], summary="Audit log, newest first")
async def timeline(session: Session, after_id: int = 0, limit: int = Query(100, le=500)) -> list[dict[str, Any]]:
    rows = (await session.execute(select(AuditLog).where(AuditLog.id > after_id).order_by(AuditLog.id.desc()).limit(limit))).scalars()
    return [event_to_dict(e) for e in rows]


@router.get("/ops/events", tags=["ops"], summary="Operational event timeline (Phase 7)",
            description="Ordered by `seq`. Use `after_seq` to fetch what you missed after a reconnect. `newest_first=true` for the latest page.")
async def ops_events(session: Session, after_seq: int = 0, before_seq: int | None = None, limit: int = Query(200, ge=1, le=1000),
                     delivery_id: uuid.UUID | None = None, newest_first: bool = False) -> list[dict[str, Any]]:
    return await analytics.events(session, after_seq=after_seq, before_seq=before_seq, limit=limit, delivery_id=delivery_id,
                                  newest_first=newest_first)


@router.get("/ops/metrics", response_model=analytics.OpsMetricsOut, tags=["ops"], summary="Dashboard numbers (Phase 7)",
            description="Computed on the server from the database. Latency counts real Gemini replies only.")
async def ops_metrics(session: Session, day: date | None = None) -> analytics.OpsMetricsOut:
    return await analytics.metrics(session, day)


@router.get("/audit/verify", response_model=AuditCheck, tags=["ops"], summary="Recompute the audit hash chain")
async def audit_verify(session: Session) -> AuditCheck:
    ok, broken = await verify_chain(session)
    count = (await session.execute(select(func.count()).select_from(AuditLog))).scalar_one()
    return AuditCheck(ok=ok, first_broken_event_id=broken, events=count)


# ================================================================ demo mode
class ResetOut(BaseModel):
    ok: bool
    message: str


@router.post("/demo/reset", response_model=ResetOut, tags=["demo"], summary="Reset the Sharma Traders demo data")
async def demo_reset(session: Session, scenario: Literal["start", "final_demo"] = "start") -> ResetOut:
    """`final_demo`: stop 1 (Gupta Stores) is closed for real through the normal propose → confirm path, so the
    driver app opens with Sharma Traders as the active order – the judges' sequence starts there."""
    if get_settings().env == "cloud" and os.environ.get("PAHUNCH_ALLOW_RESET") != "1":
        raise AppError("Demo reset is disabled in this environment", code="DEMO_RESET_DISABLED", status_code=403)
    await reset_demo_data(session)
    if scenario == "final_demo":
        order = (await session.execute(select(Order).where(Order.code == "ORD-1041"))).scalar_one()
        d = await deliveries.propose(session, ProposeDeliveryIn(driver_id=order.driver_id, order_id=order.id, delivered_qty=20,
                                                                damaged_qty=0, cash_paise=10_000_00),
                                     idempotency_key=f"final-demo-{uuid.uuid4()}", actor=Actor.driver(order.driver_id))
        await deliveries.confirm(session, d.id, actor=Actor.driver(order.driver_id))
        return ResetOut(ok=True, message="Demo reset: Gupta Stores closed (₹10,000 cash); Sharma Traders is the active order")
    return ResetOut(ok=True, message="Demo data reset to the start of the day")


@router.post("/payments/{payment_id}/verify", response_model=PaymentOut, tags=["upi service"],
             summary="Verify a UPI payment the driver reported as paid at the shop",
             description="received → counted as received and settled; not_received → the amount is owed by the shop. "
                         "Until verified, a reported payment is never counted as received.")
async def verify_reported_upi(payment_id: uuid.UUID, data: VerifyUpiIn, request: Request, session: Session, key: IdemKey) -> Any:
    _tag(request, session)
    return await idempotency.run_once(session, key=key, scope=f"verify-upi:{payment_id}", body=data.model_dump(mode="json"),
                                      work=lambda: payments.verify_reported_upi(session, payment_id, data))


# ================================================================ sandbox controls
@sandbox_router.post("/upi/payment-links/{ref}/simulate-payment", response_model=PaymentOut,
                     summary="Simulate the customer paying a UPI link (stands in for the gateway webhook)")
async def simulate_payment(ref: str, request: Request, session: Session) -> PaymentOut:
    _tag(request, session)
    return await payments.simulate_upi_payment(session, ref)


# ================================================================ live timeline (R16)
@ws_router.websocket("/ws/dispatcher")
async def dispatcher_ws(ws: WebSocket) -> None:
    await ws.accept()
    async with get_sessionmaker()() as session:  # recent history first so the screen isn't empty
        recent = (await session.execute(select(AuditLog).order_by(AuditLog.id.desc()).limit(50))).scalars().all()
    await ws.send_json({"type": "history", "events": [event_to_dict(e) for e in reversed(recent)]})
    try:
        async for event in bus.subscribe():
            await ws.send_json({"type": "event", "event": event})
    except WebSocketDisconnect:
        pass


OPS_CATCHUP_SECONDS = 2.0


@ws_router.websocket("/ws/ops")
async def ops_ws(ws: WebSocket, after_seq: int | None = None) -> None:
    """Live ops timeline without gaps (Phase 7).

    1. Subscribe first, then send everything after `after_seq` from the database (reconnect = pass the last seq you saw;
       no `after_seq` = the latest 50). 2. Live events follow; duplicates (seq ≤ last sent) are skipped. 3. If a live
       event arrives with a jump in seq (e.g. this subscriber's queue overflowed and dropped some), the missing ones are
       read from the database and sent first. Messages: {"type":"hello","last_seq":n}, {"type":"event","event":{…}}.
    """
    await ws.accept()
    from app.events import ops

    q = ops.local.bus.open()
    sm = get_sessionmaker()
    try:
        async with sm() as session:
            if after_seq is None:
                backlog = list(reversed(await analytics.events(session, limit=50, newest_first=True)))
            else:
                backlog = await analytics.events(session, after_seq=after_seq, limit=1000)
            head = (await session.execute(select(func.coalesce(func.max(OpsEventRow.seq), 0)))).scalar_one()
        await ws.send_json({"type": "hello", "last_seq": head, "replayed": len(backlog)})
        last = after_seq if after_seq is not None else (backlog[0]["seq"] - 1 if backlog else head)
        for e in backlog:
            await ws.send_json({"type": "event", "event": e})
            last = e["seq"]
        while True:
            try:
                ev = await asyncio.wait_for(q.get(), timeout=OPS_CATCHUP_SECONDS)
            except TimeoutError:
                # Quiet for a moment: catch up from the database in case the newest events never reached this
                # subscriber (a lost tail can't be noticed from a jump in seq, because nothing comes after it).
                async with sm() as session:
                    tail = await analytics.events(session, after_seq=last, limit=1000)
                for e in tail:
                    await ws.send_json({"type": "event", "event": e, "filled": True})
                    last = e["seq"]
                continue
            if ev["seq"] <= last:
                continue
            if ev["seq"] > last + 1:
                async with sm() as session:
                    missing = await analytics.events(session, after_seq=last, before_seq=ev["seq"], limit=1000)
                for e in missing:
                    await ws.send_json({"type": "event", "event": e, "filled": True})
                    last = e["seq"]
            await ws.send_json({"type": "event", "event": ev})
            last = ev["seq"]
    except WebSocketDisconnect:
        pass
    finally:
        ops.local.bus.close(q)


DRIVER_EVENTS = ("approval.requested", "approval.decided", "approval.expired", "delivery.committed", "delivery.undone",
                 "delivery.cancelled", "agent.paused", "agent.resumed")


@ws_router.websocket("/ws/driver/events")
async def driver_events_ws(ws: WebSocket, driver_id: uuid.UUID) -> None:
    """Real-time updates for one driver's app (Phase 5): approval requested / decided / expired and the
    resulting delivery status. Sends {"type":"delivery","delivery":{...}} after every change to one of the
    driver's deliveries, so the app never has to poll."""
    await ws.accept()
    sm = get_sessionmaker()
    await ws.send_json({"type": "hello", "driver_id": str(driver_id)})
    try:
        async for event in bus.subscribe():
            if event.get("action") not in DRIVER_EVENTS:
                continue
            payload = event.get("payload") or {}
            did = event.get("entity_id") if event.get("entity_type") == "delivery" else payload.get("delivery_id")
            if not did:
                continue
            async with sm() as session:
                try:
                    d = await deliveries.get(session, uuid.UUID(did))
                except Exception:  # noqa: BLE001 – unknown or unrelated entity
                    continue
            if d.driver_id != driver_id:
                continue
            await ws.send_json({"type": "event", "action": event.get("action"), "payload": payload,
                                "delivery": d.model_dump(mode="json")})
    except WebSocketDisconnect:
        pass


# ================================================================ realtime voice (Phase 3)
@ws_router.websocket("/ws/driver")
async def driver_voice_ws(ws: WebSocket) -> None:
    """Driver app mic <-> Gemini Live. Protocol: see app/agent/gateway.py."""
    from app.agent.gateway import driver_voice
    from app.agent.live import build_connector

    app = ws.app
    connector = getattr(app.state, "live_connector", None)
    if connector is None:
        connector = app.state.live_connector = build_connector(get_settings())
    await driver_voice(ws, connector, get_settings())
