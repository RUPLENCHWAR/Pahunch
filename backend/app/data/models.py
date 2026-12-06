"""ORM models – the Pahunch schema. See docs/DATABASE_SCHEMA.md.

Requested entities: distributors, drivers, customers, orders, invoices, delivery_attempts, delivery_items,
payments, damage_claims, approvals, agent_sessions, agent_actions, audit_logs, undo_transactions,
company_policies. Supporting tables: dispatchers, products, order_lines, ledger_entries,
reconciliation_records, idempotency_keys and the three sandbox_* tables (mock external systems).

Conventions: money is BIGINT paise · times are TIMESTAMPTZ (UTC) · ids are UUIDs ·
every table that changes has created_at and updated_at.
"""

import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import (
    ARRAY,
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.data.db import Base

LANGUAGE_CODES = ("hinglish", "hi-IN", "en-IN", "mr-IN", "gu-IN")
_LANG_CHECK = "('" + "','".join(LANGUAGE_CODES) + "')"


def _uuid() -> Mapped[uuid.UUID]:
    return mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _created() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


def _updated() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


# ================================================================ master data
class Distributor(Base):
    """The MSME distributor / 3PL running the depot."""

    __tablename__ = "distributors"
    id: Mapped[uuid.UUID] = _uuid()
    name: Mapped[str] = mapped_column(String(160))
    depot_name: Mapped[str] = mapped_column(String(160))
    city: Mapped[str] = mapped_column(String(80))
    gstin: Mapped[str | None] = mapped_column(String(15))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class Driver(Base):
    __tablename__ = "drivers"
    __table_args__ = (
        CheckConstraint(f"preferred_language in {_LANG_CHECK}", name="ck_driver_language"),
        CheckConstraint("cash_in_hand_paise >= 0", name="ck_driver_cash"),
    )
    id: Mapped[uuid.UUID] = _uuid()
    code: Mapped[str] = mapped_column(String(20), unique=True)  # D-101 – used for demo login
    distributor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("distributors.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    phone: Mapped[str] = mapped_column(String(20))
    preferred_language: Mapped[str] = mapped_column(String(12))
    vehicle_number: Mapped[str | None] = mapped_column(String(20))
    vehicle_type: Mapped[str | None] = mapped_column(String(40))
    pin_hash: Mapped[str] = mapped_column(String(128))
    cash_in_hand_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class Dispatcher(Base):
    __tablename__ = "dispatchers"
    id: Mapped[uuid.UUID] = _uuid()
    distributor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("distributors.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(160), unique=True)
    created_at: Mapped[datetime] = _created()


class Customer(Base):
    """A shop. `aliases` lets spoken names ('Sharma ji', 'शर्मा जी') resolve to the right customer."""

    __tablename__ = "customers"
    __table_args__ = (
        CheckConstraint("credit_limit_paise >= 0 and outstanding_paise >= 0", name="ck_customer_money"),
    )
    id: Mapped[uuid.UUID] = _uuid()
    distributor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("distributors.id"), index=True)
    name: Mapped[str] = mapped_column(String(160))
    aliases: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    city: Mapped[str] = mapped_column(String(80))
    phone: Mapped[str | None] = mapped_column(String(20))
    credit_limit_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    outstanding_paise: Mapped[int] = mapped_column(BigInteger, default=0)  # opening balance + short payments
    cheque_allowed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class Product(Base):
    __tablename__ = "products"
    sku: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(160))
    unit: Mapped[str] = mapped_column(String(20))  # carton, tin, box, bag
    unit_price_paise: Mapped[int] = mapped_column(BigInteger)


# ================================================================ orders and invoices (mirror of the TMS)
class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint("status in ('assigned','delivered','partially_delivered','failed','cancelled')", name="ck_order_status"),
        Index("ix_orders_driver_date", "driver_id", "route_date", "stop_seq"),
    )
    id: Mapped[uuid.UUID] = _uuid()
    code: Mapped[str] = mapped_column(String(20), unique=True)
    distributor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("distributors.id"))
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.id"), index=True)
    driver_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("drivers.id"))
    route_date: Mapped[date] = mapped_column(Date)
    stop_seq: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(24), default="assigned")
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()

    customer: Mapped[Customer] = relationship(lazy="joined")
    lines: Mapped[list["OrderLine"]] = relationship(lazy="selectin", order_by="OrderLine.id")
    invoice: Mapped["Invoice"] = relationship(lazy="joined", uselist=False)


class OrderLine(Base):
    __tablename__ = "order_lines"
    __table_args__ = (CheckConstraint("qty > 0 and unit_price_paise >= 0", name="ck_order_line_values"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id"), index=True)
    sku: Mapped[str] = mapped_column(ForeignKey("products.sku"))
    qty: Mapped[int] = mapped_column(Integer)
    unit_price_paise: Mapped[int] = mapped_column(BigInteger)

    product: Mapped[Product] = relationship(lazy="joined")


class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        CheckConstraint("status in ('open','settled','partially_settled','disputed')", name="ck_invoice_status"),
        CheckConstraint("amount_paise >= 0", name="ck_invoice_amount"),
    )
    id: Mapped[uuid.UUID] = _uuid()
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id"), unique=True)
    number: Mapped[str] = mapped_column(String(30), unique=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(24), default="open")
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


# ================================================================ delivery closure
DELIVERY_STATUSES = (
    "needs_clarification", "pending_approval", "pending_confirmation",
    "committed", "undone", "cancelled", "rejected",
)
IN_PROGRESS_STATUSES = ("needs_clarification", "pending_approval", "pending_confirmation")


class Delivery(Base):
    """One attempt to close an order (table `delivery_attempts`)."""

    __tablename__ = "delivery_attempts"
    __table_args__ = (
        CheckConstraint("status in ('" + "','".join(DELIVERY_STATUSES) + "')", name="ck_delivery_status"),
        CheckConstraint("delivered_qty >= 0 and damaged_qty >= 0 and returned_qty >= 0", name="ck_delivery_qty"),
        CheckConstraint("cash_paise >= 0 and upi_paise >= 0 and short_paise >= 0", name="ck_delivery_money"),
        CheckConstraint("confidence >= 0 and confidence <= 1", name="ck_delivery_confidence"),
        CheckConstraint("upi_mode in ('link','at_shop')", name="ck_delivery_upi_mode"),
        # Only one in-progress attempt per order …
        Index("uq_delivery_one_in_progress_per_order", "order_id", unique=True,
              postgresql_where=text("status in ('needs_clarification','pending_approval','pending_confirmation')")),
        # … and never two saved closures of the same order (Phase 4 rule "never close an order twice").
        # An undone closure has status 'undone', so the order can be closed again after an undo.
        Index("uq_delivery_one_committed_per_order", "order_id", unique=True, postgresql_where=text("status = 'committed'")),
        Index("ix_delivery_attempts_driver_created", "driver_id", "created_at"),
        Index("ix_delivery_attempts_status", "status"),
    )
    id: Mapped[uuid.UUID] = _uuid()
    order_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("orders.id"), index=True)
    driver_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("drivers.id"))
    session_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("agent_sessions.id"), index=True)
    delivered_qty: Mapped[int] = mapped_column(Integer)
    damaged_qty: Mapped[int] = mapped_column(Integer, default=0)
    returned_qty: Mapped[int] = mapped_column(Integer, default=0)
    due_paise: Mapped[int] = mapped_column(BigInteger)
    cash_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    upi_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    short_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    damage_value_paise: Mapped[int] = mapped_column(BigInteger, default=0)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    notes: Mapped[str | None] = mapped_column(Text)
    pod_ref: Mapped[str | None] = mapped_column(String(80))  # proof-of-delivery reference in the (sandbox) TMS
    issues: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    status: Mapped[str] = mapped_column(String(24))
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()
    committed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    undo_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # When the driver said "yes" to the read-back. If a dispatcher still has to approve, the closure is
    # saved automatically once approved – the driver is not asked again (resume without repeating).
    driver_confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # How the UPI part is settled: 'link' = send a payment link (pending until paid);
    # 'at_shop' = driver says the customer already paid by UPI at the shop (reported, to be verified).
    upi_mode: Mapped[str] = mapped_column(String(8), default="link", server_default="link")
    upi_reference: Mapped[str | None] = mapped_column(String(40))   # UTR / last digits the driver read out, if any

    order: Mapped[Order] = relationship(lazy="joined")
    items: Mapped[list["DeliveryItem"]] = relationship(lazy="selectin", order_by="DeliveryItem.id", cascade="all, delete-orphan")


DeliveryAttempt = Delivery  # name used in the docs


WORKFLOW_STEP_STATUSES = ("pending", "done", "waiting", "blocked", "skipped", "failed", "reversed")


class WorkflowStep(Base):
    """Phase 4: one row per step of the delivery-closure workflow, so a resumed agent (or a person)
    can see exactly what has already happened and what is left. Every change is also audited."""

    __tablename__ = "workflow_steps"
    __table_args__ = (
        UniqueConstraint("delivery_id", "step", name="uq_workflow_step_per_delivery"),
        CheckConstraint("status in ('" + "','".join(WORKFLOW_STEP_STATUSES) + "')", name="ck_workflow_step_status"),
    )
    id: Mapped[uuid.UUID] = _uuid()
    delivery_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("delivery_attempts.id"), index=True)
    step: Mapped[str] = mapped_column(String(40))
    seq: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(12))
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class DeliveryItem(Base):
    """Per order line: what was delivered, damaged or returned in this attempt."""

    __tablename__ = "delivery_items"
    __table_args__ = (
        UniqueConstraint("delivery_id", "order_line_id", name="uq_delivery_item_line"),
        CheckConstraint("delivered_qty >= 0 and damaged_qty >= 0 and returned_qty >= 0", name="ck_delivery_item_qty"),
    )
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    delivery_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("delivery_attempts.id", ondelete="CASCADE"), index=True)
    order_line_id: Mapped[int] = mapped_column(ForeignKey("order_lines.id"))
    sku: Mapped[str] = mapped_column(ForeignKey("products.sku"))
    ordered_qty: Mapped[int] = mapped_column(Integer)
    delivered_qty: Mapped[int] = mapped_column(Integer)
    damaged_qty: Mapped[int] = mapped_column(Integer, default=0)
    returned_qty: Mapped[int] = mapped_column(Integer, default=0)
    unit_price_paise: Mapped[int] = mapped_column(BigInteger)


class LedgerEntry(Base):
    """Append-only cash book used for reconciliation (database trigger blocks UPDATE/DELETE)."""

    __tablename__ = "ledger_entries"
    __table_args__ = (
        CheckConstraint("kind in ('cash_collected','upi_requested','upi_reported','upi_received','short_payment','reversal')", name="ck_ledger_kind"),
        CheckConstraint("amount_paise >= 0", name="ck_ledger_amount"),
        CheckConstraint("(kind = 'reversal') = (reverses_id is not null)", name="ck_ledger_reversal_ref"),
        Index("ix_ledger_driver_created", "driver_id", "created_at"),
    )
    id: Mapped[uuid.UUID] = _uuid()
    delivery_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("delivery_attempts.id"), index=True)
    driver_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("drivers.id"))
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    reverses_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("ledger_entries.id"))
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    created_at: Mapped[datetime] = _created()


# 'reported' = the driver says the customer already paid by UPI at the shop (e.g. scanned a QR code).
# It is NOT counted as received until verified (bank statement / gateway / dispatcher) → 'paid'.
PAYMENT_STATUSES = ("received", "link_sent", "reported", "paid", "cancelled", "expired", "reversed")


class Payment(Base):
    """Money for a delivery: cash received by the driver, or a (sandbox) UPI payment link."""

    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint("method in ('cash','upi')", name="ck_payment_method"),
        CheckConstraint("status in ('" + "','".join(PAYMENT_STATUSES) + "')", name="ck_payment_status"),
        CheckConstraint("amount_paise > 0", name="ck_payment_amount"),
        CheckConstraint("method = 'cash' or provider_ref is not null", name="ck_payment_upi_ref"),
    )
    id: Mapped[uuid.UUID] = _uuid()
    delivery_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("delivery_attempts.id"), index=True)
    customer_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("customers.id"))
    method: Mapped[str] = mapped_column(String(8))
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(12))
    provider: Mapped[str | None] = mapped_column(String(30))
    provider_ref: Mapped[str | None] = mapped_column(String(80), unique=True)
    short_url: Mapped[str | None] = mapped_column(String(200))
    payer_name: Mapped[str] = mapped_column(String(160))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class DamageClaim(Base):
    __tablename__ = "damage_claims"
    __table_args__ = (
        CheckConstraint("status in ('submitted','pending_approval','approved','rejected','withdrawn')", name="ck_claim_status"),
        CheckConstraint("damaged_qty > 0 and amount_paise >= 0", name="ck_claim_values"),
    )
    id: Mapped[uuid.UUID] = _uuid()
    delivery_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("delivery_attempts.id"), index=True)
    damaged_qty: Mapped[int] = mapped_column(Integer)
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    photo_uri: Mapped[str | None] = mapped_column(String(400))
    photo_sha256: Mapped[str | None] = mapped_column(String(64))
    photo_content_type: Mapped[str | None] = mapped_column(String(40))
    photo_uploaded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ai_assessment: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # filled by the vision check (later phase)
    ai_confidence: Mapped[float | None] = mapped_column(Float)
    provider_ref: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


class Approval(Base):
    __tablename__ = "approvals"
    __table_args__ = (
        CheckConstraint("kind in ('short_payment','high_value_damage','duplicate_order','low_confidence','policy_exception')", name="ck_approval_kind"),
        CheckConstraint("status in ('pending','approved','rejected','expired')", name="ck_approval_status"),
        Index("ix_approvals_status_requested", "status", "requested_at"),
    )
    id: Mapped[uuid.UUID] = _uuid()
    delivery_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("delivery_attempts.id"), index=True)
    kind: Mapped[str] = mapped_column(String(24))
    reason: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(12), default="pending")
    requested_at: Mapped[datetime] = _created()
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("dispatchers.id"))
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    decision_note: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = _updated()


class UndoTransaction(Base):
    """One record per undo: what was reversed and when (R14). Compensating entries live in the ledger."""

    __tablename__ = "undo_transactions"
    __table_args__ = (CheckConstraint("status in ('completed','refused')", name="ck_undo_status"),)
    id: Mapped[uuid.UUID] = _uuid()
    delivery_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("delivery_attempts.id"), index=True)
    requested_by_type: Mapped[str] = mapped_column(String(16))
    requested_by_id: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(12))
    reason: Mapped[str | None] = mapped_column(Text)            # why it was refused, if it was
    seconds_left: Mapped[int | None] = mapped_column(Integer)   # how much of the window remained
    reversed_ledger_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)
    cancelled_payment_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)
    withdrawn_claim_ids: Mapped[list[str]] = mapped_column(JSONB, default=list)
    voided_pod_ref: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = _created()


class ReconciliationRecord(Base):
    """A driver's cash-up for a day, frozen when the dispatcher closes the day."""

    __tablename__ = "reconciliation_records"
    __table_args__ = (
        UniqueConstraint("driver_id", "route_date", name="uq_reconciliation_driver_day"),
        CheckConstraint("status in ('reconciled','upi_pending','short','not_started')", name="ck_reconciliation_status"),
    )
    id: Mapped[uuid.UUID] = _uuid()
    driver_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("drivers.id"))
    route_date: Mapped[date] = mapped_column(Date)
    deliveries: Mapped[int] = mapped_column(Integer)
    expected_paise: Mapped[int] = mapped_column(BigInteger)
    cash_paise: Mapped[int] = mapped_column(BigInteger)
    upi_received_paise: Mapped[int] = mapped_column(BigInteger)
    upi_pending_paise: Mapped[int] = mapped_column(BigInteger)
    short_paise: Mapped[int] = mapped_column(BigInteger)
    cash_in_hand_paise: Mapped[int] = mapped_column(BigInteger)
    status: Mapped[str] = mapped_column(String(16))
    closed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("dispatchers.id"))
    created_at: Mapped[datetime] = _created()


# ================================================================ agent
class AgentSession(Base):
    """One conversation between a driver and the agent. Suspended while a dispatcher decides (R12)."""

    __tablename__ = "agent_sessions"
    __table_args__ = (
        CheckConstraint("status in ('active','suspended','ended')", name="ck_session_status"),
        CheckConstraint("channel in ('app','phone','demo')", name="ck_session_channel"),
        CheckConstraint(f"language in {_LANG_CHECK}", name="ck_session_language"),
        Index("ix_agent_sessions_driver_started", "driver_id", "started_at"),
    )
    id: Mapped[uuid.UUID] = _uuid()
    driver_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("drivers.id"))
    order_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("orders.id"))
    language: Mapped[str] = mapped_column(String(12))
    channel: Mapped[str] = mapped_column(String(8))
    status: Mapped[str] = mapped_column(String(12), default="active")
    suspended_reason: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = _created()
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = _updated()


class AgentAction(Base):
    """Each step the agent took in a session (tool calls, pauses, resumes) with timing (R17)."""

    __tablename__ = "agent_actions"
    __table_args__ = (
        CheckConstraint("status in ('ok','error','paused','resumed')", name="ck_agent_action_status"),
        Index("ix_agent_actions_session_created", "session_id", "created_at"),
    )
    id: Mapped[uuid.UUID] = _uuid()
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agent_sessions.id"))
    delivery_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("delivery_attempts.id"))
    action: Mapped[str] = mapped_column(String(40))     # propose_delivery, confirm_delivery, paused, resumed, …
    input: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    output: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(10))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    # Set in Python at the moment the action happens: several actions share one transaction, and
    # the database's now() would give them all the same time.
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC),
                                                 server_default=func.now(), nullable=False)


# ================================================================ policies
class CompanyPolicy(Base):
    """A company rule with its source document, section and machine-checkable conditions (R15)."""

    __tablename__ = "company_policies"
    __table_args__ = (
        CheckConstraint("category in ('payment','damage','returns','cash','corrections','delivery')", name="ck_policy_category"),
    )
    id: Mapped[uuid.UUID] = _uuid()
    code: Mapped[str] = mapped_column(String(30), unique=True)            # PAY-CHEQUE-01
    distributor_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("distributors.id"), index=True)
    category: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(160))
    rule_text: Mapped[str] = mapped_column(Text)                          # English source of truth
    summaries: Mapped[dict[str, str]] = mapped_column(JSONB, default=dict)  # one line per language (5 languages)
    conditions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)
    keywords: Mapped[list[str]] = mapped_column(ARRAY(String), default=list)
    source_document: Mapped[str] = mapped_column(String(160))
    source_section: Mapped[str] = mapped_column(String(20))
    version: Mapped[str] = mapped_column(String(10))
    effective_from: Mapped[date] = mapped_column(Date)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = _created()
    updated_at: Mapped[datetime] = _updated()


# ================================================================ sandbox (mock external systems)
class SandboxUpiPayment(Base):
    """State held by the mock UPI provider – stands in for a payment gateway's test mode."""

    __tablename__ = "sandbox_upi_payments"
    ref: Mapped[str] = mapped_column(String(80), primary_key=True)
    merchant_idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    amount_paise: Mapped[int] = mapped_column(BigInteger)
    payer_name: Mapped[str] = mapped_column(String(160))
    status: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = _created()


class SandboxTmsPod(Base):
    """Proof-of-delivery records held by the mock transport management system."""

    __tablename__ = "sandbox_tms_pods"
    ref: Mapped[str] = mapped_column(String(80), primary_key=True)
    order_code: Mapped[str] = mapped_column(String(20))
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(16))  # recorded | voided
    created_at: Mapped[datetime] = _created()


class SandboxClaim(Base):
    __tablename__ = "sandbox_claims"
    ref: Mapped[str] = mapped_column(String(80), primary_key=True)
    idempotency_key: Mapped[str] = mapped_column(String(120), unique=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(16))  # open | withdrawn
    created_at: Mapped[datetime] = _created()


# ================================================================ cross-cutting
class AuditLog(Base):
    """Append-only, hash-chained audit trail (R18) – also feeds the live timeline (R16)."""

    __tablename__ = "audit_logs"
    __table_args__ = (
        Index("ix_audit_logs_entity", "entity_type", "entity_id"),
        Index("ix_audit_logs_correlation", "correlation_id"),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    actor_type: Mapped[str] = mapped_column(String(16))  # driver | agent | dispatcher | system | provider
    actor_id: Mapped[str | None] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(60))
    entity_type: Mapped[str] = mapped_column(String(30))
    entity_id: Mapped[str] = mapped_column(String(64))
    correlation_id: Mapped[str | None] = mapped_column(String(64))
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    prev_hash: Mapped[str] = mapped_column(String(64))
    hash: Mapped[str] = mapped_column(String(64), unique=True)


Event = AuditLog  # older name used by the event bus


OPS_EVENT_TYPES = (
    "session_started", "audio_received", "intent_understood", "correction_detected", "order_retrieved",
    "invoice_validated", "delivery_record_created", "cash_logged", "upi_link_generated", "damage_claim_created",
    "approval_requested", "approval_granted", "approval_rejected", "approval_expired", "workflow_resumed",
    "delivery_confirmed", "undo_requested", "undo_completed", "first_reply",
)


class OpsEvent(Base):
    """Operational event stream for the live timeline and analytics (Phase 7).

    One row per significant step, with the ids needed to slice it (session, driver, order, delivery), how long it
    took, whether it worked, and non-sensitive metadata. `seq` gives a strict, gap-detectable order: rows are
    inserted under the same advisory lock as the audit chain, so seq order = commit order.
    """

    __tablename__ = "ops_events"
    __table_args__ = (
        CheckConstraint(f"type in {OPS_EVENT_TYPES}", name="ck_ops_event_type"),
        CheckConstraint("status in ('ok','error')", name="ck_ops_event_status"),
        Index("ix_ops_events_ts", "ts"),
        Index("ix_ops_events_type_ts", "type", "ts"),
        Index("ix_ops_events_delivery", "delivery_id"),
    )
    seq: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    event_id: Mapped[uuid.UUID] = mapped_column(unique=True, default=uuid.uuid4)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    type: Mapped[str] = mapped_column(String(32))
    session_id: Mapped[uuid.UUID | None] = mapped_column()
    driver_id: Mapped[uuid.UUID | None] = mapped_column()
    order_id: Mapped[uuid.UUID | None] = mapped_column()
    delivery_id: Mapped[uuid.UUID | None] = mapped_column()
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(8), default="ok")
    source: Mapped[str] = mapped_column(String(16), default="backend")   # backend | live (voice gateway)
    audit_id: Mapped[int | None] = mapped_column(BigInteger)             # the audit-log row it came from, if any
    meta: Mapped[dict[str, Any]] = mapped_column("metadata", JSONB, default=dict)


class IdempotencyKey(Base):
    __tablename__ = "idempotency_keys"
    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    scope: Mapped[str] = mapped_column(String(80))
    request_hash: Mapped[str] = mapped_column(String(64))
    status_code: Mapped[int] = mapped_column(Integer)
    response: Mapped[dict[str, Any]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = _created()
