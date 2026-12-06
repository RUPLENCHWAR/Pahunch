"""Unit tests for the pure business rules – the heart of R4, R9, R10 and X4."""

import pytest

from app.domain.rules import (
    DuplicateFacts,
    IssueKind,
    OrderFacts,
    ProposalFacts,
    Severity,
    Thresholds,
    assess,
    balance_for_upi,
)

T = Thresholds(high_value_damage_paise=5_000_00, low_confidence=0.7)
# 40 cartons of atta at ₹500 = ₹20,000 invoice.
ATTA = OrderFacts(ordered_qty=40, unit_price_paise=500_00, invoice_paise=20_000_00)
NO_DUP = DuplicateFacts()


def kinds(a):
    return {i.kind for i in a.issues}


def test_clean_delivery_has_no_issues():
    a = assess(ATTA, ProposalFacts(delivered_qty=40, cash_paise=20_000_00), NO_DUP, T)
    assert a.issues == [] and a.due_paise == 20_000_00 and a.short_paise == 0


def test_hero_scenario_38_delivered_2_damaged_cash_plus_upi_balance():
    """'40… nahi 38, do damage, ₹12,000 cash, baaki UPI' – no human needed."""
    upi = balance_for_upi(ATTA, delivered_qty=38, cash_paise=12_000_00)
    assert upi == 7_000_00
    a = assess(ATTA, ProposalFacts(delivered_qty=38, damaged_qty=2, cash_paise=12_000_00, upi_paise=upi), NO_DUP, T)
    assert a.issues == []
    assert a.due_paise == 19_000_00
    assert a.damage_value_paise == 1_000_00


def test_short_payment_needs_approval():
    a = assess(ATTA, ProposalFacts(delivered_qty=40, cash_paise=15_000_00), NO_DUP, T)
    assert kinds(a) == {IssueKind.SHORT_PAYMENT}
    assert a.needs_approval and not a.needs_clarification
    assert a.short_paise == 5_000_00


def test_quantity_mismatch_asks_driver_first():
    a = assess(ATTA, ProposalFacts(delivered_qty=38, cash_paise=19_000_00), NO_DUP, T)
    assert kinds(a) == {IssueKind.QTY_MISMATCH}
    assert a.needs_clarification and not a.needs_approval


def test_returned_units_balance_the_quantity():
    a = assess(ATTA, ProposalFacts(delivered_qty=36, returned_qty=4, cash_paise=18_000_00), NO_DUP, T)
    assert a.issues == []


def test_overpayment_is_clarified():
    a = assess(ATTA, ProposalFacts(delivered_qty=40, cash_paise=21_000_00), NO_DUP, T)
    assert kinds(a) == {IssueKind.OVERPAYMENT}


def test_damage_at_exactly_threshold_is_fine_above_needs_approval():
    oil = OrderFacts(ordered_qty=10, unit_price_paise=1_000_00, invoice_paise=10_000_00)
    at = assess(oil, ProposalFacts(delivered_qty=5, damaged_qty=5, cash_paise=5_000_00), NO_DUP, T)
    above = assess(oil, ProposalFacts(delivered_qty=4, damaged_qty=6, cash_paise=4_000_00), NO_DUP, T)
    assert IssueKind.HIGH_VALUE_DAMAGE not in kinds(at)
    assert kinds(above) == {IssueKind.HIGH_VALUE_DAMAGE}


def test_low_confidence_asks_to_repeat():
    a = assess(ATTA, ProposalFacts(delivered_qty=40, cash_paise=20_000_00, confidence=0.55), NO_DUP, T)
    issue = a.issues[0]
    assert issue.kind is IssueKind.LOW_CONFIDENCE and issue.severity is Severity.CLARIFY


def test_duplicate_when_order_already_closed():
    a = assess(ATTA, ProposalFacts(delivered_qty=40, cash_paise=20_000_00), DuplicateFacts(order_already_closed=True), T)
    assert kinds(a) == {IssueKind.DUPLICATE_ORDER}
    assert a.approval_issues[0].details["reason"] == "order_already_closed"


def test_duplicate_when_same_customer_and_amount_today():
    dup = DuplicateFacts(same_customer_amount_today=["ORD-1040"])
    a = assess(ATTA, ProposalFacts(delivered_qty=40, cash_paise=20_000_00), dup, T)
    assert "ORD-1040" in a.issues[0].message


def test_several_issues_are_all_reported():
    oil = OrderFacts(ordered_qty=10, unit_price_paise=1_000_00, invoice_paise=10_000_00)
    a = assess(oil, ProposalFacts(delivered_qty=4, damaged_qty=6, cash_paise=1_000_00), DuplicateFacts(order_already_closed=True), T)
    assert kinds(a) == {IssueKind.SHORT_PAYMENT, IssueKind.HIGH_VALUE_DAMAGE, IssueKind.DUPLICATE_ORDER}


def test_negative_values_are_rejected():
    with pytest.raises(ValueError):
        assess(ATTA, ProposalFacts(delivered_qty=-1), NO_DUP, T)
