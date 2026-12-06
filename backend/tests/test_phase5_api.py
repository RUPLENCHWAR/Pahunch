"""Phase 5 over HTTP and WebSockets: one-click decisions, conflict codes, and the driver's real-time channel."""

import uuid

from tests.test_api import _run, demo, h  # noqa: F401 – reuse the demo fixture and helpers

from sqlalchemy import select

from app.data.db import get_sessionmaker
from app.data.models import Dispatcher

SHORT = {"delivered_qty": 40, "cash_paise": 15_000_00}   # Sharma Traders: ₹5,000 short → approval


def _short_payment(client, demo):  # noqa: F811
    body = {"driver_id": demo["ravi"], "order_id": demo["orders"]["ORD-1042"], **SHORT}
    r = client.post("/api/v1/deliveries/propose", json=body, headers=h())
    assert r.status_code in (200, 201), r.text
    assert r.json()["status"] == "pending_approval"
    return r.json()


def test_dispatcher_approves_in_one_click_without_re_entering_anything(client, demo):  # noqa: F811
    d = _short_payment(client, demo)
    [ap] = client.get("/api/v1/approvals").json()
    ctx = ap["context"]
    assert ctx["order_code"] == "ORD-1042" and ctx["customer_name"] == "Sharma Traders" and ctx["driver_name"] == "Ravi Kumar"
    assert ctx["short_paise"] == 5_000_00 and ap["expires_at"]

    r = client.post(f"/api/v1/approvals/{ap['id']}/decision", json={"decision": "approve"}, headers=h())  # the one action
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["status"] == "approved" and out["decided_by_name"] == "Meera Joshi" and out["decided_at"]
    assert client.get(f"/api/v1/deliveries/{d['id']}").json()["status"] == "pending_confirmation"
    assert client.get(f"/api/v1/approvals/{ap['id']}").json()["decided_by_name"] == "Meera Joshi"


def test_repeated_and_conflicting_clicks_over_http(client, demo):  # noqa: F811
    _short_payment(client, demo)
    [ap] = client.get("/api/v1/approvals").json()
    url = f"/api/v1/approvals/{ap['id']}/decision"
    first = client.post(url, json={"decision": "reject", "note": "Collect the balance first"}, headers=h())
    again = client.post(url, json={"decision": "reject"}, headers=h())             # new key, same decision
    assert first.status_code == again.status_code == 200
    assert first.json()["decided_at"] == again.json()["decided_at"]
    late = client.post(url, json={"decision": "approve"}, headers=h())
    assert late.status_code == 409 and late.json()["error"]["code"] == "APPROVAL_ALREADY_DECIDED"
    assert client.get("/api/v1/approvals").json() == []                              # queue is empty


def test_unknown_dispatcher_is_refused(client, demo):  # noqa: F811
    _short_payment(client, demo)
    [ap] = client.get("/api/v1/approvals").json()
    r = client.post(f"/api/v1/approvals/{ap['id']}/decision",
                    json={"decision": "approve", "dispatcher_id": str(uuid.uuid4())}, headers=h())
    assert r.status_code == 422 and r.json()["error"]["code"] == "DISPATCHER_NOT_FOUND"


def test_named_dispatcher_is_recorded(client, demo):  # noqa: F811
    async def meera():
        async with get_sessionmaker()() as s:
            return str((await s.execute(select(Dispatcher.id))).scalar_one())
    mid = _run(meera)
    _short_payment(client, demo)
    [ap] = client.get("/api/v1/approvals").json()
    out = client.post(f"/api/v1/approvals/{ap['id']}/decision", json={"decision": "approve", "dispatcher_id": mid}, headers=h()).json()
    assert out["decided_by"] == mid and out["decided_by_name"] == "Meera Joshi"


def _until(ws, action: str, limit: int = 20) -> dict:
    for _ in range(limit):
        msg = ws.receive_json()
        if msg.get("action") == action:
            return msg
    raise AssertionError(f"{action} not received")


def test_driver_app_gets_the_request_and_the_decision_in_real_time(client, demo):  # noqa: F811
    with client.websocket_connect(f"/ws/driver/events?driver_id={demo['ravi']}") as ws:
        assert ws.receive_json()["type"] == "hello"
        d = _short_payment(client, demo)
        req = _until(ws, "approval.requested")
        assert req["delivery"]["id"] == d["id"] and req["delivery"]["status"] == "pending_approval"

        [ap] = client.get("/api/v1/approvals").json()
        client.post(f"/api/v1/approvals/{ap['id']}/decision", json={"decision": "approve"}, headers=h())
        dec = _until(ws, "approval.decided")
        assert dec["payload"]["decision"] == "approved" and dec["delivery"]["status"] == "pending_confirmation"
