"""Policy Service: company rules with their source and conditions (R15).

`ask` matches a question to policies by keywords in the five supported languages and returns each
answer with its citation. In the next phase Gemini answers from the same records (grounded), so the
citation format stays the same.
"""

import re
import unicodedata

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFoundError
from app.data.models import CompanyPolicy, Customer, Driver
from app.services.schemas import (
    ConditionResult,
    PolicyAnswer,
    PolicyAskIn,
    PolicyAskOut,
    PolicyCheckIn,
    PolicyCheckOut,
    PolicyOut,
)


def citation(p: CompanyPolicy) -> str:
    return f"{p.source_document} v{p.version}, §{p.source_section}"


def _words(text: str) -> set[str]:
    return set(re.findall(r"[\wऀ-෿]+", unicodedata.normalize("NFKC", text).lower()))


async def list_policies(session: AsyncSession, category: str | None = None) -> list[PolicyOut]:
    stmt = select(CompanyPolicy).where(CompanyPolicy.active.is_(True)).order_by(CompanyPolicy.code)
    if category:
        stmt = stmt.where(CompanyPolicy.category == category)
    return [PolicyOut.model_validate(p) for p in (await session.execute(stmt)).scalars()]


async def _policy(session: AsyncSession, code: str) -> CompanyPolicy:
    p = (await session.execute(select(CompanyPolicy).where(CompanyPolicy.code == code, CompanyPolicy.active.is_(True)))).scalar_one_or_none()
    if p is None:
        raise NotFoundError(f"No active policy {code}", code="POLICY_NOT_FOUND")
    return p


async def get_policy(session: AsyncSession, code: str) -> PolicyOut:
    return PolicyOut.model_validate(await _policy(session, code))


async def ask(session: AsyncSession, q: PolicyAskIn) -> PolicyAskOut:
    words = _words(q.question)
    text = unicodedata.normalize("NFKC", q.question).lower()
    matches: list[PolicyAnswer] = []
    for p in (await session.execute(select(CompanyPolicy).where(CompanyPolicy.active.is_(True)))).scalars():
        hits = [k for k in p.keywords if (k.lower() in words) or (" " in k and k.lower() in text)]
        if not hits:
            continue
        score = min(1.0, 0.5 + 0.25 * len(hits))
        matches.append(PolicyAnswer(code=p.code, title=p.title, answer=p.summaries.get(q.language, p.summaries.get("en-IN", p.rule_text)),
                                    rule_text=p.rule_text, citation=citation(p), score=round(score, 2)))
    matches.sort(key=lambda m: m.score, reverse=True)
    return PolicyAskOut(question=q.question, language=q.language, matches=matches[:3])


async def check(session: AsyncSession, code: str, facts: PolicyCheckIn) -> PolicyCheckOut:
    """Evaluate a policy's conditions for a concrete case, e.g. 'can Patel Kirana pay ₹30,000 by cheque?'."""
    p = await _policy(session, code)
    customer = await session.get(Customer, facts.customer_id) if facts.customer_id else None
    driver = await session.get(Driver, facts.driver_id) if facts.driver_id else None
    results: list[ConditionResult] = []
    requires_approval = False
    for c in p.conditions:
        passed: bool | None = None
        t = c.get("type")
        if t == "customer_flag" and customer is not None:
            passed = getattr(customer, c["field"]) == c["equals"]
        elif t == "max_amount" and facts.amount_paise is not None:
            passed = facts.amount_paise <= c["max_paise"]
        elif t == "approval_above" and facts.amount_paise is not None:
            passed = True
            requires_approval = requires_approval or facts.amount_paise > c["threshold_paise"]
        elif t == "approval_if" and facts.amount_paise is not None:
            passed = True
            requires_approval = requires_approval or facts.amount_paise > 0
        elif t == "credit_limit" and customer is not None and facts.amount_paise is not None:
            passed = customer.credit_limit_paise == 0 or customer.outstanding_paise + facts.amount_paise <= customer.credit_limit_paise
            requires_approval = requires_approval or not passed
        elif t == "max_cash_in_hand" and driver is not None:
            passed = driver.cash_in_hand_paise + (facts.amount_paise or 0) <= c["max_paise"]
        results.append(ConditionResult(type=str(t), message=c.get("message", ""), passed=passed))
    blocking = {"customer_flag", "max_amount", "max_cash_in_hand"}
    allowed = all(r.passed is not False for r in results if r.type in blocking)
    return PolicyCheckOut(code=p.code, allowed=allowed, requires_approval=requires_approval, results=results, citation=citation(p))
