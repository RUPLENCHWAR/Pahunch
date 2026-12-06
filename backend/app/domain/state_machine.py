"""Explicit state transitions for deliveries and approvals (engineering rule 12).

Any transition not listed here is illegal and raises, so money can't move by accident.
"""

from app.core.errors import ConflictError

DELIVERY_TRANSITIONS: dict[str, set[str]] = {
    "needs_clarification": {"needs_clarification", "pending_approval", "pending_confirmation", "cancelled"},
    "pending_approval": {"pending_confirmation", "rejected", "cancelled"},
    "pending_confirmation": {"needs_clarification", "pending_approval", "pending_confirmation", "committed", "cancelled"},
    "committed": {"undone"},
    "undone": set(),
    "cancelled": set(),
    "rejected": set(),
}

APPROVAL_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"approved", "rejected", "expired"},
    "approved": set(),
    "rejected": set(),
    "expired": set(),
}


def check_delivery_transition(current: str, target: str) -> None:
    if target not in DELIVERY_TRANSITIONS.get(current, set()):
        raise ConflictError(
            f"Delivery cannot go from '{current}' to '{target}'",
            code="ILLEGAL_DELIVERY_TRANSITION",
            details={"from": current, "to": target},
        )


def check_approval_transition(current: str, target: str) -> None:
    if target not in APPROVAL_TRANSITIONS.get(current, set()):
        raise ConflictError(
            f"Approval cannot go from '{current}' to '{target}'",
            code="ILLEGAL_APPROVAL_TRANSITION",
            details={"from": current, "to": target},
        )
