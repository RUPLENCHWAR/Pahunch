"""Delivery validation and exception detection (R4, R9, R10, X4).

Pure functions: given the facts, decide what is wrong. No database, no LLM.
The agent extracts facts from speech; these rules decide what happens next, deterministically.
"""

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from app.domain.money import format_inr


class Severity(StrEnum):
    CLARIFY = "clarify"    # ask the driver – nothing goes to the dispatcher yet
    APPROVAL = "approval"  # needs a dispatcher decision (human in the loop)


class IssueKind(StrEnum):
    QTY_MISMATCH = "qty_mismatch"
    OVERPAYMENT = "overpayment"
    LOW_CONFIDENCE = "low_confidence"
    SHORT_PAYMENT = "short_payment"
    HIGH_VALUE_DAMAGE = "high_value_damage"
    DUPLICATE_ORDER = "duplicate_order"


@dataclass(frozen=True)
class Issue:
    kind: IssueKind
    severity: Severity
    message: str
    details: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {"kind": self.kind.value, "severity": self.severity.value, "message": self.message, "details": self.details}


@dataclass(frozen=True)
class OrderFacts:
    ordered_qty: int
    unit_price_paise: int  # weighted unit price for multi-line orders
    invoice_paise: int


@dataclass(frozen=True)
class ProposalFacts:
    delivered_qty: int
    damaged_qty: int = 0
    returned_qty: int = 0
    cash_paise: int = 0
    upi_paise: int = 0
    confidence: float = 1.0


@dataclass(frozen=True)
class LineFacts:
    """One order line in a delivery attempt."""

    sku: str
    ordered_qty: int
    unit_price_paise: int
    delivered_qty: int
    damaged_qty: int = 0
    returned_qty: int = 0


@dataclass(frozen=True)
class CustomerFacts:
    outstanding_paise: int = 0
    credit_limit_paise: int = 0


@dataclass(frozen=True)
class DuplicateFacts:
    """Signals gathered by the service before calling the rules."""

    order_already_closed: bool = False
    same_customer_amount_today: list[str] = field(default_factory=list)  # other order codes


@dataclass(frozen=True)
class Thresholds:
    high_value_damage_paise: int
    low_confidence: float


@dataclass(frozen=True)
class Assessment:
    due_paise: int
    short_paise: int
    damage_value_paise: int
    issues: list[Issue]

    @property
    def needs_clarification(self) -> bool:
        return any(i.severity is Severity.CLARIFY for i in self.issues)

    @property
    def needs_approval(self) -> bool:
        return any(i.severity is Severity.APPROVAL for i in self.issues)

    @property
    def approval_issues(self) -> list[Issue]:
        return [i for i in self.issues if i.severity is Severity.APPROVAL]


def amount_due(delivered_qty: int, unit_price_paise: int) -> int:
    """The customer pays only for goods accepted in good condition."""
    return delivered_qty * unit_price_paise


def due_for(order: OrderFacts, delivered_qty: int, lines: list[LineFacts] | None = None) -> int:
    if lines:
        return sum(line.delivered_qty * line.unit_price_paise for line in lines)
    return amount_due(delivered_qty, order.unit_price_paise)


def balance_for_upi(order: OrderFacts, delivered_qty: int, cash_paise: int, lines: list[LineFacts] | None = None) -> int:
    """'Baaki UPI pe bhejo' – the remaining amount after cash, never negative."""
    return max(due_for(order, delivered_qty, lines) - cash_paise, 0)


def assess(order: OrderFacts, p: ProposalFacts, dup: DuplicateFacts, t: Thresholds,
           lines: list[LineFacts] | None = None, customer: CustomerFacts | None = None,
           *, unclear_before: bool = False) -> Assessment:
    """`unclear_before`: the previous attempt for this delivery was already below the confidence threshold.
    First unclear attempt → ask the driver to repeat (clarify). Still unclear after the repeat → a dispatcher decides."""
    if min(p.delivered_qty, p.damaged_qty, p.returned_qty, p.cash_paise, p.upi_paise) < 0:
        raise ValueError("Quantities and amounts cannot be negative")

    issues: list[Issue] = []
    due = due_for(order, p.delivered_qty, lines)
    collected = p.cash_paise + p.upi_paise
    short = max(due - collected, 0)
    damage_value = (sum(line.damaged_qty * line.unit_price_paise for line in lines) if lines
                    else p.damaged_qty * order.unit_price_paise)

    # R4 – quantities must add up to what was ordered.
    accounted = p.delivered_qty + p.damaged_qty + p.returned_qty
    if accounted != order.ordered_qty:
        issues.append(Issue(
            IssueKind.QTY_MISMATCH, Severity.CLARIFY,
            f"{accounted} units accounted for, but {order.ordered_qty} were ordered",
            {"ordered": order.ordered_qty, "delivered": p.delivered_qty, "damaged": p.damaged_qty, "returned": p.returned_qty},
        ))
    elif lines:
        for line in lines:
            line_total = line.delivered_qty + line.damaged_qty + line.returned_qty
            if line_total != line.ordered_qty:
                issues.append(Issue(
                    IssueKind.QTY_MISMATCH, Severity.CLARIFY,
                    f"{line.sku}: {line_total} accounted for, but {line.ordered_qty} were ordered",
                    {"sku": line.sku, "ordered": line.ordered_qty, "accounted": line_total},
                ))

    if collected > due:
        issues.append(Issue(
            IssueKind.OVERPAYMENT, Severity.CLARIFY,
            f"Collected {format_inr(collected)} but only {format_inr(due)} is due",
            {"due_paise": due, "collected_paise": collected},
        ))

    if p.confidence < t.low_confidence:
        conf = {"confidence": round(p.confidence, 2), "threshold": t.low_confidence}
        if unclear_before:
            issues.append(Issue(
                IssueKind.LOW_CONFIDENCE, Severity.APPROVAL,
                f"Audio still unclear after the driver repeated it (confidence {p.confidence:.2f}, below {t.low_confidence})",
                conf | {"attempt": 2},
            ))
        else:
            issues.append(Issue(
                IssueKind.LOW_CONFIDENCE, Severity.CLARIFY,
                "Not sure I understood correctly – please repeat",
                conf | {"attempt": 1},
            ))

    # R9 – short payment needs a human decision. X5 – flag it if the shop goes over its credit limit.
    if short > 0:
        details: dict[str, Any] = {"due_paise": due, "collected_paise": collected, "short_paise": short}
        message = f"Short by {format_inr(short)} (due {format_inr(due)}, collected {format_inr(collected)})"
        if customer is not None:
            after = customer.outstanding_paise + short
            over = customer.credit_limit_paise > 0 and after > customer.credit_limit_paise
            details |= {"outstanding_before_paise": customer.outstanding_paise, "outstanding_after_paise": after,
                        "credit_limit_paise": customer.credit_limit_paise, "exceeds_credit_limit": over}
            if over:
                message += f" – takes the shop to {format_inr(after)}, above its {format_inr(customer.credit_limit_paise)} credit limit"
        issues.append(Issue(IssueKind.SHORT_PAYMENT, Severity.APPROVAL, message, details))

    # X4 – damage above the threshold (₹5,000) needs approval.
    if damage_value > t.high_value_damage_paise:
        issues.append(Issue(
            IssueKind.HIGH_VALUE_DAMAGE, Severity.APPROVAL,
            f"Damage worth {format_inr(damage_value)} is above {format_inr(t.high_value_damage_paise)}",
            {"damaged_qty": p.damaged_qty, "damage_value_paise": damage_value},
        ))

    # R10 – duplicates.
    if dup.order_already_closed:
        issues.append(Issue(
            IssueKind.DUPLICATE_ORDER, Severity.APPROVAL,
            "This order was already closed",
            {"reason": "order_already_closed"},
        ))
    elif dup.same_customer_amount_today:
        issues.append(Issue(
            IssueKind.DUPLICATE_ORDER, Severity.APPROVAL,
            "Same customer and amount already closed today: " + ", ".join(dup.same_customer_amount_today),
            {"reason": "same_customer_amount_today", "orders": dup.same_customer_amount_today},
        ))

    return Assessment(due_paise=due, short_paise=short, damage_value_paise=damage_value, issues=issues)
