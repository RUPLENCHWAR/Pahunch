"""Demo data: one distributor (Indore Central Distributors), five drivers (one per language), company policies and today's route.

Ravi's five stops are designed so each demo scenario has a home:
  1 ORD-1041 Gupta Stores     20 × atta  ₹10,000  clean delivery, full cash            (S1)
  2 ORD-1042 Sharma Traders   40 × atta  ₹20,000  "40… nahi 38, 2 damage, UPI baaki"    (S2, hero)
  3 ORD-1043 Patel Kirana     10 × oil   ₹20,000  3 tins damaged = ₹6,000 → approval    (S5)
  4 ORD-1044 Joshi Medical    15 × soap  ₹22,500  pays ₹20,000 → short-payment approval (S3)
  5 ORD-1045 Mehta Wholesale   8 × sugar ₹17,600  spare stop for duplicates / free demo (S4)

Run:  python -m app.data.seed            (adds data if the database is empty)
      python -m app.data.seed --reset    (wipes demo tables and reseeds – never in production)
"""

import asyncio
import hashlib
import os
import sys
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.data.db import Base, get_engine, get_sessionmaker
from app.data.models import CompanyPolicy, Customer, Dispatcher, Distributor, Driver, Invoice, Order, OrderLine, Product
from app.data.policies import EFFECTIVE_FROM, POLICIES

IST = ZoneInfo("Asia/Kolkata")


def today_ist() -> date:
    return datetime.now(IST).date()


def hash_pin(pin: str, salt: str) -> str:
    """Demo-grade PIN hashing (PBKDF2). Real auth moves to Firebase Auth later (decision D7)."""
    return hashlib.pbkdf2_hmac("sha256", pin.encode(), salt.encode(), 100_000).hex()


PRODUCTS = [
    ("ATTA10", "Wheat atta 10 kg", "carton", 500_00),
    ("OIL15", "Refined oil 15 L", "tin", 2_000_00),
    ("SOAP72", "Soap bars, box of 72", "box", 1_500_00),
    ("SUGAR50", "Sugar 50 kg", "bag", 2_200_00),
]

CUSTOMERS = [
# (name, aliases, cheque allowed, credit limit, opening outstanding)
    ("Gupta Stores", ["Gupta ji", "Gupta", "गुप्ता स्टोर्स", "गुप्ता जी"], False, 50_000_00, 0),
    ("Sharma Traders", ["Sharma ji", "Sharma", "शर्मा ट्रेडर्स", "शर्मा जी"], False, 50_000_00, 4_500_00),
    ("Patel Kirana", ["Patel bhai", "Patel", "પટેલ કરિયાણા", "पटेल किराना"], True, 75_000_00, 0),
    ("Joshi Medical", ["Joshi ji", "Joshi", "जोशी मेडिकल"], False, 25_000_00, 23_500_00),
    ("Mehta Wholesale", ["Mehta seth", "Mehta", "मेहता होलसेल"], False, 1_00_000_00, 0),
    ("Verma Kirana", ["Verma ji", "Verma", "वर्मा किराना", "वर्मा जी"], False, 50_000_00, 0),
    ("City Mart", ["City Mart", "Citymart", "सिटी मार्ट"], True, 1_00_000_00, 0),
    ("Deshmukh Provisions", ["Deshmukh kaka", "Deshmukh", "देशमुख प्रोव्हिजन्स"], False, 50_000_00, 0),
    # Team BUG BUSTERS' own shops (owner names as spoken aliases): orders for these are added live from the dashboard.
    ("Madhuban Traders", ["Kaushal ji", "Kaushal bhai", "Kaushal", "Madhuban", "मधुबन ट्रेडर्स", "कौशल जी"], False, 50_000_00, 0),
    ("Shyam Traders", ["Rohan ji", "Rohan bhai", "Rohan", "Shyam", "श्याम ट्रेडर्स", "रोहन जी"], False, 50_000_00, 0),
]

DRIVERS = [
    ("D-101", "Ravi Kumar", "+91 90000 00101", "hinglish", "MP 09 GH 4521", "Tata Ace (mini truck)"),
    ("D-102", "Arjun Verma", "+91 90000 00102", "hi-IN", "MP 09 HK 7730", "Mahindra Bolero Pik-Up"),
    ("D-103", "Sana Kulkarni", "+91 90000 00103", "mr-IN", "MP 09 JD 2218", "Ashok Leyland Dost"),
    ("D-104", "Kiran Patel", "+91 90000 00104", "gu-IN", "MP 09 KL 9902", "Tata Ace (mini truck)"),
    ("D-105", "Neha D'Souza", "+91 90000 00105", "en-IN", "MP 09 LM 1184", "Piaggio Ape (3-wheeler)"),
]

# (order code, driver code, customer, stop, sku, qty)
ROUTE = [
    ("ORD-1041", "D-101", "Gupta Stores", 1, "ATTA10", 20),
    ("ORD-1042", "D-101", "Sharma Traders", 2, "ATTA10", 40),
    ("ORD-1043", "D-101", "Patel Kirana", 3, "OIL15", 10),
    ("ORD-1044", "D-101", "Joshi Medical", 4, "SOAP72", 15),
    ("ORD-1045", "D-101", "Mehta Wholesale", 5, "SUGAR50", 8),
    ("ORD-1051", "D-101", "Madhuban Traders", 6, "ATTA10", 25),   # Kaushal's shop (team BUG BUSTERS)
    ("ORD-1052", "D-101", "Shyam Traders", 7, "OIL15", 6),        # Rohan's shop (team BUG BUSTERS)
    ("ORD-2041", "D-102", "Verma Kirana", 1, "ATTA10", 30),
    ("ORD-3041", "D-103", "Deshmukh Provisions", 1, "SUGAR50", 6),
    ("ORD-4041", "D-104", "Patel Kirana", 1, "SOAP72", 4),
    ("ORD-5041", "D-105", "City Mart", 1, "OIL15", 5),
]

DEMO_PIN = "1234"


async def seed(session: AsyncSession, route_date: date | None = None) -> bool:
    """Insert demo data if the database has none. Returns True if data was added."""
    if (await session.execute(select(Distributor.id).limit(1))).first():
        return False
    route_date = route_date or today_ist()
    dist = Distributor(name="Indore Central Distributors", depot_name="Indore Central Depot", city="Indore",
                       gstin="23ABCDE1234F1Z5")  # sample GSTIN format, not a real registration
    session.add(dist)
    await session.flush()

    session.add(Dispatcher(distributor_id=dist.id, name="Meera Joshi", email="meera@pahunch.demo"))
    session.add_all([CompanyPolicy(distributor_id=dist.id, effective_from=EFFECTIVE_FROM, **p) for p in POLICIES])
    products = {sku: Product(sku=sku, name=n, unit=u, unit_price_paise=p) for sku, n, u, p in PRODUCTS}
    session.add_all(products.values())
    customers = {n: Customer(distributor_id=dist.id, name=n, aliases=a, city="Indore", cheque_allowed=c,
                             credit_limit_paise=limit, outstanding_paise=opening)
                 for n, a, c, limit, opening in CUSTOMERS}
    drivers = {code: Driver(code=code, distributor_id=dist.id, name=n, phone=ph, preferred_language=lang,
                            vehicle_number=veh, vehicle_type=vtype, pin_hash=hash_pin(DEMO_PIN, code))
               for code, n, ph, lang, veh, vtype in DRIVERS}
    session.add_all([*customers.values(), *drivers.values()])
    await session.flush()

    for code, drv, cust, stop, sku, qty in ROUTE:
        p = products[sku]
        o = Order(code=code, distributor_id=dist.id, customer_id=customers[cust].id, driver_id=drivers[drv].id,
                  route_date=route_date, stop_seq=stop, status="assigned")
        session.add(o)
        await session.flush()
        session.add(OrderLine(order_id=o.id, sku=sku, qty=qty, unit_price_paise=p.unit_price_paise))
        session.add(Invoice(order_id=o.id, number=code.replace("ORD", "INV"), amount_paise=qty * p.unit_price_paise))
    await session.commit()
    return True


async def reset_demo_data(session: AsyncSession) -> None:
    """Wipe every table (including the audit log) and reseed. Local/demo use only."""
    if os.environ.get("PAHUNCH_ENV") == "cloud" and os.environ.get("PAHUNCH_ALLOW_RESET") != "1":
        raise RuntimeError("Refusing to reset data in the cloud without PAHUNCH_ALLOW_RESET=1")
    tables = ", ".join(t.name for t in reversed(Base.metadata.sorted_tables))
    await session.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    await session.commit()
    await seed(session)


async def _main() -> None:
    async with get_sessionmaker()() as session:
        if "--reset" in sys.argv:
            await reset_demo_data(session)
            print("Demo data reset.")
        else:
            print("Seeded." if await seed(session) else "Data already present – nothing to do.")
    await get_engine().dispose()


if __name__ == "__main__":
    asyncio.run(_main())
