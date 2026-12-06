import pytest

from app.core.errors import ConflictError
from app.domain.state_machine import check_approval_transition, check_delivery_transition


@pytest.mark.parametrize(("a", "b"), [
    ("pending_confirmation", "committed"),
    ("pending_approval", "pending_confirmation"),
    ("committed", "undone"),
    ("needs_clarification", "pending_confirmation"),
])
def test_legal_delivery_transitions(a, b):
    check_delivery_transition(a, b)


@pytest.mark.parametrize(("a", "b"), [
    ("pending_approval", "committed"),   # money can't move before a human approves
    ("needs_clarification", "committed"),  # or before the driver confirms
    ("undone", "committed"),
    ("cancelled", "pending_confirmation"),
    ("committed", "cancelled"),          # committed work is reversed only through undo
])
def test_illegal_delivery_transitions(a, b):
    with pytest.raises(ConflictError) as e:
        check_delivery_transition(a, b)
    assert e.value.code == "ILLEGAL_DELIVERY_TRANSITION"


def test_approval_decided_once():
    check_approval_transition("pending", "approved")
    with pytest.raises(ConflictError):
        check_approval_transition("approved", "rejected")
