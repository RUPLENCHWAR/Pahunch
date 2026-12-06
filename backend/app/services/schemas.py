"""Typed results returned by services – shared by the REST API and (Phase 2) the agent tools."""

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class IssueOut(BaseModel):
    kind: str
    severity: Literal["clarify", "approval"]
    message: str
    details: dict[str, Any] = {}


class ApprovalContext(BaseModel):
    """Everything a dispatcher needs to decide in one click – read from the database, never re-entered."""

    driver_id: uuid.UUID
    driver_name: str
    driver_code: str
    driver_phone: str
    customer_name: str
    order_code: str
    invoice_number: str | None
    invoice_paise: int | None
    delivery_status: str
    ordered_qty: int
    delivered_qty: int
    damaged_qty: int
    returned_qty: int
    due_paise: int
    cash_paise: int
    upi_paise: int
    upi_mode: str
    short_paise: int
    damage_value_paise: int
    confidence: float
    customer_outstanding_paise: int
    customer_credit_limit_paise: int
    driver_confirmed: bool
    read_back: str
    requested_action: str = Field(description="What approving lets happen, with the amounts")
    on_approve: str
    on_reject: str


class ApprovalOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    delivery_id: uuid.UUID
    kind: str
    reason: str
    payload: dict[str, Any]
    status: str
    requested_at: datetime
    decided_at: datetime | None
    decision_note: str | None
    decided_by: uuid.UUID | None = None
    decided_by_name: str | None = None
    expires_at: datetime | None = None
    context: ApprovalContext | None = None


class UpiLinkOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    provider: str
    provider_ref: str
    short_url: str
    amount_paise: int
    status: str


class PaymentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    method: Literal["cash", "upi"]
    amount_paise: int
    status: str
    provider: str | None
    provider_ref: str | None
    short_url: str | None
    paid_at: datetime | None
    created_at: datetime


class DeliveryItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    sku: str
    ordered_qty: int
    delivered_qty: int
    damaged_qty: int
    returned_qty: int
    unit_price_paise: int


class ClaimOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    delivery_id: uuid.UUID
    damaged_qty: int
    amount_paise: int
    status: str
    photo_uri: str | None
    photo_sha256: str | None = None
    photo_uploaded_at: datetime | None = None
    provider_ref: str | None
    has_photo: bool = False
    ai_assessment: dict[str, Any] | None = Field(default=None, description="Camera damage check: verdict, photo quality, "
                                                 "confidence, recommendation – advice only; `simulated` = offline fake")


class PaymentSettlementOut(BaseModel):
    """Money side of a closure, kept separate from delivery completion and claim status (Phase 4)."""
    due_paise: int = Field(description="Accepted units × invoice unit price – damaged/returned units are not billed")
    cash_received_paise: int
    upi_requested_paise: int = Field(description="Amount of the UPI link that was SENT – not money received")
    upi_reported_paise: int = Field(default=0, description="UPI the driver says was paid at the shop – NOT verified yet")
    upi_received_paise: int = Field(description="UPI actually received (link paid, or a reported payment verified)")
    upi_pending_paise: int = Field(description="Link sent but unpaid + reported but unverified")
    short_paise: int
    status: Literal["not_started", "settled", "pending_upi", "pending_verification", "short", "reversed"]


class SettlementOut(BaseModel):
    delivery: Literal["not_completed", "completed", "reversed"]
    accepted_qty: int
    damaged_qty: int
    returned_qty: int
    claim: Literal["none", "to_be_created", "submitted", "approved", "rejected", "withdrawn"]
    payment: PaymentSettlementOut
    reconciled: bool = Field(description="True only when the delivery is completed AND every rupee due is received")
    basis: str = Field(description="How the balance was calculated, from invoice values")


class WorkflowStepOut(BaseModel):
    step: str
    label: str
    status: str
    detail: dict[str, Any] = {}
    at: str | None = None


class ConfirmationOut(BaseModel):
    """The six facts the agent reads back before anything consequential is saved (Phase 6)."""

    delivered_qty: int
    damaged_qty: int
    unit: str
    cash_paise: int
    upi_requested_paise: int
    upi_kind: Literal["none", "sandbox_link", "paid_at_shop"] = Field(
        description="sandbox_link = a payment REQUEST from the mock UPI provider, never a payment; paid_at_shop = reported by the driver, unverified")
    pending_approvals: list[str]
    approval_status: str
    claim_status: str
    spoken: str = Field(description="Concise English summary of the six facts; the agent says it in the driver's language")


class DeliveryOut(BaseModel):
    id: uuid.UUID
    order_id: uuid.UUID
    order_code: str
    customer_name: str
    driver_id: uuid.UUID
    driver_name: str
    driver_vehicle: str | None
    status: str
    ordered_qty: int
    delivered_qty: int
    damaged_qty: int
    returned_qty: int
    due_paise: int
    cash_paise: int
    upi_paise: int
    short_paise: int
    damage_value_paise: int
    confidence: float
    pod_ref: str | None = None
    issues: list[IssueOut]
    items: list[DeliveryItemOut] = []
    approvals: list[ApprovalOut] = []
    payments: list[PaymentOut] = []
    upi_link: UpiLinkOut | None = None
    claim: ClaimOut | None = None
    session_id: uuid.UUID | None = None
    created_at: datetime
    committed_at: datetime | None
    undo_until: datetime | None
    read_back: str = Field(description="Plain summary the agent reads back before committing")
    driver_confirmed_at: datetime | None = None
    upi_mode: Literal["link", "at_shop"] = "link"
    upi_reference: str | None = None
    settlement: SettlementOut | None = None
    workflow: list[WorkflowStepOut] = []
    final_summary: str | None = None
    confirmation: ConfirmationOut | None = None
    undo_seconds_left: int | None = Field(default=None, description="Server-side seconds left to undo (0 = closed); use this, not the phone's clock")
    undo_summary: str | None = Field(default=None, description="What the undo reversed (only when status = undone)")
    server_time: datetime | None = None


class DeliveryItemIn(BaseModel):
    sku: str = Field(min_length=1, max_length=40)
    delivered_qty: int = Field(ge=0)
    damaged_qty: int = Field(default=0, ge=0)
    returned_qty: int = Field(default=0, ge=0)


class ProposeDeliveryIn(BaseModel):
    driver_id: uuid.UUID
    order_id: uuid.UUID
    delivered_qty: int = Field(ge=0)
    damaged_qty: int = Field(default=0, ge=0)
    returned_qty: int = Field(default=0, ge=0)
    cash_paise: int = Field(default=0, ge=0)
    upi_paise: int | None = Field(default=None, ge=0, description="Explicit UPI amount")
    upi_for_balance: bool = Field(default=False, description="'Baaki UPI pe bhejo' – UPI for whatever is left")
    upi_paid_at_shop: bool = Field(default=False, description="Customer ALREADY paid the UPI part at the shop (QR) – recorded as "
                                                              "reported by the driver, counted only after verification")
    upi_reference: str | None = Field(default=None, max_length=40, description="UTR / reference the driver read out, if any")
    confidence: float = Field(default=1.0, ge=0, le=1)
    notes: str | None = Field(default=None, max_length=500)
    session_id: uuid.UUID | None = None
    items: list[DeliveryItemIn] | None = Field(default=None, description="Per-line quantities; required for multi-product orders")


class ReviseDeliveryIn(BaseModel):
    delivered_qty: int | None = Field(default=None, ge=0)
    damaged_qty: int | None = Field(default=None, ge=0)
    returned_qty: int | None = Field(default=None, ge=0)
    cash_paise: int | None = Field(default=None, ge=0)
    upi_paise: int | None = Field(default=None, ge=0)
    upi_for_balance: bool | None = None
    upi_paid_at_shop: bool | None = None
    upi_reference: str | None = Field(default=None, max_length=40)
    confidence: float | None = Field(default=None, ge=0, le=1)
    notes: str | None = Field(default=None, max_length=500)
    items: list[DeliveryItemIn] | None = None


class DecisionIn(BaseModel):
    decision: Literal["approve", "reject"]
    dispatcher_id: uuid.UUID | None = None
    note: str | None = None


class OrderLineOut(BaseModel):
    sku: str
    name: str
    unit: str
    qty: int
    unit_price_paise: int


class StopOut(BaseModel):
    order_id: uuid.UUID
    order_code: str
    stop_seq: int
    status: str
    customer_id: uuid.UUID
    customer_name: str
    customer_aliases: list[str]
    city: str
    lines: list[OrderLineOut]
    ordered_qty: int
    invoice_number: str
    invoice_paise: int
    invoice_status: str


class RouteOut(BaseModel):
    driver_id: uuid.UUID
    driver_name: str
    preferred_language: str
    route_date: date
    cash_in_hand_paise: int
    stops: list[StopOut]


class OrderMatch(BaseModel):
    order_id: uuid.UUID
    order_code: str
    customer_name: str
    score: float


class ReconciliationRow(BaseModel):
    driver_id: uuid.UUID
    driver_name: str
    deliveries: int
    due_paise: int
    cash_paise: int
    upi_requested_paise: int
    upi_received_paise: int
    upi_pending_paise: int
    short_paise: int
    cash_in_hand_paise: int


class DriverOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    code: str
    name: str
    phone: str
    preferred_language: str
    vehicle_number: str | None
    vehicle_type: str | None
    cash_in_hand_paise: int


class AssessmentOut(BaseModel):
    """Dry-run result of POST /deliveries/validate – nothing is saved."""

    order_code: str
    ordered_qty: int
    due_paise: int
    upi_paise: int
    short_paise: int
    damage_value_paise: int
    outcome: Literal["needs_clarification", "pending_approval", "pending_confirmation"]
    issues: list[IssueOut]


class OrderOut(BaseModel):
    id: uuid.UUID
    code: str
    status: str
    route_date: date
    stop_seq: int
    driver_id: uuid.UUID
    customer_id: uuid.UUID
    customer_name: str
    lines: list[OrderLineOut]
    ordered_qty: int
    invoice_number: str
    invoice_paise: int
    invoice_status: str


class InvoiceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    order_id: uuid.UUID
    number: str
    amount_paise: int
    status: str


# ---------------------------------------------------------------- agent sessions
class SessionIn(BaseModel):
    driver_id: uuid.UUID
    order_id: uuid.UUID | None = None
    language: Literal["hinglish", "hi-IN", "en-IN", "mr-IN", "gu-IN"]
    channel: Literal["app", "phone", "demo"] = "app"


class AgentActionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    action: str
    status: str
    delivery_id: uuid.UUID | None
    input: dict[str, Any]
    output: dict[str, Any]
    duration_ms: int | None
    created_at: datetime


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    driver_id: uuid.UUID
    order_id: uuid.UUID | None
    language: str
    channel: str
    status: Literal["active", "suspended", "ended"]
    suspended_reason: str | None
    started_at: datetime
    ended_at: datetime | None
    actions: list[AgentActionOut] = []


# ---------------------------------------------------------------- policies
class PolicyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    code: str
    category: str
    title: str
    rule_text: str
    summaries: dict[str, str]
    conditions: list[dict[str, Any]]
    source_document: str
    source_section: str
    version: str
    effective_from: date

    @property
    def citation(self) -> str:
        return f"{self.source_document} v{self.version}, §{self.source_section}"


class PolicyAskIn(BaseModel):
    question: str = Field(min_length=2, max_length=300)
    language: Literal["hinglish", "hi-IN", "en-IN", "mr-IN", "gu-IN"] = "en-IN"


class PolicyAnswer(BaseModel):
    code: str
    title: str
    answer: str = Field(description="Summary in the requested language")
    rule_text: str
    citation: str
    score: float


class PolicyAskOut(BaseModel):
    question: str
    language: str
    matches: list[PolicyAnswer]
    method: Literal["keyword"] = Field(default="keyword", description="Gemini grounding replaces this in a later phase")


class PolicyCheckIn(BaseModel):
    """Evaluate a policy's conditions for a concrete situation."""

    customer_id: uuid.UUID | None = None
    driver_id: uuid.UUID | None = None
    amount_paise: int | None = Field(default=None, ge=0)


class ConditionResult(BaseModel):
    type: str
    message: str
    passed: bool | None = Field(description="None when the condition can't be evaluated from the given facts")


class PolicyCheckOut(BaseModel):
    code: str
    allowed: bool
    requires_approval: bool
    results: list[ConditionResult]
    citation: str


# ---------------------------------------------------------------- ledger
class LedgerEntryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    delivery_id: uuid.UUID
    kind: str
    amount_paise: int
    reverses_id: uuid.UUID | None
    created_at: datetime


class CustomerBalanceOut(BaseModel):
    customer_id: uuid.UUID
    customer_name: str
    credit_limit_paise: int
    outstanding_paise: int
    upi_pending_paise: int
    total_exposure_paise: int
    available_credit_paise: int
    over_limit: bool


class CloseDayIn(BaseModel):
    driver_id: uuid.UUID
    route_date: date | None = None
    dispatcher_id: uuid.UUID | None = None


class ReconciliationRecordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    driver_id: uuid.UUID
    route_date: date
    deliveries: int
    expected_paise: int
    cash_paise: int
    upi_received_paise: int
    upi_pending_paise: int
    short_paise: int
    cash_in_hand_paise: int
    status: str
    created_at: datetime


class UndoTransactionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    delivery_id: uuid.UUID
    status: str
    reason: str | None
    seconds_left: int | None
    reversed_ledger_ids: list[str]
    cancelled_payment_ids: list[str]
    withdrawn_claim_ids: list[str]
    voided_pod_ref: str | None
    created_at: datetime


class VerifyUpiIn(BaseModel):
    """Dispatcher (or the bank-statement match) checks a UPI payment the driver reported as paid at the shop."""
    decision: Literal["received", "not_received"]
    dispatcher_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=300)
