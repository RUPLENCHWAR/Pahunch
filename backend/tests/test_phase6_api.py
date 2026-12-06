"""Phase 6 over HTTP and WebSockets: undo from the app, repeated presses, expiry, and live updates to the dashboard."""

from tests.test_api import _run, demo, h  # noqa: F401 – reuse the demo fixture and helpers

from datetime import timedelta

from sqlalchemy import update

from app.data.db import get_sessionmaker
from app.data.models import Delivery


def _saved(client, demo):  # noqa: F811
    body = {"driver_id": demo["ravi"], "order_id": demo["orders"]["ORD-1042"], "delivered_qty": 38, "damaged_qty": 2,
            "cash_paise": 12_000_00, "upi_for_balance": True}
    d = client.post("/api/v1/deliveries/propose", json=body, headers=h()).json()
    assert d["confirmation"]["spoken"].startswith("38 cartons delivered, 2 damaged")
    c = client.post(f"/api/v1/deliveries/{d['id']}/confirm", headers=h()).json()
    assert c["status"] == "committed" and 0 < c["undo_seconds_left"] <= 60
    return c


def test_undo_button_twice_reverses_once(client, demo):  # noqa: F811
    d = _saved(client, demo)
    a = client.post(f"/api/v1/deliveries/{d['id']}/undo", headers=h())
    b = client.post(f"/api/v1/deliveries/{d['id']}/undo", headers=h())           # second press, new key
    assert a.status_code == b.status_code == 200
    assert a.json()["status"] == b.json()["status"] == "undone"
    assert a.json()["undo_summary"] == b.json()["undo_summary"]
    txs = client.get(f"/api/v1/deliveries/{d['id']}/undo-transactions").json()
    assert [t["status"] for t in txs] == ["completed"]


def test_undo_after_the_window_returns_409(client, demo):  # noqa: F811
    d = _saved(client, demo)

    async def age():
        async with get_sessionmaker()() as s:
            await s.execute(update(Delivery).where(Delivery.id == d["id"]).values(undo_until=Delivery.undo_until - timedelta(minutes=2)))
            await s.commit()
    _run(age)
    r = client.post(f"/api/v1/deliveries/{d['id']}/undo", headers=h())
    assert r.status_code == 409 and r.json()["error"]["code"] == "UNDO_WINDOW_EXPIRED"
    assert client.get(f"/api/v1/deliveries/{d['id']}").json()["status"] == "committed"


def test_dispatcher_dashboard_sees_the_undo_live(client, demo):  # noqa: F811
    d = _saved(client, demo)
    with client.websocket_connect("/ws/dispatcher") as ws:
        assert ws.receive_json()["type"] == "history"
        client.post(f"/api/v1/deliveries/{d['id']}/undo", headers=h())
        actions = []
        for _ in range(30):
            actions.append(ws.receive_json()["event"]["action"])
            if "delivery.undone" in actions:
                break
        assert "ledger.reversal" in actions and "delivery.undone" in actions
