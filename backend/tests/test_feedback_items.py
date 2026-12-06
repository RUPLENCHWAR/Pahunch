"""Team feedback items: camera damage check, Razorpay test-mode UPI (never chargeable), latency settings."""

import hashlib
import hmac
import json
import uuid

import httpx
import pytest
from sqlalchemy import select

from app import providers
from app.agent import vision
from app.config import Settings
from app.core.errors import ConflictError
from app.data.models import Payment
from app.providers.razorpay_test import RazorpayConfigError, RazorpayTestUpi
from app.services import claims, deliveries, payments
from app.services.schemas import ProposeDeliveryIn

pytestmark = pytest.mark.asyncio

JPEG = b"\xff\xd8\xff\xe0" + b"0" * 200


async def _hero_committed(session, ravi, orders, **kw):
    d = await deliveries.propose(session, ProposeDeliveryIn(driver_id=ravi.id, order_id=orders["ORD-1042"].id, delivered_qty=38,
                                 damaged_qty=2, cash_paise=12_000_00, upi_for_balance=True, **kw), idempotency_key=f"f-{uuid.uuid4()}")
    return await deliveries.confirm(session, d.id)


# ================================================================ camera damage check
@pytest.mark.parametrize(("verdict", "claimed", "code"), [
    (vision.DamageVerdict(is_damaged=True, damaged_units_visible=2, confidence=0.9), 2, "consistent"),
    (vision.DamageVerdict(is_damaged=True, damaged_units_visible=1, confidence=0.9), 3, "partly_consistent"),
    (vision.DamageVerdict(is_damaged=False, damaged_units_visible=0, confidence=0.9), 2, "check_manually"),
    (vision.DamageVerdict(is_damaged=True, damaged_units_visible=2, confidence=0.9, image_quality="blurry"), 2, "retake_photo"),
    (vision.DamageVerdict(is_damaged=True, damaged_units_visible=2, confidence=0.4), 2, "retake_photo"),
    (vision.DamageVerdict(is_damaged=True, damaged_units_visible=2, confidence=0.6), 2, "check_manually"),
])
async def test_recommendation_is_advice_never_a_decision(verdict, claimed, code):
    assert vision.recommendation(verdict, claimed)[0] == code


async def test_photo_upload_runs_the_check_and_stores_advice(session, ravi, orders):
    d = await _hero_committed(session, ravi, orders)
    vision.set_checker(vision.FakeDamageChecker(vision.DamageVerdict(is_damaged=True, damaged_units_visible=2, confidence=0.92,
                                                                     damage_types=["crushed"])))
    try:
        c = await claims.upload_photo(session, d.claim.id, data=JPEG, content_type="image/jpeg", actor=deliveries.Actor.driver(ravi.id))
    finally:
        vision.set_checker(None)
    a = c.ai_assessment
    assert a["recommendation"] == "consistent" and a["claimed_units"] == 2 and a["simulated"] is True
    assert c.status == "submitted"                                         # the check never approves/rejects by itself


async def test_a_failing_check_never_blocks_the_upload(session, ravi, orders):
    class Broken:
        async def check(self, image, mime):
            raise RuntimeError("vision down")

    d = await _hero_committed(session, ravi, orders)
    vision.set_checker(Broken())
    try:
        c = await claims.upload_photo(session, d.claim.id, data=JPEG, content_type="image/jpeg", actor=deliveries.Actor.driver(ravi.id))
    finally:
        vision.set_checker(None)
    assert c.has_photo and c.ai_assessment["error"] == "RuntimeError" and "manually" in c.ai_assessment["advice"]


# ================================================================ Razorpay test mode – never chargeable
def _settings(**kw) -> Settings:
    return Settings(upi_provider="razorpay_test", razorpay_key_id=kw.get("key", "rzp_test_abc"),
                    razorpay_key_secret=kw.get("secret", "s3cret"), razorpay_webhook_secret="whsec")


async def test_live_keys_are_refused_so_nothing_can_be_charged():
    with pytest.raises(RazorpayConfigError, match="TEST keys"):
        RazorpayTestUpi(_settings(key="rzp_live_xyz"))
    with pytest.raises(RazorpayConfigError):
        RazorpayTestUpi(_settings(secret=""))


class FakeRazorpay:
    """Mimics the Razorpay Payment Links API (test mode) for these tests."""

    def __init__(self) -> None:
        self.links: dict[str, dict] = {}
        self.calls: list[tuple[str, str]] = []

    def handler(self, req: httpx.Request) -> httpx.Response:
        self.calls.append((req.method, req.url.path))
        assert req.headers["authorization"].startswith("Basic ")
        if req.method == "POST" and req.url.path == "/v1/payment_links":
            body = json.loads(req.content)
            pid = f"plink_{len(self.links) + 1}"
            self.links[pid] = {"id": pid, "short_url": f"https://rzp.io/i/{pid}", "amount": body["amount"], "status": "created",
                               "expire_by": body["expire_by"]}
            return httpx.Response(200, json=self.links[pid])
        pid = req.url.path.split("/")[3]
        if req.url.path.endswith("/cancel"):
            self.links[pid]["status"] = "cancelled"
        return httpx.Response(200, json=self.links[pid])


async def test_razorpay_link_flow_create_sync_paid_and_undo_refused(session, ravi, orders):
    fake = FakeRazorpay()
    providers.set_upi(RazorpayTestUpi(_settings(), transport=httpx.MockTransport(fake.handler)))
    try:
        d = await _hero_committed(session, ravi, orders)
        assert d.upi_link.short_url.startswith("https://rzp.io/i/") and d.upi_link.amount_paise == 7_000_00
        pay = (await session.execute(select(Payment).where(Payment.method == "upi"))).scalar_one()
        assert pay.provider == "razorpay-test" and pay.status == "link_sent"
        with pytest.raises(ConflictError) as e:                             # no fake "paid" button with a real gateway
            await payments.simulate_upi_payment(session, pay.provider_ref)
        assert e.value.code == "UPI_SIMULATE_NOT_ALLOWED"
        assert (await payments.sync_from_provider(session, pay.provider_ref)).status == "link_sent"   # not paid yet
        fake.links[pay.provider_ref]["status"] = "paid"                     # customer paid on the test checkout
        assert (await payments.sync_from_provider(session, pay.provider_ref)).status == "paid"
        assert (await payments.sync_from_provider(session, pay.provider_ref)).status == "paid"       # idempotent
        with pytest.raises(ConflictError) as e:
            await deliveries.undo(session, d.id)
        assert e.value.code == "UNDO_BLOCKED_UPI_PAID"                      # a settled payment is never reversed
    finally:
        providers.set_upi(None)


async def test_razorpay_undo_cancels_an_unpaid_link(session, ravi, orders):
    fake = FakeRazorpay()
    providers.set_upi(RazorpayTestUpi(_settings(), transport=httpx.MockTransport(fake.handler)))
    try:
        d = await _hero_committed(session, ravi, orders)
        u = await deliveries.undo(session, d.id)
        assert u.status == "undone" and fake.links[d.upi_link.provider_ref]["status"] == "cancelled"
        assert ("POST", f"/v1/payment_links/{d.upi_link.provider_ref}/cancel") in fake.calls
    finally:
        providers.set_upi(None)


async def test_webhook_signature_is_checked():
    up = RazorpayTestUpi(_settings())
    body = b'{"event":"payment_link.paid"}'
    good = hmac.new(b"whsec", body, hashlib.sha256).hexdigest()
    assert up.verify_webhook(body, good) and not up.verify_webhook(body, "0" * 64) and not up.verify_webhook(body, "")


# ================================================================ latency settings reach Gemini's config
async def test_end_of_speech_settings_are_applied():
    from app.agent.gateway import build_config

    cfg = build_config(Settings(live_silence_ms=300, live_prefix_padding_ms=100), instruction="x", language="hinglish", vocab=[], handle=None)
    aad = cfg.realtime_input_config.automatic_activity_detection
    assert aad.silence_duration_ms == 300 and aad.prefix_padding_ms == 100
