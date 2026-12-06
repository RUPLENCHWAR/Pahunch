"""T15 fix: a new voice call is told about the unfinished draft a dropped call left behind."""
import uuid

import pytest

from app.agent.gateway import saved_drafts
from app.agent.prompts import RouteStop, SavedDraft, system_instruction
from app.services import deliveries
from app.services.schemas import ProposeDeliveryIn



def test_prompt_lists_saved_numbers():
    text = system_instruction(driver_name="Ramesh", language="hi-IN", stops=[RouteStop("ORD-1042", "Sharma Traders", "pending")],
                              drafts=[SavedDraft("ORD-1042", "Sharma Traders", 38, 2, 12_000, 7_000, 0)])
    assert "RECOVERED DRAFT" in text and "38 good, 2 damaged, cash ₹12,000, UPI ₹7,000" in text
    assert "RECOVERED DRAFT" not in system_instruction(driver_name="R", language="hi-IN", stops=[])


@pytest.mark.asyncio
async def test_saved_drafts_finds_pending_confirmation(session, ravi, orders):
    d = await deliveries.propose(session, ProposeDeliveryIn(driver_id=ravi.id, order_id=orders["ORD-1042"].id, delivered_qty=38,
                                                            damaged_qty=2, cash_paise=12_000_00, upi_for_balance=True),
                                 idempotency_key=f"t15-{uuid.uuid4()}")
    assert d.status == "pending_confirmation"
    got = await saved_drafts(session, ravi.id)
    assert [(g.order_code, g.customer, g.delivered_qty, g.damaged_qty, g.cash_rupees, g.upi_rupees) for g in got] == \
        [("ORD-1042", "Sharma Traders", 38, 2, 12_000, 7_000)]
