"""System endpoints: health check and app metadata."""

from datetime import UTC, datetime

from fastapi import APIRouter, Response

from app import __version__
from app.api.schemas import HealthResponse, LanguageOption, MetaResponse, Thresholds
from app.config import get_settings
from app.data.db import check_database
from app.domain.constants import LANGUAGE_LABELS

router = APIRouter()


@router.get("/health", response_model=HealthResponse, tags=["system"])
async def health(response: Response) -> HealthResponse:
    db_ok = await check_database()
    if not db_ok:
        response.status_code = 503
    return HealthResponse(
        status="ok" if db_ok else "degraded",
        version=__version__,
        database="ok" if db_ok else "error",
        time=datetime.now(UTC),
    )


@router.get("/api/v1/meta", response_model=MetaResponse, tags=["system"])
async def meta() -> MetaResponse:
    s = get_settings()
    return MetaResponse(
        app="pahunch",
        version=__version__,
        languages=[LanguageOption(code=code.value, label=label) for code, label in LANGUAGE_LABELS.items()],
        undo_window_seconds=s.undo_window_seconds,
        thresholds=Thresholds(high_value_damage_paise=s.high_value_damage_paise, low_confidence=s.low_confidence_threshold),
    )


@router.get("/voice-lab", include_in_schema=False)
async def voice_lab() -> "FileResponse":
    """Real-microphone test page for the Gemini Live gateway (Phase 3)."""
    from pathlib import Path

    from fastapi.responses import FileResponse

    return FileResponse(Path(__file__).resolve().parents[1] / "static" / "voice_lab.html", media_type="text/html")


@router.get("/", include_in_schema=False)
async def root() -> "RedirectResponse":
    """Cloud Shell web preview / sign-in redirects land on '/': send people to the voice test page."""
    from fastapi.responses import RedirectResponse

    return RedirectResponse("/voice-lab")
