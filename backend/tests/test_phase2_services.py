"""Phase 2 – integration tests for the six services over HTTP (real PostgreSQL)."""

import asyncio
import io
import uuid

import pytest
from PIL import Image
from sqlalchemy import select

from app.data.db import dispose_engine, get_sessionmaker
from app.data.models import Customer, Driver, Invoice, Order, OrderLine, Product
from tests.test_api import demo, h  # noqa: F401  (fixtures)


def _run(coro):
    async def wrapper():
        await dispose_engine()
        try:
            return await coro()
        finally:
            await dispose_engine()
    return asyncio.run(wrapper())


def png_bytes(size=(64, 48), color=(200, 60, 40)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def propose(client, demo, code, **body):
    payload = {"driver_id": demo["ravi"], "order_id": demo["orders"][code], **body}
    r = client.post("/api/v1/deliveries/propose", json=payload, headers=h())
    assert r.status_code == 200, r.text
    return r.json()


# ---------------------------------------------------------------- delivery service
def test_get_order_and_invoice(client, demo):
    oid = demo["orders"]["ORD-1042"]
    order = client.get(f"/api/v1/orders/{oid}").json()
    assert (order["code"], order["customer_name"], order["ordered_qty"]) == ("ORD-1042", "Sharma Traders", 40)
    inv = client.get(f"/api/v1/orders/{oid}/invoice").json()
    assert (inv["number"], inv["amount_paise"], inv["status"]) == ("INV-1042", 2_000_000, "open")


def test_validate_is_a_dry_run(client, demo):
    body = {"driver_id": demo["ravi"], "order_id": demo["orders"]["ORD-1044"], "delivered_qty": 15, "cash_paise": 2_000_000}
    r = client.post("/api/v1/deliveries/validate", json=body).json()
    assert r["outcome"] == "pending_approval" and r["short_paise"] == 250_000
    assert [i["kind"] for i in r["issues"]] == ["short_payment"]
    assert client.get("/api/v1/deliveries").json() == []  # nothing saved
    assert client.get("/api/v1/approvals").json() == []


def test_delivery_items_are_recorded_per_line(client, demo):
    d = propose(client, demo, "ORD-1042", delivered_qty=38, damaged_qty=2, cash_paise=1_200_000, upi_for_balance=True)
    assert d["items"] == [{"sku": "ATTA10", "ordered_qty": 40, "delivered_qty": 38, "damaged_qty": 2, "returned_qty": 0, "unit_price_paise": 50_000}]


@pytest.fixture
def multi_line_order(demo):
    """Adds a two-product order (20 atta + 5 oil tins) to Ravi's route."""
    async def make():
        async with get_sessionmaker()() as s:
            ravi = (await s.execute(select(Driver).where(Driver.code == "D-101"))).scalar_one()
            gupta = (await s.execute(select(Customer).where(Customer.name == "Gupta Stores"))).scalar_one()
            ref = (await s.execute(select(Order).where(Order.code == "ORD-1041"))).unique().scalar_one()
            o = Order(code="ORD-1046", distributor_id=ref.distributor_id, customer_id=gupta.id, driver_id=ravi.id,
                      route_date=ref.route_date, stop_seq=6)
            s.add(o)
            await s.flush()
            atta, oil = await s.get(Product, "ATTA10"), await s.get(Product, "OIL15")
            s.add_all([OrderLine(order_id=o.id, sku="ATTA10", qty=20, unit_price_paise=atta.unit_price_paise),
                       OrderLine(order_id=o.id, sku="OIL15", qty=5, unit_price_paise=oil.unit_price_paise)])
            s.add(Invoice(order_id=o.id, number="INV-1046", amount_paise=20 * 50_000 + 5 * 200_000))
            await s.commit()
            return str(o.id)
    demo["orders"]["ORD-1046"] = _run(make)
    return demo


def test_multi_product_orders_need_items_and_price_each_line(client, multi_line_order):
    demo = multi_line_order
    base = {"driver_id": demo["ravi"], "order_id": demo["orders"]["ORD-1046"], "delivered_qty": 25, "cash_paise": 2_000_000}
    r = client.post("/api/v1/deliveries/propose", json=base, headers=h())
    assert r.status_code == 422 and r.json()["error"]["code"] == "ITEMS_REQUIRED"

    # 20 atta delivered, 4 oil delivered + 1 oil damaged → due = 20×500 + 4×2,000 = ₹18,000; damage = ₹2,000
    items = [{"sku": "ATTA10", "delivered_qty": 20}, {"sku": "OIL15", "delivered_qty": 4, "damaged_qty": 1}]
    d = client.post("/api/v1/deliveries/propose", json={**base, "cash_paise": 1_800_000, "items": items}, headers=h()).json()
    assert (d["due_paise"], d["damage_value_paise"], d["status"]) == (1_800_000, 200_000, "pending_confirmation")
    assert (d["delivered_qty"], d["damaged_qty"]) == (24, 1)


@pytest.mark.parametrize(("items", "code"), [
    ([{"sku": "SUGAR50", "delivered_qty": 1}], "ITEM_NOT_ON_ORDER"),
    ([{"sku": "OIL15", "delivered_qty": 6}], "ITEM_QTY_EXCEEDS_ORDER"),
    ([{"sku": "OIL15", "delivered_qty": 1}, {"sku": "OIL15", "delivered_qty": 1}], "DUPLICATE_ITEM"),
])
def test_bad_items_are_refused(client, multi_line_order, items, code):
    demo = multi_line_order
    body = {"driver_id": demo["ravi"], "order_id": demo["orders"]["ORD-1046"], "delivered_qty": 0, "items": items}
    r = client.post("/api/v1/deliveries/propose", json=body, headers=h())
    assert r.status_code == 422 and r.json()["error"]["code"] == code


# ---------------------------------------------------------------- payments, ledger, undo records
def test_payments_and_undo_transaction_are_recorded(client, demo):
    d = propose(client, demo, "ORD-1042", delivered_qty=38, damaged_qty=2, cash_paise=1_200_000, upi_for_balance=True)
    c = client.post(f"/api/v1/deliveries/{d['id']}/confirm", headers=h()).json()
    methods = {p["method"]: p for p in c["payments"]}
    assert methods["cash"]["status"] == "received" and methods["cash"]["amount_paise"] == 1_200_000
    assert methods["upi"]["status"] == "link_sent" and methods["upi"]["provider_ref"].startswith("plink_")
    status = client.get(f"/api/v1/payments/by-reference/{methods['upi']['provider_ref']}").json()
    assert status["status"] == "link_sent"

    u = client.post(f"/api/v1/deliveries/{d['id']}/undo", headers=h()).json()
    assert {p["method"]: p["status"] for p in u["payments"]} == {"cash": "reversed", "upi": "cancelled"}
    undo = client.get(f"/api/v1/deliveries/{d['id']}/undo-transactions").json()
    assert len(undo) == 1 and undo[0]["status"] == "completed"
    assert len(undo[0]["reversed_ledger_ids"]) == 2 and len(undo[0]["cancelled_payment_ids"]) == 2
    assert len(undo[0]["withdrawn_claim_ids"]) == 1 and undo[0]["voided_pod_ref"].startswith("pod_")
    kinds = sorted(e["kind"] for e in client.get("/api/v1/ledger", params={"delivery_id": d["id"]}).json())
    assert kinds == ["cash_collected", "reversal", "reversal", "upi_requested"]


def test_refused_undo_is_recorded_too(client, demo):
    d = propose(client, demo, "ORD-1042", delivered_qty=40, cash_paise=500_000, upi_for_balance=True)
    c = client.post(f"/api/v1/deliveries/{d['id']}/confirm", headers=h()).json()
    client.post(f"/sandbox/upi/payment-links/{c['upi_link']['provider_ref']}/simulate-payment")
    r = client.post(f"/api/v1/deliveries/{d['id']}/undo", headers=h())
    assert r.status_code == 409 and r.json()["error"]["code"] == "UNDO_BLOCKED_UPI_PAID"
    undo = client.get(f"/api/v1/deliveries/{d['id']}/undo-transactions").json()
    assert [u["status"] for u in undo] == ["refused"]
    assert client.get("/api/v1/timeline").json()[0]["action"] == "delivery.undo_refused"
    assert client.get("/api/v1/audit/verify").json()["ok"] is True


def test_customer_balance_includes_pending_upi(client, demo):
    d = propose(client, demo, "ORD-1042", delivered_qty=40, cash_paise=1_200_000, upi_for_balance=True)
    client.post(f"/api/v1/deliveries/{d['id']}/confirm", headers=h())
    order = client.get(f"/api/v1/orders/{demo['orders']['ORD-1042']}").json()
    bal = client.get(f"/api/v1/customers/{order['customer_id']}/balance").json()
    # Sharma opens at ₹4,500 outstanding; ₹8,000 UPI is still pending.
    assert (bal["outstanding_paise"], bal["upi_pending_paise"], bal["total_exposure_paise"]) == (450_000, 800_000, 1_250_000)
    assert bal["available_credit_paise"] == 5_000_000 - 1_250_000 and bal["over_limit"] is False


def test_close_day_creates_one_frozen_record(client, demo):
    d = propose(client, demo, "ORD-1042", delivered_qty=40, cash_paise=1_200_000, upi_for_balance=True)
    client.post(f"/api/v1/deliveries/{d['id']}/confirm", headers=h())
    body = {"driver_id": demo["ravi"]}
    first = client.post("/api/v1/reconciliation/close-day", json=body, headers=h()).json()
    again = client.post("/api/v1/reconciliation/close-day", json=body, headers=h()).json()
    assert first["id"] == again["id"] and first["status"] == "upi_pending"
    assert (first["expected_paise"], first["cash_paise"], first["upi_pending_paise"]) == (2_000_000, 1_200_000, 800_000)
    assert len(client.get("/api/v1/reconciliation/records").json()) == 1


# ---------------------------------------------------------------- agent sessions (pause / resume)
def test_agent_session_suspends_and_resumes_with_the_approval(client, demo):
    s = client.post("/api/v1/agent/sessions", json={"driver_id": demo["ravi"], "language": "hinglish", "channel": "demo"}, headers=h()).json()
    assert s["status"] == "active"
    d = propose(client, demo, "ORD-1044", delivered_qty=15, cash_paise=2_000_000, session_id=s["id"])
    assert client.get(f"/api/v1/agent/sessions/{s['id']}").json()["status"] == "suspended"

    client.post(f"/api/v1/approvals/{d['approvals'][0]['id']}/decision", json={"decision": "approve"}, headers=h())
    s2 = client.get(f"/api/v1/agent/sessions/{s['id']}").json()
    assert s2["status"] == "active"
    client.post(f"/api/v1/deliveries/{d['id']}/confirm", headers=h())
    actions = [a["action"] for a in client.get(f"/api/v1/agent/sessions/{s['id']}").json()["actions"]]
    assert actions == ["propose_delivery", "paused", "resumed", "confirm_delivery"]
    assert all(a["duration_ms"] is not None for a in client.get(f"/api/v1/agent/sessions/{s['id']}").json()["actions"]
               if a["action"].endswith("_delivery"))
    timeline = [e["action"] for e in client.get("/api/v1/timeline").json()]
    assert "agent.paused" in timeline and "agent.resumed" in timeline


def test_session_must_belong_to_the_driver_and_be_open(client, demo):
    drivers = client.get("/api/v1/drivers").json()
    other = next(d for d in drivers if d["code"] == "D-102")
    s = client.post("/api/v1/agent/sessions", json={"driver_id": other["id"], "language": "hi-IN"}, headers=h()).json()
    body = {"driver_id": demo["ravi"], "order_id": demo["orders"]["ORD-1041"], "delivered_qty": 20, "cash_paise": 1_000_000, "session_id": s["id"]}
    r = client.post("/api/v1/deliveries/propose", json=body, headers=h())
    assert r.status_code == 403 and r.json()["error"]["code"] == "SESSION_NOT_YOURS"

    mine = client.post("/api/v1/agent/sessions", json={"driver_id": demo["ravi"], "language": "hinglish"}, headers=h()).json()
    client.post(f"/api/v1/agent/sessions/{mine['id']}/end", headers=h())
    r = client.post("/api/v1/deliveries/propose", json={**body, "session_id": mine["id"]}, headers=h())
    assert r.status_code == 409 and r.json()["error"]["code"] == "SESSION_ENDED"


def test_session_language_must_be_one_of_the_five(client, demo):
    r = client.post("/api/v1/agent/sessions", json={"driver_id": demo["ravi"], "language": "ta-IN"}, headers=h())
    assert r.status_code == 422


# ---------------------------------------------------------------- claims service (photos)
@pytest.fixture
def claim_id(client, demo):
    d = propose(client, demo, "ORD-1042", delivered_qty=38, damaged_qty=2, cash_paise=1_200_000, upi_for_balance=True)
    return client.post(f"/api/v1/deliveries/{d['id']}/confirm", headers=h()).json()["claim"]["id"]


def test_photo_upload_and_download(client, claim_id, tmp_path, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "photo_dir", str(tmp_path))
    data = png_bytes()
    r = client.post(f"/api/v1/claims/{claim_id}/photo", files={"photo": ("box.png", data, "image/png")})
    assert r.status_code == 200, r.text
    assert r.json()["has_photo"] is True and len(r.json()["photo_sha256"]) == 64
    again = client.post(f"/api/v1/claims/{claim_id}/photo", files={"photo": ("box.png", data, "image/png")}).json()
    assert again["photo_uploaded_at"] == r.json()["photo_uploaded_at"]  # same photo → no-op
    got = client.get(f"/api/v1/claims/{claim_id}/photo")
    assert got.status_code == 200 and got.content == data and got.headers["content-type"] == "image/png"
    detail = client.get(f"/api/v1/claims/{claim_id}").json()
    assert detail["order_code"] == "ORD-1042" and detail["status"] == "submitted"
    assert any(e["action"] == "claim.photo_uploaded" for e in client.get("/api/v1/timeline").json())


@pytest.mark.parametrize(("name", "data", "ctype", "status", "code"), [
    ("x.gif", b"GIF89a....", "image/gif", 415, "PHOTO_TYPE_NOT_ALLOWED"),
    ("x.png", b"not really a png", "image/png", 422, "PHOTO_CONTENT_MISMATCH"),
    ("x.png", b"", "image/png", 422, "PHOTO_EMPTY"),
])
def test_bad_photos_are_refused(client, claim_id, name, data, ctype, status, code):
    r = client.post(f"/api/v1/claims/{claim_id}/photo", files={"photo": (name, data, ctype)})
    assert r.status_code == status and r.json()["error"]["code"] == code


def test_oversized_photo_is_refused(client, claim_id, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "max_photo_bytes", 100)
    r = client.post(f"/api/v1/claims/{claim_id}/photo", files={"photo": ("big.png", png_bytes((200, 200)), "image/png")})
    assert r.status_code == 413 and r.json()["error"]["code"] == "PHOTO_TOO_LARGE"


def test_missing_claim_uses_the_error_envelope(client, demo):
    r = client.get(f"/api/v1/claims/{uuid.uuid4()}")
    assert r.status_code == 404 and r.json()["error"]["code"] == "CLAIM_NOT_FOUND"


# ---------------------------------------------------------------- policy service
@pytest.mark.parametrize(("question", "language"), [
    ("Cheque le sakta hoon?", "hinglish"),
    ("क्या मैं चेक ले सकता हूँ?", "hi-IN"),
    ("Can I accept a cheque?", "en-IN"),
    ("धनादेश घेऊ शकतो का?", "mr-IN"),
    ("શું હું ચેક લઈ શકું?", "gu-IN"),
])
def test_cheque_question_in_all_five_languages(client, demo, question, language):
    r = client.post("/api/v1/policies/ask", json={"question": question, "language": language}).json()
    top = r["matches"][0]
    assert top["code"] == "PAY-CHEQUE-01"
    assert top["citation"] == "Cash and Payment Handling SOP v3.2, §4.1"
    assert "50,000" in top["answer"]


def test_every_policy_has_a_summary_in_exactly_the_five_languages(client, demo):
    for p in client.get("/api/v1/policies").json():
        assert set(p["summaries"]) == {"hinglish", "hi-IN", "en-IN", "mr-IN", "gu-IN"}, p["code"]


def test_unrelated_question_matches_nothing(client, demo):
    assert client.post("/api/v1/policies/ask", json={"question": "What's the weather?"}).json()["matches"] == []


def test_policy_check_evaluates_conditions(client, demo):
    route = client.get(f"/api/v1/drivers/{demo['ravi']}/route").json()
    cust = {s["customer_name"]: s["customer_id"] for s in route["stops"]}
    ok = client.post("/api/v1/policies/PAY-CHEQUE-01/check", json={"customer_id": cust["Patel Kirana"], "amount_paise": 3_000_000}).json()
    assert ok["allowed"] is True
    not_eligible = client.post("/api/v1/policies/PAY-CHEQUE-01/check", json={"customer_id": cust["Sharma Traders"], "amount_paise": 3_000_000}).json()
    assert not_eligible["allowed"] is False
    too_big = client.post("/api/v1/policies/PAY-CHEQUE-01/check", json={"customer_id": cust["Patel Kirana"], "amount_paise": 6_000_000}).json()
    assert too_big["allowed"] is False
    damage = client.post("/api/v1/policies/DMG-CLAIM-01/check", json={"amount_paise": 600_000}).json()
    assert damage["requires_approval"] is True
    assert client.get("/api/v1/policies/NOPE-01").json()["error"]["code"] == "POLICY_NOT_FOUND"


# ---------------------------------------------------------------- API documentation
def test_openapi_documents_every_service(client):
    spec = client.get("/openapi.json").json()
    tags = {t for path in spec["paths"].values() for op in path.values() for t in op.get("tags", [])}
    for t in ("delivery service", "ledger service", "upi service", "claims service", "approval service", "policy service", "agent"):
        assert t in tags
    propose_op = spec["paths"]["/api/v1/deliveries/propose"]["post"]
    assert "409" in propose_op["responses"] and any(p["name"] == "Idempotency-Key" for p in propose_op["parameters"])
    assert client.get("/docs").status_code == 200
