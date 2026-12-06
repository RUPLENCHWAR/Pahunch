"""Interfaces for external company systems. The business logic only talks to these.

Default implementations are sandbox mocks (providers/sandbox.py). A real UPI gateway's
test mode or a real TMS can be added as another implementation without touching services.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from sqlalchemy.ext.asyncio import AsyncSession


@dataclass(frozen=True)
class PaymentLink:
    ref: str
    short_url: str
    amount_paise: int
    status: str
    expires_at: datetime


class UpiProvider(Protocol):
    name: str

    async def create_link(self, session: AsyncSession, *, amount_paise: int, payer_name: str,
                          description: str, idempotency_key: str) -> PaymentLink: ...

    async def cancel_link(self, session: AsyncSession, ref: str) -> str: ...


class TmsProvider(Protocol):
    name: str

    async def record_pod(self, session: AsyncSession, *, order_code: str, payload: dict[str, Any],
                         idempotency_key: str) -> str: ...

    async def void_pod(self, session: AsyncSession, ref: str) -> None: ...


class ClaimsProvider(Protocol):
    name: str

    async def open_claim(self, session: AsyncSession, *, payload: dict[str, Any], idempotency_key: str) -> str: ...

    async def withdraw_claim(self, session: AsyncSession, ref: str) -> None: ...
