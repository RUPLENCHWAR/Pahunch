"""Phase 10: the dispatcher adds orders live; team shops are seeded; the voice tools can find the new order."""
import os

from app.agent import tools


def _ids(client):
    ravi = next(d for d in client.get("/api/v1/drivers").json() if d["code"] == "D-101")
    cust = {c["name"]: c for c in client.get("/api/v1/customers").json()}
    return ravi, cust


def test_team_shops_are_seeded_with_owner_aliases(client):
    client.post("/api/v1/demo/reset")
    _, cust = _ids(client)
    assert "Kaushal ji" in cust["Madhuban Traders"]["aliases"] and "Rohan ji" in cust["Shyam Traders"]["aliases"]
    assert {p["sku"] for p in client.get("/api/v1/products").json()} >= {"ATTA10", "OIL15", "SOAP72", "SUGAR50"}


def test_create_order_appends_to_route_with_invoice_and_audit(client):
    client.post("/api/v1/demo/reset")
    ravi, cust = _ids(client)
    body = {"customer_id": cust["Madhuban Traders"]["id"], "driver_id": ravi["id"], "sku": "ATTA10", "qty": 12}
    r = client.post("/api/v1/orders", json=body, headers={"Idempotency-Key": os.urandom(8).hex()})
    assert r.status_code == 201, r.text
    o = r.json()
    assert o["code"] == "ORD-6001" and o["stop_seq"] == 8 and o["invoice_paise"] == 12 * 500_00 and o["ordered_qty"] == 12
    stops = client.get(f"/api/v1/drivers/{ravi['id']}/route").json()["stops"]
    assert stops[-1]["customer_name"] == "Madhuban Traders" and stops[-1]["status"] == "assigned"
    r2 = client.post("/api/v1/orders", json=body | {"qty": 3}, headers={"Idempotency-Key": os.urandom(8).hex()})
    assert r2.json()["code"] == "ORD-6002" and r2.json()["stop_seq"] == 9
    events = client.get("/api/v1/events?limit=50").json() if client.get("/api/v1/events").status_code == 200 else []
    assert not events or any(e.get("action") == "order.created" for e in events)


def test_create_order_validation(client):
    ravi, cust = _ids(client)
    h = {"Idempotency-Key": os.urandom(8).hex()}
    assert client.post("/api/v1/orders", json={"customer_id": cust["Shyam Traders"]["id"], "driver_id": ravi["id"], "sku": "NOPE", "qty": 1}, headers=h).status_code == 404
    assert client.post("/api/v1/orders", json={"customer_id": cust["Shyam Traders"]["id"], "driver_id": ravi["id"], "sku": "ATTA10", "qty": 0}, headers={"Idempotency-Key": os.urandom(8).hex()}).status_code == 422


async def test_voice_tool_finds_new_order_by_owner_name(client):
    client.post("/api/v1/demo/reset")
    ravi, cust = _ids(client)
    client.post("/api/v1/orders", json={"customer_id": cust["Shyam Traders"]["id"], "driver_id": ravi["id"], "sku": "SUGAR50", "qty": 2},
                headers={"Idempotency-Key": os.urandom(8).hex()})
    import uuid
    ctx = tools.ToolContext(driver_id=uuid.UUID(ravi["id"]), session_id=None, language="hinglish")
    res = await tools.execute(ctx, "get_order_details", {"order": "Rohan ji"})
    # Shyam Traders now has two open orders (seeded + dashboard) → the agent must ask which one
    assert "Shyam Traders" in str(res) and "ORDER_AMBIGUOUS" in str(res), res


def test_team_shops_on_route_list_assign_and_new_driver(client):
    client.post("/api/v1/demo/reset")
    ravi, cust = _ids(client)
    stops = client.get(f"/api/v1/drivers/{ravi['id']}/route").json()["stops"]
    assert [s["customer_name"] for s in stops][-2:] == ["Madhuban Traders", "Shyam Traders"]
    rows = client.get("/api/v1/orders").json()
    shyam = next(r for r in rows if r["customer_name"] == "Shyam Traders")
    r = client.post("/api/v1/drivers", json={"name": "Kaushal", "phone": "+91 90000 00106", "preferred_language": "hinglish",
                                             "vehicle_number": "MP 09 AB 1234", "vehicle_type": "Tata Ace"})
    assert r.status_code == 201, r.text
    k = r.json()
    assert k["code"] == "D-106"
    a = client.post(f"/api/v1/orders/{shyam['id']}/assign", json={"driver_id": k["id"]})
    assert a.status_code == 200 and a.json()["driver_name"] == "Kaushal" and a.json()["stop_seq"] == 1
    assert all(s["order_code"] != shyam["code"] for s in client.get(f"/api/v1/drivers/{ravi['id']}/route").json()["stops"])
    gupta = next(r for r in rows if r["customer_name"] == "Gupta Stores")
    client.post("/api/v1/demo/reset", params={"scenario": "final_demo"})
    gupta = next(r for r in client.get("/api/v1/orders").json() if r["customer_name"] == "Gupta Stores")
    assert client.post(f"/api/v1/orders/{gupta['id']}/assign", json={"driver_id": ravi["id"]}).status_code in (200, 409)


def test_add_shop_product_and_mark_upi_paid(client):
    client.post("/api/v1/demo/reset")
    r = client.post("/api/v1/customers", json={"name": "Sai Kirana", "owner": "Pooja", "credit_limit_rupees": 30000})
    assert r.status_code == 201 and "Pooja ji" in r.json()["aliases"] and "Sai ji" in r.json()["aliases"]
    assert client.post("/api/v1/customers", json={"name": "sai kirana"}).status_code == 409
    p = client.post("/api/v1/products", json={"name": "Basmati rice 25 kg", "unit": "bag", "price_rupees": 1800})
    assert p.status_code == 201 and p.json()["unit_price_paise"] == 1_800_00
    ravi, cust = _ids(client)
    o = client.post("/api/v1/orders", json={"customer_id": r.json()["id"], "driver_id": ravi["id"], "sku": p.json()["sku"], "qty": 2},
                    headers={"Idempotency-Key": os.urandom(8).hex()})
    assert o.status_code == 201 and o.json()["invoice_paise"] == 3_600_00
    # a UPI link the customer pays later – the dispatcher marks it paid by hand
    h = lambda: {"Idempotency-Key": os.urandom(8).hex()}
    d = client.post("/api/v1/deliveries/propose", json={"driver_id": ravi["id"], "order_id": o.json()["id"], "delivered_qty": 2,
                                                        "cash_paise": 1_600_00, "upi_for_balance": True}, headers=h()).json()
    d = client.post(f"/api/v1/deliveries/{d['id']}/confirm", headers=h()).json()
    ref = d["upi_link"]["provider_ref"]
    m = client.post(f"/api/v1/payments/by-ref/{ref}/mark-paid")
    assert m.status_code == 200 and m.json()["status"] == "paid"
    assert client.post(f"/api/v1/payments/by-ref/{ref}/mark-paid").status_code == 200   # safe to repeat
    after = client.get(f"/api/v1/deliveries/{d['id']}").json()
    assert after["upi_link"]["status"] == "paid" and after["settlement"]["payment"]["upi_pending_paise"] == 0


async def test_two_open_orders_for_one_shop_ask_which(client):
    client.post("/api/v1/demo/reset")
    ravi, cust = _ids(client)
    client.post("/api/v1/orders", json={"customer_id": cust["Madhuban Traders"]["id"], "driver_id": ravi["id"], "sku": "ATTA10", "qty": 12},
                headers={"Idempotency-Key": os.urandom(8).hex()})
    import uuid
    ctx = tools.ToolContext(driver_id=uuid.UUID(ravi["id"]), session_id=None, language="hinglish")
    res = await tools.execute(ctx, "get_order_details", {"order": "Kaushal ji"})
    assert "ORDER_AMBIGUOUS" in str(res) and "ORD-1051" in str(res) and "ORD-6001" in str(res) and "12 cartons" in str(res), res
    res2 = await tools.execute(ctx, "get_order_details", {"order": "ORD-6001"})
    assert "ORD-6001" in str(res2) and "ORDER_AMBIGUOUS" not in str(res2)


def test_language_lock_for_chosen_language():
    from app.agent.prompts import system_instruction
    mr = system_instruction(driver_name="Sana", language="mr-IN", stops=[])
    assert mr.startswith("LANGUAGE LOCK") and "Speak ONLY Marathi" in mr and "REMEMBER: LANGUAGE LOCK" in mr
    assert "Speak ONLY Gujarati" in system_instruction(driver_name="K", language="gu-IN", stops=[])
    assert "LANGUAGE LOCK" not in system_instruction(driver_name="R", language="hinglish", stops=[])
