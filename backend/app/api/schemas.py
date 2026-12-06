"""API response schemas for Phase 0. Mirrored in contracts/src/api.ts."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    database: Literal["ok", "error"]
    time: datetime


class LanguageOption(BaseModel):
    code: str
    label: str


class Thresholds(BaseModel):
    high_value_damage_paise: int
    low_confidence: float


class MetaResponse(BaseModel):
    app: str
    version: str
    languages: list[LanguageOption]
    undo_window_seconds: int
    thresholds: Thresholds
