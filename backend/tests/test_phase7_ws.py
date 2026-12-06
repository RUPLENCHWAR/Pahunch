"""Phase 7 live feed: reconnects replay exactly what was missed, dropped messages are filled from the database,
duplicates are skipped, and the order is always seq order."""

from tests.test_api import _run, demo, h  # noqa: F401 – reuse the demo fixture and helpers

from app.events import ops


def _propose(client, demo, order="ORD-1041", **kw):  # noqa: F811
    body = {"driver_id": demo["ravi"], "order_id": demo["orders"][order], "delivered_qty": 20, "cash_paise": 10_000_00, **kw}
    r = client.post("/api/v1/deliveries/propose", json=body, headers=h())
    assert r.status_code in (200, 201), r.text
    return r.json()


def _drain(ws, until_type: str, limit: int = 50) -> list[dict]:
    got = []
    for _ in range(limit):
        msg = ws.receive_json()
        if msg["type"] == "event":
            got.append(msg)
            if msg["event"]["type"] == until_type:
                return got
    raise AssertionError(f"{until_type} not received; got {[m['event']['type'] for m in got]}")


def test_live_feed_is_in_seq_order(client, demo):  # noqa: F811
    with client.websocket_connect("/ws/ops") as ws:
        assert ws.receive_json()["type"] == "hello"
        d = _propose(client, demo)
        client.post(f"/api/v1/deliveries/{d['id']}/confirm", headers=h())
        msgs = _drain(ws, "delivery_confirmed")
    seqs = [m["event"]["seq"] for m in msgs]
    assert seqs == sorted(seqs) and len(seqs) == len(set(seqs))
    types = [m["event"]["type"] for m in msgs]
    assert types.index("delivery_record_created") < types.index("cash_logged") < types.index("delivery_confirmed")


def test_reconnect_replays_exactly_what_was_missed(client, demo):  # noqa: F811
    d = _propose(client, demo)
    seen = client.get("/api/v1/ops/events").json()
    last_seen = seen[-1]["seq"]
    # Offline: the delivery is confirmed while the dashboard is disconnected.
    client.post(f"/api/v1/deliveries/{d['id']}/confirm", headers=h())
    missed = [e["seq"] for e in client.get(f"/api/v1/ops/events?after_seq={last_seen}").json()]
    assert missed

    with client.websocket_connect(f"/ws/ops?after_seq={last_seen}") as ws:
        hello = ws.receive_json()
        assert hello["type"] == "hello" and hello["replayed"] == len(missed) and hello["last_seq"] == missed[-1]
        replayed = [ws.receive_json()["event"]["seq"] for _ in missed]
        assert replayed == missed                                                   # all of them, once, in order
        _propose(client, demo, order="ORD-1045", delivered_qty=8, cash_paise=17_600_00)
        nxt = ws.receive_json()["event"]
        assert nxt["seq"] > missed[-1]                                              # then live, no repeats


class DropFirst:
    """Simulates a lost message: the first N events never reach the live bus (the database still has them)."""

    def __init__(self, n: int) -> None:
        self.left = n

    def publish(self, event: dict) -> None:
        if self.left > 0:
            self.left -= 1
            return
        ops.local.publish(event)


def test_a_lost_event_in_the_middle_is_filled_before_the_next_one(client, demo):  # noqa: F811
    with client.websocket_connect("/ws/ops") as ws:
        hello = ws.receive_json()
        ops.set_publisher(DropFirst(1))                    # the very first event of the proposal is lost
        try:
            d = _propose(client, demo)
            client.post(f"/api/v1/deliveries/{d['id']}/confirm", headers=h())
        finally:
            ops.set_publisher(None)
        expected = [e["seq"] for e in client.get(f"/api/v1/ops/events?after_seq={hello['last_seq']}").json()]
        got = [ws.receive_json() for _ in expected]
    assert [m["event"]["seq"] for m in got] == expected                             # nothing missing, still in order
    assert [m["event"]["seq"] for m in got if m.get("filled")] == [expected[0]]     # the lost one came from the database
    assert any(m["event"]["delivery_id"] == d["id"] for m in got)


def test_a_lost_tail_is_caught_up_when_the_feed_goes_quiet(client, demo):  # noqa: F811
    """If the LAST events never arrive there is no later seq to reveal the gap – the quiet-time catch-up finds them."""
    with client.websocket_connect("/ws/ops") as ws:
        hello = ws.receive_json()
        ops.set_publisher(DropFirst(100))                  # every live message lost
        try:
            _propose(client, demo)
        finally:
            ops.set_publisher(None)
        expected = [e["seq"] for e in client.get(f"/api/v1/ops/events?after_seq={hello['last_seq']}").json()]
        got = [ws.receive_json() for _ in expected]        # arrive within ~2 s from the database
    assert [m["event"]["seq"] for m in got] == expected and all(m.get("filled") for m in got)


def test_duplicate_live_events_are_skipped(client, demo):  # noqa: F811
    class Twice:
        def publish(self, event: dict) -> None:
            ops.local.publish(event)
            ops.local.publish(event)

    with client.websocket_connect("/ws/ops") as ws:
        hello = ws.receive_json()
        ops.set_publisher(Twice())
        try:
            _propose(client, demo)
        finally:
            ops.set_publisher(None)
        expected = [e["seq"] for e in client.get(f"/api/v1/ops/events?after_seq={hello['last_seq']}").json()]
        got = [ws.receive_json()["event"]["seq"] for _ in expected]
        _propose(client, demo, order="ORD-1045", delivered_qty=8, cash_paise=17_600_00)
        after = ws.receive_json()["event"]["seq"]
    assert got == expected and after > expected[-1]                                 # each once, then the next new one


def test_metrics_endpoint_explains_every_number(client, demo):  # noqa: F811
    d = _propose(client, demo)
    client.post(f"/api/v1/deliveries/{d['id']}/confirm", headers=h())
    m = client.get("/api/v1/ops/metrics").json()
    assert m["deliveries_completed"] == 1 and m["cash_collected_paise"] == 10_000_00
    for k in ("deliveries_completed", "approvals_pending", "cash_collected_paise", "upi_outstanding_paise", "damage_claims",
              "avg_closure_seconds", "first_reply_latency", "human_intervention_pct", "workflow_failure_rate_pct"):
        assert k in m and k in m["definitions"]
    assert m["first_reply_latency"]["measured_count"] == 0 and m["first_reply_latency"]["p50_ms"] is None
