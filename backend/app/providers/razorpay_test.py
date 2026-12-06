"""Razorpay **test mode** UPI payment links – a real payment-gateway sandbox that can never charge anyone.

Safety: only `rzp_test_…` keys are accepted; a live key (`rzp_live_…`) is refused at start-up, so this adapter cannot
move real money. Payments are made on Razorpay's test checkout (e.g. UPI id `success@razorpay`). Status comes back by
webhook (`payment_link.paid`, HMAC-SHA256 signature checked) or by asking Razorpay (`sync`).

The demo default stays the built-in mock (`PAHUNCH_UPI_PROVIDER=sandbox`); this adapter is switched on with
`PAHUNCH_UPI_PROVIDER=razorpay_test` plus the three test credentials in the environment (never in code).
"""

import hashlib
import hmac
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.core.errors import AppError, ConflictError
from app.providers.base import PaymentLink

API = "https://api.razorpay.com/v1"


class RazorpayConfigError(RuntimeError):
    pass


class RazorpayTestUpi:
    name = "razorpay-test"

    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        key, secret = settings.razorpay_key_id or "", settings.razorpay_key_secret or ""
        if not key.startswith("rzp_test_"):
            raise RazorpayConfigError("Only Razorpay TEST keys (rzp_test_…) are allowed – live keys are refused so nothing can be charged")
        if not secret:
            raise RazorpayConfigError("PAHUNCH_RAZORPAY_KEY_SECRET is missing")
        self._auth = (key, secret)
        self._webhook_secret = settings.razorpay_webhook_secret or ""
        self._transport = transport

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(base_url=API, auth=self._auth, timeout=10, transport=self._transport)

    async def create_link(self, session: AsyncSession, *, amount_paise: int, payer_name: str,
                          description: str, idempotency_key: str) -> PaymentLink:
        if amount_paise <= 0:
            raise ConflictError("UPI link amount must be positive", code="UPI_INVALID_AMOUNT")
        body = {"amount": amount_paise, "currency": "INR", "accept_partial": False, "description": description[:255],
                "customer": {"name": payer_name[:100]}, "reference_id": idempotency_key[-40:],
                "notify": {"sms": False, "email": False}, "reminder_enable": False,
                "expire_by": int((datetime.now(UTC) + timedelta(hours=24)).timestamp())}
        async with self._client() as c:
            r = await c.post("/payment_links", json=body)
        data = self._ok(r)
        return PaymentLink(ref=data["id"], short_url=data["short_url"], amount_paise=int(data["amount"]),
                           status=data.get("status", "created"),
                           expires_at=datetime.fromtimestamp(int(data.get("expire_by") or body["expire_by"]), UTC))

    async def cancel_link(self, session: AsyncSession, ref: str) -> str:
        async with self._client() as c:
            status = self._ok(await c.get(f"/payment_links/{ref}")).get("status")
            if status == "paid":
                return "paid"   # money already received – never cancelled, the dispatcher refunds instead
            if status in ("cancelled", "expired"):
                return "cancelled"
            self._ok(await c.post(f"/payment_links/{ref}/cancel"))
        return "cancelled"

    async def fetch_status(self, ref: str) -> str:
        async with self._client() as c:
            return str(self._ok(await c.get(f"/payment_links/{ref}")).get("status"))

    async def mark_paid(self, session: AsyncSession, ref: str) -> None:
        """Called after Razorpay confirmed the payment (webhook or sync) – nothing to do on the gateway side."""
        return None

    def verify_webhook(self, raw_body: bytes, signature: str) -> bool:
        if not self._webhook_secret or not signature:
            return False
        expected = hmac.new(self._webhook_secret.encode(), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature)

    @staticmethod
    def _ok(r: httpx.Response) -> dict[str, Any]:
        if r.status_code >= 400:
            try:
                msg = r.json().get("error", {}).get("description", r.text)
            except ValueError:
                msg = r.text
            raise AppError(f"Razorpay test mode: {msg}"[:300], code="UPI_PROVIDER_ERROR", status_code=502)
        return r.json()
