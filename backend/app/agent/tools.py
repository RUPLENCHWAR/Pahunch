"""The 11 agent tools – typed function declarations for Gemini plus their server-side execution.

Design rules (from the brief and the safety requirements):
* Tools only call services; services enforce every business rule, state transition and audit entry.
* Nothing is invented: quantities, rupee amounts and order identifiers are REQUIRED parameters with no
  defaults. If the driver hasn't said them, the model has to ask.
* Consequential tools (they move money, create claims, ask a human, or undo) carry a `confidence`
  parameter. Below 0.7 they refuse and tell the model to ask a clarifying question – nothing executes.
* Consequential tools are declared BLOCKING so the model waits for the result before speaking
  (supported on gemini-4-live in the default/MINIMAL thinking mode – official tool-use docs).
* Corrections: the model passes the FINAL value ("40… nahi nahi, 38" → 38). Closing twice with different
  numbers re-runs every rule on the draft; confirming requires the exact numbers that were read back.
* Every call is logged as an agent action with its input, output and duration.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from google.genai import types
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select

from app.core.errors import AppError
from app.data.db import get_sessionmaker
from app.data.models import IN_PROGRESS_STATUSES, Approval, Delivery, Order
from app.data.seed import today_ist
from app.domain.money import format_inr
from app.events import ops
from app.events.audit import Actor, commit
from app.services import deliveries, policies, routes
from app.services.agent_sessions import Stopwatch, log_action
from app.services.schemas import DeliveryOut, PolicyAskIn, ProposeDeliveryIn, ReviseDeliveryIn

MIN_CONFIDENCE = 0.7


# ================================================================ session state shared by tools
@dataclass
class ToolContext:
    """What the tools know about the conversation. Lives as long as the voice session."""

    driver_id: uuid.UUID
    session_id: uuid.UUID | None
    language: str
    current_order_code: str | None = None
    current_order_id: uuid.UUID | None = None
    current_delivery_id: uuid.UUID | None = None
    last_delivery: DeliveryOut | None = None
    calls: list[dict[str, Any]] = field(default_factory=list)


# ================================================================ argument models (validated server-side)
class OrderRef(BaseModel):
    order: str = Field(min_length=1, max_length=80,
                       description="Order number (e.g. ORD-1042) or the shop name exactly as the driver said it (e.g. 'Sharma ji')")


class Quantities(OrderRef):
    delivered_qty: int = Field(ge=0, le=10_000, description="Units the shop ACCEPTED in good condition – the FINAL number after any correction")
    damaged_qty: int = Field(ge=0, le=10_000, description="Damaged units the driver mentioned; 0 only if the driver said none or did not mention damage")
    returned_qty: int = Field(default=0, ge=0, le=10_000, description="Units refused/returned, only if the driver said so")
    cash_rupees: int = Field(ge=0, le=10_000_000, description="Cash collected in rupees, exactly as spoken. Ask if not said.")
    upi_rupees: int | None = Field(default=None, ge=0, le=10_000_000, description="Explicit UPI amount in rupees, if the driver said one")
    upi_for_balance: bool = Field(default=False, description=(
        "True when the REST of the bill is paid by UPI – either a link to send or already paid at the shop (then also set "
        "upi_paid_at_shop=true). 'baad mein denge', 'kal denge', 'udhaar', 'baaki rakh lo' mean NOT paid now – keep this "
        "false (short payment → the dispatcher decides). Never assume UPI."))
    upi_paid_at_shop: bool = Field(default=False, description=(
        "True when the customer ALREADY PAID the UPI part at the shop – past tense or 'collected': 'UPI se mil gaya', "
        "'UPI se le liya', 'UPI kar diya', 'PhonePe/GPay pe diya', 'online de diya', 'QR scan karke diya', 'payment aa gaya', "
        "'collected on UPI', 'received through UPI'. Recorded as collected (reported by the driver, matched later). "
        "False ONLY when the driver asks for a link/request to be SENT ('UPI pe bhejo', 'link bhejo', 'request bhejo'). "
        "If the driver just says 'baaki UPI' without saying sent or collected, ASK: 'UPI mil gaya ya link bhejna hai?'"))
    upi_reference: str | None = Field(default=None, max_length=40, description="UTR / transaction reference if the driver read one out")
    confidence: float = Field(ge=0, le=1, description="Your confidence (0–1) that you heard every number correctly")


class CloseArgs(Quantities):
    driver_confirmed: bool = Field(description="True ONLY after you read the summary back and the driver clearly said yes ('haan', 'theek hai', 'yes')")


class CashArgs(OrderRef):
    cash_rupees: int = Field(ge=0, le=10_000_000)
    confidence: float = Field(ge=0, le=1)


class UpiArgs(OrderRef):
    amount_rupees: int | None = Field(default=None, ge=1, le=10_000_000, description="Explicit amount, if the driver said one")
    for_balance: bool = Field(default=False, description="True when the driver asked for the remaining balance by UPI")
    confidence: float = Field(ge=0, le=1)


class DamageArgs(OrderRef):
    damaged_qty: int = Field(ge=1, le=10_000)
    description: str | None = Field(default=None, max_length=200)
    confidence: float = Field(ge=0, le=1)


class ApprovalArgs(OrderRef):
    reason: str = Field(min_length=5, max_length=300, description="Why a dispatcher must decide, in plain words")
    kind: str = Field(default="low_confidence", pattern="^(low_confidence|policy_exception)$")
    confidence: float = Field(ge=0, le=1)


class PolicyArgs(BaseModel):
    question: str = Field(min_length=2, max_length=300)


class UndoArgs(OrderRef):
    confidence: float = Field(ge=0, le=1)


# ================================================================ declarations sent to Gemini
def _schema(model: type[BaseModel]) -> dict[str, Any]:
    s = model.model_json_schema()
    s.pop("title", None)
    for p in s.get("properties", {}).values():
        p.pop("title", None)
    return s


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args: type[BaseModel]
    consequential: bool

    def declaration(self) -> types.FunctionDeclaration:
        return types.FunctionDeclaration(
            name=self.name, description=self.description, parameters_json_schema=_schema(self.args),
            behavior=types.Behavior.BLOCKING if self.consequential else types.Behavior.NON_BLOCKING,
        )


TOOLS: list[ToolSpec] = [
    ToolSpec("get_order_details", "Look up one of today's orders on THIS driver's route by order number or spoken shop name. "
             "Returns customer, quantity ordered, products, invoice amount and any closure already in progress. Call this first.",
             OrderRef, False),
    ToolSpec("get_invoice_details", "Get the invoice (number, amount, status) for an order.", OrderRef, False),
    ToolSpec("validate_delivery", "Dry run: check quantities and payment against the order and company rules WITHOUT saving. "
             "Use it to see whether anything needs clarification or dispatcher approval.", Quantities, False),
    ToolSpec("close_delivery", "Record the delivery. Call with driver_confirmed=false to create or update the draft and get the "
             "read-back summary; read it to the driver; call again with driver_confirmed=true and the SAME numbers only after "
             "the driver clearly says yes. Saving records proof of delivery, cash, the UPI link and any damage claim.",
             CloseArgs, True),
    ToolSpec("log_cash_collection", "Change the cash amount on the delivery being closed (before it is saved).", CashArgs, True),
    ToolSpec("generate_upi_link", "Set the UPI amount (explicit, or the remaining balance) on the delivery being closed. The "
             "sandbox payment link is created when the delivery is saved.", UpiArgs, True),
    ToolSpec("create_damage_claim", "Set the number of damaged units on the delivery being closed. The claim is created when the "
             "delivery is saved; damage above ₹5,000 needs dispatcher approval.", DamageArgs, True),
    ToolSpec("request_dispatcher_approval", "Ask a dispatcher to decide when the rules can't settle it (e.g. the audio stays unclear "
             "after asking twice, or a policy exception). Short payments, big damage and duplicates are sent automatically.",
             ApprovalArgs, True),
    ToolSpec("get_approval_status", "Check whether the dispatcher has decided on the delivery in progress.", OrderRef, False),
    ToolSpec("get_company_policy", "Answer a question from company rules (cheques, short payment, cash limit, damage, returns, "
             "undo). Always tell the driver the source document and section.", PolicyArgs, False),
    ToolSpec("undo_delivery_transaction", "Undo a delivery saved less than 60 seconds ago (reverses cash, cancels the UPI link, "
             "withdraws the claim). Only when the driver asks to undo.", UndoArgs, True),
]
TOOL_BY_NAME = {t.name: t for t in TOOLS}


def gemini_tools() -> list[types.Tool]:
    return [types.Tool(function_declarations=[t.declaration() for t in TOOLS])]


# ================================================================ execution
class ToolRefusal(Exception):
    """A tool declined to act; the message tells the model what to do instead."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _paise(rupees: int | None) -> int | None:
    return None if rupees is None else rupees * 100


def _delivery_summary(d: DeliveryOut) -> dict[str, Any]:
    return {
        "delivery_id": str(d.id), "order": d.order_code, "customer": d.customer_name, "status": d.status,
        "ordered": d.ordered_qty, "delivered": d.delivered_qty, "damaged": d.damaged_qty, "returned": d.returned_qty,
        "amount_due": format_inr(d.due_paise), "cash": format_inr(d.cash_paise), "upi": format_inr(d.upi_paise),
        "short": format_inr(d.short_paise), "read_back": d.read_back,
        "needs": [{"kind": i.kind, "severity": i.severity, "message": i.message} for i in d.issues],
        "approvals": [{"kind": a.kind, "status": a.status, "reason": a.reason} for a in d.approvals],
        "undo_until": d.undo_until.isoformat() if d.undo_until else None,
        "undo_seconds_left": d.undo_seconds_left,
        "confirm_summary": d.confirmation.spoken if d.confirmation else None,
        "upi_link": d.upi_link.short_url if d.upi_link else None,
        "driver_confirmed": d.driver_confirmed_at is not None,
        # Phase 4: delivery completion, claim and payment are separate facts – never merge them when speaking.
        "settlement": _settlement_summary(d),
        "workflow_done": [w.step for w in d.workflow if w.status == "done"],
        "workflow_left": [w.step for w in d.workflow if w.status in ("pending", "waiting", "blocked")],
        "final_summary": d.final_summary,
    }


def _settlement_summary(d: DeliveryOut) -> dict[str, Any] | None:
    st = d.settlement
    if st is None:
        return None
    p = st.payment
    return {"delivery": st.delivery, "accepted": st.accepted_qty, "damaged_not_billed": st.damaged_qty, "claim": st.claim,
            "payment": p.status, "due": format_inr(p.due_paise), "cash_received": format_inr(p.cash_received_paise),
            "upi_link_sent": format_inr(p.upi_requested_paise), "upi_reported_unverified": format_inr(p.upi_reported_paise),
            "upi_received": format_inr(p.upi_received_paise),
            "upi_pending": format_inr(p.upi_pending_paise), "short": format_inr(p.short_paise),
            "reconciled": st.reconciled, "basis": st.basis}


def _guard_confidence(confidence: float) -> None:
    if confidence < MIN_CONFIDENCE:
        raise ToolRefusal("LOW_CONFIDENCE", f"Confidence {confidence:.2f} is below {MIN_CONFIDENCE}. Nothing was done. "
                                            "Ask the driver one short clarifying question and repeat the numbers back.")


async def _resolve_order(ctx: ToolContext, hint: str) -> Order:
    async with get_sessionmaker()() as s:
        matches = await routes.find_orders(s, ctx.driver_id, today_ist(), hint)
        if not matches:
            raise ToolRefusal("ORDER_NOT_FOUND", f"No order on today's route matches '{hint}'. Ask the driver which shop or order number.")
        if len(matches) > 1 and matches[0].score - matches[1].score < 0.15 and matches[0].score < 1.0:
            names = ", ".join(f"{m.customer_name} ({m.order_code})" for m in matches[:3])
            raise ToolRefusal("ORDER_AMBIGUOUS", f"'{hint}' could be: {names}. Ask the driver which one.")
        # The same shop can have more than one order today (e.g. one added from the dashboard). Prefer the open one;
        # if several are open, ask the driver which – by quantity and amount, never guess.
        if hint.strip().upper() != matches[0].order_code:
            top = [m for m in matches if m.score >= matches[0].score - 1e-9]
            if len(top) > 1:
                loaded = [await deliveries.load_order(s, m.order_id) for m in top]
                open_ = [o for o in loaded if o.status == "assigned"] or loaded
                if len(open_) > 1:
                    opts = ", ".join(f"{o.code}: {sum(l.qty for l in o.lines)} {o.lines[0].product.unit}s, "
                                     f"₹{o.invoice.amount_paise // 100:,}" for o in open_[:3])
                    raise ToolRefusal("ORDER_AMBIGUOUS", f"{open_[0].customer.name} has {len(open_)} open orders today – {opts}. "
                                      "Ask the driver which one (say the quantity), then call again with the order number.")
                order = open_[0]
                ctx.current_order_code, ctx.current_order_id = order.code, order.id
                return order
        order = await deliveries.load_order(s, matches[0].order_id)
        ctx.current_order_code, ctx.current_order_id = order.code, order.id
        return order


async def _latest(order_id: uuid.UUID, *, statuses: tuple[str, ...]) -> Delivery | None:
    async with get_sessionmaker()() as s:
        return (await s.execute(select(Delivery).where(Delivery.order_id == order_id, Delivery.status.in_(statuses))
                                .order_by(Delivery.created_at.desc()).limit(1))).unique().scalar_one_or_none()


async def _in_progress(order_id: uuid.UUID) -> Delivery | None:
    async with get_sessionmaker()() as s:
        return (await s.execute(select(Delivery).where(Delivery.order_id == order_id,
                                                       Delivery.status.in_(IN_PROGRESS_STATUSES)))).unique().scalar_one_or_none()


async def _dispatcher_cleared_audio(order_id: uuid.UUID) -> bool:
    """A dispatcher approved the agent's understanding of unclear audio for the closure in progress."""
    d = await _in_progress(order_id)
    if d is None:
        return False
    async with get_sessionmaker()() as s:
        n = (await s.execute(select(func.count()).select_from(Approval).where(
            Approval.delivery_id == d.id, Approval.kind == "low_confidence", Approval.status == "approved"))).scalar_one()
    return n > 0


def _key(ctx: ToolContext, *parts: object) -> str:
    return "agent:" + ":".join(str(p) for p in (ctx.session_id or ctx.driver_id, *parts))[:110]


async def _upsert_draft(ctx: ToolContext, order: Order, a: Quantities) -> DeliveryOut:
    """Create the draft, or apply the new numbers to the existing one (a correction)."""
    actor = Actor.agent(ctx.session_id)
    existing = await _in_progress(order.id)
    async with get_sessionmaker()() as s:
        if existing is None:
            d = await deliveries.propose(s, ProposeDeliveryIn(
                driver_id=ctx.driver_id, order_id=order.id, session_id=ctx.session_id, delivered_qty=a.delivered_qty,
                damaged_qty=a.damaged_qty, returned_qty=a.returned_qty, cash_paise=a.cash_rupees * 100,
                upi_paise=_paise(a.upi_rupees), upi_for_balance=a.upi_for_balance, confidence=a.confidence,
                upi_paid_at_shop=a.upi_paid_at_shop, upi_reference=a.upi_reference,
            ), idempotency_key=_key(ctx, "propose", order.code, uuid.uuid4().hex[:8]), actor=actor)
        else:
            d = await deliveries.revise(s, existing.id, ReviseDeliveryIn(
                delivered_qty=a.delivered_qty, damaged_qty=a.damaged_qty, returned_qty=a.returned_qty,
                cash_paise=a.cash_rupees * 100, upi_paise=_paise(a.upi_rupees) if not a.upi_for_balance else None,
                upi_for_balance=a.upi_for_balance or None, confidence=a.confidence,
                upi_paid_at_shop=a.upi_paid_at_shop, upi_reference=a.upi_reference,
            ), actor=actor)
    ctx.current_delivery_id, ctx.last_delivery = d.id, d
    return d


async def _current_draft(ctx: ToolContext, order: Order) -> Delivery:
    d = await _in_progress(order.id)
    if d is None:
        raise ToolRefusal("NO_DRAFT", "There is no delivery in progress for this order. Call close_delivery with the "
                                      "quantities and payment first (driver_confirmed=false).")
    return d


async def execute(ctx: ToolContext, name: str, raw_args: dict[str, Any] | None) -> dict[str, Any]:
    """Run one tool call. Always returns a JSON-able dict; never raises to the caller."""
    watch = Stopwatch()
    spec = TOOL_BY_NAME.get(name)
    result: dict[str, Any]
    status = "ok"
    try:
        if spec is None:
            raise ToolRefusal("UNKNOWN_TOOL", f"There is no tool called {name}.")
        args = spec.args.model_validate(raw_args or {})
        result = await _run(ctx, name, args)
    except ValidationError as e:
        status, result = "error", {"ok": False, "code": "INVALID_ARGUMENTS",
                                   "message": "Some values are missing or invalid – ask the driver for them instead of guessing.",
                                   "errors": [{"field": ".".join(str(x) for x in err["loc"]), "problem": err["msg"]} for err in e.errors()]}
    except ToolRefusal as e:
        status, result = "error", {"ok": False, "code": e.code, "message": e.message}
    except AppError as e:
        status, result = "error", {"ok": False, "code": e.code, "message": e.message}
        if e.code == "ORDER_ALREADY_CLOSED":
            result["next"] = ("This order is already closed. Do NOT try again. Tell the driver it was saved earlier; "
                              "if something is wrong they can ask the dispatcher.")
    entry = {"tool": name, "args": raw_args or {}, "result": result, "duration_ms": watch.ms}
    ctx.calls.append(entry)
    async with get_sessionmaker()() as s:
        log_action(s, session_id=ctx.session_id, action=f"tool:{name}", delivery_id=ctx.current_delivery_id,
                   input=raw_args or {}, output=result, status=status, duration_ms=watch.ms)
        ids = dict(session_id=ctx.session_id, driver_id=ctx.driver_id, order_id=ctx.current_order_id,
                   delivery_id=ctx.current_delivery_id)
        # Phase 7: the model's understood intent (which tool, with what outcome) and order lookups are timeline events.
        ops.emit(s, "intent_understood", **ids, duration_ms=watch.ms, status=status, source="live",
                 metadata={"tool": name, "code": result.get("code")})
        if name == "get_order_details":
            ops.emit(s, "order_retrieved", **ids, duration_ms=watch.ms, status=status, source="live",
                     metadata={"order_code": result.get("order"), "code": result.get("code")})
        await commit(s)
    return result


async def _run(ctx: ToolContext, name: str, args: BaseModel) -> dict[str, Any]:  # noqa: C901 – one branch per tool
    if name == "get_company_policy":
        assert isinstance(args, PolicyArgs)
        async with get_sessionmaker()() as s:
            lang = ctx.language if ctx.language in ("hinglish", "hi-IN", "en-IN", "mr-IN", "gu-IN") else "en-IN"
            out = await policies.ask(s, PolicyAskIn(question=args.question, language=lang))  # type: ignore[arg-type]
        if not out.matches:
            return {"ok": True, "found": False, "message": "No company rule covers this. Say you don't know and suggest asking the dispatcher."}
        return {"ok": True, "found": True, "answers": [{"rule": m.title, "answer": m.answer, "source": m.citation} for m in out.matches]}

    assert isinstance(args, OrderRef)
    order = await _resolve_order(ctx, args.order)

    if name == "get_order_details":
        draft = await _in_progress(order.id)
        return {"ok": True, "order": order.code, "customer": order.customer.name, "status": order.status,
                "products": [{"sku": line.sku, "name": line.product.name, "unit": line.product.unit, "qty": line.qty,
                              "unit_price": format_inr(line.unit_price_paise)} for line in order.lines],
                "ordered_qty": sum(line.qty for line in order.lines), "invoice_amount": format_inr(order.invoice.amount_paise),
                "draft_in_progress": str(draft.id) if draft else None}

    if name == "get_invoice_details":
        inv = order.invoice
        return {"ok": True, "invoice": inv.number, "amount": format_inr(inv.amount_paise), "status": inv.status, "order": order.code}

    if name == "validate_delivery":
        assert isinstance(args, Quantities)
        async with get_sessionmaker()() as s:
            a = await deliveries.validate(s, ProposeDeliveryIn(
                driver_id=ctx.driver_id, order_id=order.id, delivered_qty=args.delivered_qty, damaged_qty=args.damaged_qty,
                returned_qty=args.returned_qty, cash_paise=args.cash_rupees * 100, upi_paise=_paise(args.upi_rupees),
                upi_for_balance=args.upi_for_balance, confidence=args.confidence))
        return {"ok": True, "outcome": a.outcome, "amount_due": format_inr(a.due_paise), "upi": format_inr(a.upi_paise),
                "short": format_inr(a.short_paise), "issues": [i.model_dump() for i in a.issues]}

    if name == "close_delivery":
        assert isinstance(args, CloseArgs)
        if not args.driver_confirmed:
            d = await _upsert_draft(ctx, order, args)   # drafts are safe; rules flag low confidence themselves
            return {"ok": True, "saved": False, **_delivery_summary(d),
                    "next": _next_step(d)}
        if not await _dispatcher_cleared_audio(order.id):
            _guard_confidence(args.confidence)   # skipped only when a dispatcher approved this unclear-audio closure
        saved = await _latest(order.id, statuses=("committed",))
        if saved is not None and await _in_progress(order.id) is None:
            async with get_sessionmaker()() as s:
                d = await deliveries.get(s, saved.id)
            ctx.current_delivery_id, ctx.last_delivery = d.id, d
            return {"ok": True, "saved": True, "already_saved": True, **_delivery_summary(d),
                    "next": "It is already saved – do not save again. Read the final_summary."}
        draft = await _current_draft(ctx, order)
        upi_expected = draft.upi_paise
        same = (draft.delivered_qty, draft.damaged_qty, draft.returned_qty, draft.cash_paise) == (
            args.delivered_qty, args.damaged_qty, args.returned_qty, args.cash_rupees * 100) and (
            args.upi_for_balance or args.upi_rupees is None or args.upi_rupees * 100 == upi_expected) and (
            ("at_shop" if args.upi_paid_at_shop else "link") == draft.upi_mode or not draft.upi_paise)
        if not same:
            raise ToolRefusal("NUMBERS_CHANGED", "These numbers differ from the summary you read back. Call close_delivery with "
                                                 "driver_confirmed=false to update the draft, read it back again, then confirm.")
        if draft.status not in ("pending_confirmation", "pending_approval"):
            raise ToolRefusal("NOT_READY", f"The delivery is '{draft.status}', so it can't be saved yet: {_next_step_status(draft.status)}")
        async with get_sessionmaker()() as s:
            d = await deliveries.driver_confirm(s, draft.id, actor=Actor.agent(ctx.session_id))
        ctx.current_delivery_id, ctx.last_delivery = d.id, d
        if d.status == "pending_approval":
            return {"ok": True, "saved": False, "waiting_for_dispatcher": True, **_delivery_summary(d),
                    "next": "Tell the driver: confirmed, waiting for the dispatcher; it will be saved automatically once approved. "
                            "Nothing else to do now – do not call close_delivery again."}
        return {"ok": True, "saved": True, **_delivery_summary(d),
                "next": "Tell the driver it is saved: read the final_summary (keep delivery, claim and payment separate; a UPI link "
                        "is NOT a payment). They can say undo within 60 seconds."}

    if name in ("log_cash_collection", "generate_upi_link", "create_damage_claim"):
        assert isinstance(args, (CashArgs, UpiArgs, DamageArgs))
        _guard_confidence(args.confidence)
        draft = await _current_draft(ctx, order)
        changes = ReviseDeliveryIn(confidence=args.confidence)
        if isinstance(args, CashArgs):
            changes.cash_paise = args.cash_rupees * 100
        elif isinstance(args, UpiArgs):
            if args.amount_rupees is None and not args.for_balance:
                raise ToolRefusal("UPI_AMOUNT_MISSING", "Ask the driver how much to request by UPI, or whether it's the remaining balance.")
            changes.upi_for_balance = args.for_balance or None
            changes.upi_paise = None if args.for_balance else _paise(args.amount_rupees)
        else:
            # Only the damaged count changes – never adjust other quantities on the driver's behalf.
            # If the totals no longer add up, the rules flag it and the agent asks the driver.
            changes.damaged_qty = args.damaged_qty
            changes.notes = args.description
        async with get_sessionmaker()() as s:
            d = await deliveries.revise(s, draft.id, changes, actor=Actor.agent(ctx.session_id))
        ctx.current_delivery_id, ctx.last_delivery = d.id, d
        return {"ok": True, "saved": False, **_delivery_summary(d), "next": _next_step(d)}

    if name == "request_dispatcher_approval":
        assert isinstance(args, ApprovalArgs)
        draft = await _current_draft(ctx, order)
        async with get_sessionmaker()() as s:
            d = await deliveries.request_approval(s, draft.id, kind=args.kind, reason=args.reason, actor=Actor.agent(ctx.session_id))
        ctx.last_delivery = d
        return {"ok": True, **_delivery_summary(d), "next": "Tell the driver you've asked the dispatcher and are waiting."}

    if name == "get_approval_status":
        draft = await _in_progress(order.id) or await _latest(order.id, statuses=("committed", "rejected", "undone"))
        if draft is None:
            return {"ok": True, "in_progress": False, "message": "No closure exists for this order yet."}
        async with get_sessionmaker()() as s:
            d = await deliveries.get(s, draft.id)
        return {"ok": True, **_delivery_summary(d), "next": _next_step(d)}

    if name == "undo_delivery_transaction":
        assert isinstance(args, UndoArgs)
        _guard_confidence(args.confidence)
        async with get_sessionmaker()() as s:
            last = (await s.execute(select(Delivery).where(Delivery.order_id == order.id, Delivery.status == "committed")
                                    .order_by(Delivery.committed_at.desc()).limit(1))).unique().scalar_one_or_none()
            if last is None:
                raise ToolRefusal("NOTHING_TO_UNDO", "No saved delivery for this order can be undone.")
            d = await deliveries.undo(s, last.id, actor=Actor.agent(ctx.session_id))
        ctx.last_delivery = d
        return {"ok": True, **_delivery_summary(d), "undo_summary": d.undo_summary,
                "next": "Read undo_summary to the driver in their language (short). The original records are kept; nothing was deleted."}

    raise ToolRefusal("UNKNOWN_TOOL", f"There is no tool called {name}.")


def _next_step_status(status: str) -> str:
    return {
        "needs_clarification": "ask the driver about the issues listed, then update the draft",
        "pending_approval": "it is waiting for the dispatcher; tell the driver and wait",
        "rejected": "the dispatcher rejected it; tell the driver to speak to the dispatcher",
    }.get(status, "check the status")


def _next_step(d: DeliveryOut) -> str:
    if d.status == "pending_confirmation":
        six = d.confirmation.spoken if d.confirmation else d.read_back
        return ("Say ALL six facts in the driver's language – do not drop approval or claim, even when 'none': "
                f"{six} Then ask for a clear yes before saving.")
    if d.status == "needs_clarification":
        return "Ask ONE short question to fix: " + "; ".join(i.message for i in d.issues if i.severity == "clarify")
    if d.status == "pending_approval":
        reasons = "; ".join(a.reason for a in d.approvals if a.status == "pending")
        if d.driver_confirmed_at is None:
            return (f"This needs dispatcher approval ({reasons}). Read the summary back and ask for a clear yes now; "
                    "after the yes call close_delivery with driver_confirmed=true – it will then save automatically on approval.")
        return f"Confirmed by the driver; waiting for the dispatcher ({reasons}). It saves automatically when approved."
    if d.status == "committed":
        return "Saved. Read the final_summary."
    return _next_step_status(d.status)
