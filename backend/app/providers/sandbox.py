"""Sandbox (mock) implementations of the external systems – clearly labelled, never real money.

They behave like real providers where it matters for the demo: idempotent creates,
their own reference numbers, status changes, and a webhook-style payment callback.
They share the caller's DB session, so a sandbox call commits or rolls back together with
our own records. A real provider would instead be called through an outbox (Phase 7 note).
"""

import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError
from app.data.models import SandboxClaim, SandboxTmsPod, SandboxUpiPayment
from app.providers.base import PaymentLink

LINK_TTL = timedelta(hours=24)


def _ref(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


class SandboxUpi:
    name = "sandbox-upi"

    async def create_link(self, session: AsyncSession, *, amount_paise: int, payer_name: str,
                          description: str, idempotency_key: str) -> PaymentLink:
        if amount_paise <= 0:
            raise ConflictError("UPI link amount must be positive", code="UPI_INVALID_AMOUNT")
        existing = (await session.execute(
            select(SandboxUpiPayment).where(SandboxUpiPayment.merchant_idempotency_key == idempotency_key)
        )).scalar_one_or_none()
        p = existing or SandboxUpiPayment(
            ref=_ref("plink"), merchant_idempotency_key=idempotency_key,
            amount_paise=amount_paise, payer_name=payer_name, status="created",
        )
        if existing is None:
            session.add(p)
            await session.flush()
        created = p.created_at or datetime.now(UTC)
        return PaymentLink(ref=p.ref, short_url=f"https://sandbox.pahunch.dev/pay/{p.ref}",
                           amount_paise=p.amount_paise, status=p.status, expires_at=created + LINK_TTL)

    async def cancel_link(self, session: AsyncSession, ref: str) -> str:
        p = await session.get(SandboxUpiPayment, ref)
        if p is None:
            raise NotFoundError("Payment link not found", code="UPI_LINK_NOT_FOUND")
        if p.status == "paid":
            return "paid"  # money already received – cannot be cancelled, caller must refund
        p.status = "cancelled"
        return "cancelled"

    async def mark_paid(self, session: AsyncSession, ref: str) -> SandboxUpiPayment:
        """Demo control: simulate the customer paying. Real gateways send a webhook instead."""
        p = await session.get(SandboxUpiPayment, ref)
        if p is None:
            raise NotFoundError("Payment link not found", code="UPI_LINK_NOT_FOUND")
        if p.status not in ("created", "sent"):
            raise ConflictError(f"Link is {p.status}, cannot be paid", code="UPI_LINK_NOT_PAYABLE")
        p.status = "paid"
        return p


class SandboxTms:
    name = "sandbox-tms"

    async def record_pod(self, session: AsyncSession, *, order_code: str, payload: dict[str, Any],
                         idempotency_key: str) -> str:
        existing = (await session.execute(
            select(SandboxTmsPod).where(SandboxTmsPod.idempotency_key == idempotency_key)
        )).scalar_one_or_none()
        if existing:
            return existing.ref
        pod = SandboxTmsPod(ref=_ref("pod"), order_code=order_code, idempotency_key=idempotency_key,
                            payload=payload, status="recorded")
        session.add(pod)
        await session.flush()
        return pod.ref

    async def void_pod(self, session: AsyncSession, ref: str) -> None:
        pod = await session.get(SandboxTmsPod, ref)
        if pod:
            pod.status = "voided"


class SandboxClaims:
    name = "sandbox-claims"

    async def open_claim(self, session: AsyncSession, *, payload: dict[str, Any], idempotency_key: str) -> str:
        existing = (await session.execute(
            select(SandboxClaim).where(SandboxClaim.idempotency_key == idempotency_key)
        )).scalar_one_or_none()
        if existing:
            return existing.ref
        c = SandboxClaim(ref=_ref("clm"), idempotency_key=idempotency_key, payload=payload, status="open")
        session.add(c)
        await session.flush()
        return c.ref

    async def withdraw_claim(self, session: AsyncSession, ref: str) -> None:
        c = await session.get(SandboxClaim, ref)
        if c:
            c.status = "withdrawn"


upi = SandboxUpi()
tms = SandboxTms()
claims = SandboxClaims()
