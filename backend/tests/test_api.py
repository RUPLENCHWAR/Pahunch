"""HTTP-level tests: contracts, idempotency headers, approvals, reconciliation and the live feed."""

import asyncio
import uuid

import pytest
from sqlalchemy import select

from app.data.db import dispose_engine, get_sessionmaker
from app.data.models import Driver, Order
from app.data.seed import reset_demo_data


def _run(coro):
    async def wrapper():
        await dispose_engine()
        try:
            return await coro()
        finally:
            await dispose_engine()
    return asyncio.run(wrapper())


@pytest.fixture
def demo():
    async def load():
        async with get_sessionmaker()() as s:
            await reset_demo_data(s)
            ravi = (await s.execute(select(Driver).where(Driver.code == "D-101"))).scalar_one()
            orders = {o.code: str(o.id) for o in (await s.execute(select(Order))).unique().scalars()}
            return {"ravi": str(ravi.id), "orders": orders}
    return _run(load)


def h() -> dict[str, str]:
    return {"Idempotency-Key": str(uuid.uuid4())}


def test_route_lists_todays_five_stops(client, demo):
    r = client.get(f"/api/v1/drivers/{demo['ravi']}/route")
    assert r.status_code == 200
    body = r.json()
    assert body["driver_name"] == "Ravi Kumar"
    assert [s["order_code"] for s in body["stops"]] == ["ORD-1041", "ORD-1042", "ORD-1043", "ORD-1044", "ORD-1045", "ORD-1051", "ORD-1052"]
    sharma = body["stops"][1]
    assert (sharma["ordered_qty"], sharma["invoice_paise"], sharma["lines"][0]["unit"]) == (40, 2_000_000, "carton")


@pytest.mark.parametrize("spoken", ["Sharma ji", "sharma traders", "शर्मा जी", "Sharma Trader", "ORD-1042"])
def test_spoken_shop_names_resolve_to_the_right_order(client, demo, spoken):
    r = client.get(f"/api/v1/drivers/{demo['ravi']}/orders/search", params={"q": spoken})
    assert r.json()[0]["order_code"] == "ORD-1042"


def test_honorific_alone_does_not_match_other_shops(client, demo):
    matches = client.get(f"/api/v1/drivers/{demo['ravi']}/orders/search", params={"q": "शर्मा जी"}).json()
    assert [m["order_code"] for m in matches] == ["ORD-1042"]


def test_unknown_shop_returns_no_match(client, demo):
    assert client.get(f"/api/v1/drivers/{demo['ravi']}/orders/search", params={"q": "Xyz Electronics"}).json() == []


def test_mutations_require_idempotency_key(client, demo):
    body = {"driver_id": demo["ravi"], "order_id": demo["orders"]["ORD-1041"], "delivered_qty": 20, "cash_paise": 1_000_000}
    r = client.post("/api/v1/deliveries/propose", json=body)
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"


def test_full_flow_over_http_with_retries(client, demo):
    body = {"driver_id": demo["ravi"], "order_id": demo["orders"]["ORD-1042"], "delivered_qty": 38, "damaged_qty": 2,
            "cash_paise": 1_200_000, "upi_for_balance": True}
    k = h()
    first = client.post("/api/v1/deliveries/propose", json=body, headers=k).json()
    retry = client.post("/api/v1/deliveries/propose", json=body, headers=k).json()
    assert first["id"] == retry["id"] and first["status"] == "pending_confirmation"
    assert first["upi_paise"] == 700_000

    ck = h()
    c1 = client.post(f"/api/v1/deliveries/{first['id']}/confirm", headers=ck)
    c2 = client.post(f"/api/v1/deliveries/{first['id']}/confirm", headers=ck)
    assert c1.status_code == c2.status_code == 200 and c1.json() == c2.json()
    assert c1.json()["status"] == "committed"

    ref = c1.json()["upi_link"]["provider_ref"]
    paid = client.post(f"/sandbox/upi/payment-links/{ref}/simulate-payment")
    assert paid.json()["status"] == "paid"

    rec = client.get("/api/v1/reconciliation").json()
    ravi = next(r for r in rec if r["driver_name"] == "Ravi Kumar")
    assert (ravi["deliveries"], ravi["due_paise"], ravi["cash_paise"]) == (1, 1_900_000, 1_200_000)
    assert (ravi["upi_requested_paise"], ravi["upi_received_paise"], ravi["upi_pending_paise"]) == (700_000, 700_000, 0)


def test_reusing_a_key_for_a_different_request_is_refused(client, demo):
    body = {"driver_id": demo["ravi"], "order_id": demo["orders"]["ORD-1041"], "delivered_qty": 20, "cash_paise": 1_000_000}
    d = client.post("/api/v1/deliveries/propose", json=body, headers=h()).json()
    k = h()
    assert client.patch(f"/api/v1/deliveries/{d['id']}", json={"cash_paise": 1_000_000}, headers=k).status_code == 200
    r = client.patch(f"/api/v1/deliveries/{d['id']}", json={"cash_paise": 900_000}, headers=k)
    assert r.status_code == 422 and r.json()["error"]["code"] == "IDEMPOTENCY_KEY_REUSED"


def test_dispatcher_approves_short_payment_over_http(client, demo):
    body = {"driver_id": demo["ravi"], "order_id": demo["orders"]["ORD-1044"], "delivered_qty": 15, "cash_paise": 2_000_000}
    d = client.post("/api/v1/deliveries/propose", json=body, headers=h()).json()
    queue = client.get("/api/v1/approvals").json()
    assert [a["kind"] for a in queue] == ["short_payment"]
    assert queue[0]["payload"]["order_code"] == "ORD-1044"

    r = client.post(f"/api/v1/approvals/{queue[0]['id']}/decision", json={"decision": "approve", "note": "ok"}, headers=h())
    assert r.json()["status"] == "approved"
    assert client.get(f"/api/v1/deliveries/{d['id']}").json()["status"] == "pending_confirmation"
    assert client.get("/api/v1/approvals").json() == []


def test_business_errors_use_the_envelope(client, demo):
    body = {"driver_id": demo["ravi"], "order_id": demo["orders"]["ORD-1041"], "delivered_qty": 20, "cash_paise": 1_000_000}
    d = client.post("/api/v1/deliveries/propose", json=body, headers=h()).json()
    r = client.post(f"/api/v1/deliveries/{d['id']}/undo", headers=h())
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "ILLEGAL_DELIVERY_TRANSITION"


def test_timeline_and_audit_verification(client, demo):
    body = {"driver_id": demo["ravi"], "order_id": demo["orders"]["ORD-1041"], "delivered_qty": 20, "cash_paise": 1_000_000}
    corr = "demo-correlation-42"
    d = client.post("/api/v1/deliveries/propose", json=body, headers={**h(), "X-Correlation-Id": corr}).json()
    client.post(f"/api/v1/deliveries/{d['id']}/confirm", headers=h())
    events = client.get("/api/v1/timeline").json()
    assert events[0]["action"] == "delivery.committed"
    proposed = next(e for e in events if e["action"] == "delivery.proposed")
    assert proposed["correlation_id"] == corr
    assert client.get("/api/v1/audit/verify").json()["ok"] is True


def test_dispatcher_websocket_streams_live_events(client, demo):
    body = {"driver_id": demo["ravi"], "order_id": demo["orders"]["ORD-1041"], "delivered_qty": 20, "cash_paise": 1_000_000}
    with client.websocket_connect("/ws/dispatcher") as ws:
        assert ws.receive_json()["type"] == "history"
        client.post("/api/v1/deliveries/propose", json=body, headers=h())
        seen = [ws.receive_json() for _ in range(9)]   # 8 workflow steps + the proposal, in one transaction
        actions = [m["event"]["action"] for m in seen if m["type"] == "event"]
        assert "delivery.proposed" in actions and "workflow.compute_balance" in actions
        msg = next(m for m in seen if m["event"]["action"] == "delivery.proposed")
        assert msg["event"]["payload"]["order_code"] == "ORD-1041"


def test_driver_list_has_five_drivers_one_per_language(client, demo):
    drivers = client.get("/api/v1/drivers").json()
    assert [d["preferred_language"] for d in drivers] == ["hinglish", "hi-IN", "mr-IN", "gu-IN", "en-IN"]
    ravi = drivers[0]
    assert (ravi["name"], ravi["vehicle_number"], ravi["vehicle_type"]) == ("Ravi Kumar", "MP 09 GH 4521", "Tata Ace (mini truck)")


def test_demo_reset_restores_the_start_of_the_day(client, demo):
    body = {"driver_id": demo["ravi"], "order_id": demo["orders"]["ORD-1041"], "delivered_qty": 20, "cash_paise": 1_000_000}
    client.post("/api/v1/deliveries/propose", json=body, headers=h())
    assert client.post("/api/v1/demo/reset").json()["ok"] is True
    assert client.get("/api/v1/deliveries").json() == []
    assert client.get("/api/v1/timeline").json() == []


def test_demo_reset_is_refused_in_the_cloud(client, demo, monkeypatch):
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "env", "cloud")
    r = client.post("/api/v1/demo/reset")
    assert r.status_code == 403 and r.json()["error"]["code"] == "DEMO_RESET_DISABLED"
