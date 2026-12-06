"""Agent sessions and actions: what the agent did, how long it took, and whether it is waiting (R12, R17).

In this phase the driver app's demo-mode voice creates the session; in Phase 3 the voice gateway does.
"""

import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ConflictError, NotFoundError
from app.data.models import AgentAction, AgentSession, Driver
from app.events.audit import Actor, commit, record
from app.services.schemas import AgentActionOut, SessionIn, SessionOut


class Stopwatch:
    def __init__(self) -> None:
        self.start = time.perf_counter()

    @property
    def ms(self) -> int:
        return int((time.perf_counter() - self.start) * 1000)


def log_action(session: AsyncSession, *, session_id: uuid.UUID | None, action: str, delivery_id: uuid.UUID | None = None,
               input: dict[str, Any] | None = None, output: dict[str, Any] | None = None, status: str = "ok",
               duration_ms: int | None = None) -> None:
    """Queue an agent action in the caller's transaction (no-op when there is no session)."""
    if session_id is None:
        return
    session.add(AgentAction(session_id=session_id, delivery_id=delivery_id, action=action, input=input or {},
                            output=output or {}, status=status, duration_ms=duration_ms))


async def suspend(session: AsyncSession, session_id: uuid.UUID | None, *, reason: str, delivery_id: uuid.UUID) -> None:
    if session_id is None:
        return
    s = await session.get(AgentSession, session_id, with_for_update=True)
    if s is None or s.status == "ended":
        return
    s.status, s.suspended_reason = "suspended", reason
    log_action(session, session_id=session_id, action="paused", delivery_id=delivery_id, status="paused", output={"reason": reason})
    record(session, actor=Actor.agent(session_id), action="agent.paused", entity=("session", session_id),
           payload={"delivery_id": str(delivery_id), "reason": reason})


async def resume(session: AsyncSession, session_id: uuid.UUID | None, *, decision: str, delivery_id: uuid.UUID,
                 delivery_status: str) -> None:
    if session_id is None:
        return
    s = await session.get(AgentSession, session_id, with_for_update=True)
    if s is None or s.status != "suspended":
        return
    s.status, s.suspended_reason = "active", None
    log_action(session, session_id=session_id, action="resumed", delivery_id=delivery_id, status="resumed",
               output={"decision": decision, "delivery_status": delivery_status})
    record(session, actor=Actor.agent(session_id), action="agent.resumed", entity=("session", session_id),
           payload={"delivery_id": str(delivery_id), "decision": decision, "delivery_status": delivery_status})


async def start(session: AsyncSession, data: SessionIn) -> SessionOut:
    driver = await session.get(Driver, data.driver_id)
    if driver is None or not driver.active:
        raise NotFoundError("Driver not found", code="DRIVER_NOT_FOUND")
    s = AgentSession(driver_id=data.driver_id, order_id=data.order_id, language=data.language, channel=data.channel, status="active")
    session.add(s)
    await session.flush()
    record(session, actor=Actor.driver(data.driver_id), action="agent.session_started", entity=("session", s.id),
           payload={"language": data.language, "channel": data.channel, "order_id": str(data.order_id) if data.order_id else None})
    await commit(session)
    return await get(session, s.id)


async def get(session: AsyncSession, session_id: uuid.UUID) -> SessionOut:
    s = await session.get(AgentSession, session_id, populate_existing=True)
    if s is None:
        raise NotFoundError("Agent session not found", code="SESSION_NOT_FOUND")
    actions = (await session.execute(
        select(AgentAction).where(AgentAction.session_id == session_id).order_by(AgentAction.created_at)
    )).scalars().all()
    out = SessionOut.model_validate(s)
    out.actions = [AgentActionOut.model_validate(a) for a in actions]
    return out


async def end(session: AsyncSession, session_id: uuid.UUID) -> SessionOut:
    s = await session.get(AgentSession, session_id, with_for_update=True)
    if s is None:
        raise NotFoundError("Agent session not found", code="SESSION_NOT_FOUND")
    if s.status == "ended":
        return await get(session, session_id)
    if s.status == "suspended":
        raise ConflictError("Session is waiting for a dispatcher decision", code="SESSION_SUSPENDED")
    s.status, s.ended_at = "ended", datetime.now(UTC)
    record(session, actor=Actor.agent(session_id), action="agent.session_ended", entity=("session", session_id), payload={})
    await commit(session)
    return await get(session, session_id)


async def require_active(session: AsyncSession, session_id: uuid.UUID | None, driver_id: uuid.UUID) -> None:
    """A delivery can only be attached to the driver's own, non-ended session."""
    if session_id is None:
        return
    s = await session.get(AgentSession, session_id)
    if s is None:
        raise NotFoundError("Agent session not found", code="SESSION_NOT_FOUND")
    if s.driver_id != driver_id:
        raise AppError("This session belongs to another driver", code="SESSION_NOT_YOURS", status_code=403)
    if s.status == "ended":
        raise ConflictError("This session has ended – start a new one", code="SESSION_ENDED")
