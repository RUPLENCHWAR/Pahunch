"""Camera damage check (feedback item: "camera damage-check accuracy in noisy truck-cab conditions").

Gemini looks at the claim photo and answers in a fixed JSON shape: is the carton damaged, how many damaged units are
visible, what kind of damage, how usable the photo is, and how sure it is. The verdict is advice for the dispatcher –
it never approves or rejects a claim by itself, and an unusable photo asks the driver to retake it.

The Gemini key/credentials stay on the server. Tests use `FakeDamageChecker` (clearly not Gemini).
"""

import asyncio
import json
import time
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from pydantic import BaseModel, Field

from app.config import Settings

PROMPT = """You check delivery damage photos for an Indian FMCG distributor. The photo was taken by a driver, often in
a dark, shaking truck cab or a busy shop. Look only at the goods (cartons, sacks, tins, bottles).
Return JSON with:
- is_damaged: true only if a unit is clearly damaged so it could not be sold or accepted as is – crushed, torn or burst
  open, wet/water-stained, leaking, broken, deeply dented or bulging. Normal wear is NOT damage: scuffs, creases, tape,
  straps, labels, stickers, old or dusty packaging, slightly soft corners. If unsure, say false and lower the confidence.
- damaged_units_visible: how many separate damaged units you can see (0 if none)
- damage_types: list from [crushed, torn, wet, leaking, broken, dented, open, other]
- image_quality: one of good, blurry, dark, glare, too_far, no_goods
- confidence: 0..1, your confidence in is_damaged
- reason: one short sentence in English
If the photo is too blurry/dark to judge, say so in image_quality and lower the confidence – never guess."""


class DamageVerdict(BaseModel):
    is_damaged: bool
    damaged_units_visible: int = Field(ge=0)
    damage_types: list[str] = []
    image_quality: Literal["good", "blurry", "dark", "glare", "too_far", "no_goods"] = "good"
    confidence: float = Field(ge=0, le=1)
    reason: str = ""


@dataclass
class CheckResult:
    verdict: DamageVerdict
    model: str
    latency_ms: int
    simulated: bool

    def as_dict(self) -> dict[str, Any]:
        return {**self.verdict.model_dump(), "model": self.model, "latency_ms": self.latency_ms, "simulated": self.simulated}


class DamageChecker(Protocol):
    async def check(self, image: bytes, mime: str) -> CheckResult: ...


class GeminiDamageChecker:
    def __init__(self, settings: Settings) -> None:
        from google import genai

        if settings.gemini_backend == "vertex":
            self._client = genai.Client(vertexai=True, project=settings.gcp_project, location=settings.vision_location)
        else:
            self._client = genai.Client(api_key=settings.gemini_api_key)
        self.model = settings.vision_model

    async def check(self, image: bytes, mime: str) -> CheckResult:
        from google.genai import types

        t0 = time.perf_counter()
        resp = await self._client.aio.models.generate_content(
            model=self.model,
            contents=[types.Part.from_bytes(data=image, mime_type=mime), PROMPT],
            config=types.GenerateContentConfig(response_mime_type="application/json", response_schema=DamageVerdict,
                                               temperature=0),
        )
        verdict = DamageVerdict.model_validate(json.loads(resp.text or "{}"))
        return CheckResult(verdict, self.model, int((time.perf_counter() - t0) * 1000), simulated=False)


class FakeDamageChecker:
    """Offline stand-in for tests and the demo without credentials. Says so in every result."""

    def __init__(self, verdict: DamageVerdict | None = None) -> None:
        self.verdict = verdict or DamageVerdict(is_damaged=True, damaged_units_visible=1, damage_types=["crushed"],
                                                confidence=0.5, reason="Offline simulator – not a real check")

    async def check(self, image: bytes, mime: str) -> CheckResult:
        await asyncio.sleep(0)
        return CheckResult(self.verdict, "offline-fake", 0, simulated=True)


_checker: DamageChecker | None = None


def checker(settings: Settings) -> DamageChecker:
    global _checker
    if _checker is None:
        _checker = GeminiDamageChecker(settings) if settings.gemini_backend in ("vertex", "api_key") else FakeDamageChecker()
    return _checker


def set_checker(c: DamageChecker | None) -> None:
    global _checker
    _checker = c


def recommendation(v: DamageVerdict, claimed_units: int, min_confidence: float = 0.7) -> tuple[str, str]:
    """(code, plain words) for the dispatcher and the driver. Advice only – a human decides the claim."""
    if v.image_quality in ("blurry", "dark", "glare", "too_far", "no_goods") or v.confidence < 0.5:
        return "retake_photo", f"Photo not clear enough ({v.image_quality}) – please take it again in better light, closer."
    if not v.is_damaged and v.confidence >= min_confidence:
        return "check_manually", "The photo does not show damage – the dispatcher should check before approving the claim."
    if v.is_damaged and v.confidence >= min_confidence:
        if v.damaged_units_visible and v.damaged_units_visible < claimed_units:
            return "partly_consistent", (f"Damage visible on {v.damaged_units_visible} unit(s), {claimed_units} claimed – "
                                         "the dispatcher may ask for more photos.")
        return "consistent", "The photo shows damage consistent with the claim."
    return "check_manually", "Not sure from the photo – the dispatcher should check."
