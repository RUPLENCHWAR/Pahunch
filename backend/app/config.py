"""Application settings, read from environment variables (never hard-coded secrets)."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PAHUNCH_", env_file=".env", extra="ignore")

    env: Literal["local", "test", "cloud"] = "local"
    database_url: str = "postgresql+psycopg://pahunch:pahunch@localhost:5432/pahunch"

    # Gemini access (checked against the official Live API docs, 5 Dec 2026).
    # "vertex": Vertex AI with the service account / Cloud Shell credentials (no key in code).
    # "api_key": Gemini API key from the environment (server only – never sent to the apps).
    # "fake": scripted stand-in for offline development and tests – clearly not Gemini.
    gemini_backend: Literal["vertex", "api_key", "fake"] = "fake"
    gcp_project: str | None = None
    gcp_location: str = "us-central1"
    gemini_api_key: str | None = Field(default=None, repr=False)
    # Live model. Measured 5 Dec 2026 in project pahunch-ai: on Vertex AI `gemini-4-live` is NOT served
    # ("publisher model not found") while `gemini-3.8-live` answers in us-central1. The Gemini Developer API
    # docs list gemini-4-live as current. Empty = pick per backend; set PAHUNCH_LIVE_MODEL to override.
    live_model_override: str | None = Field(default=None, alias="PAHUNCH_LIVE_MODEL")
    live_voice: str | None = None                # prebuilt voice name; None = API default
    # Docs: MINIMAL = lowest latency, but on 5 Dec 2026 Vertex refused it for pahunch-ai ("project is not
    # allowlisted to customize the thinking level", close 1007). Default = model default; set to MINIMAL if allowed.
    live_thinking_level: str | None = None
    reasoning_model: str = "gemini-3.8-flash"    # ADK agent outside the live loop (official model list, 5 Dec 2026)
    vision_model: str = "gemini-3.8-flash"       # damage-photo check
    # Measured 6 Dec 2026 in pahunch-ai: gemini-3.8-flash answers only on the "global" Vertex endpoint (404 in
    # us-central1), while gemini-3.8-live is served in us-central1. So the photo check has its own location.
    vision_location: str = "global"
    live_max_reconnects: int = 3
    # End-of-speech detection: how long the driver must be silent before Gemini answers. Lower = faster replies,
    # but a pause mid-sentence may cut the driver off. 500 ms measured 1.4–2.9 s first replies; tune with the bench.
    live_silence_ms: int = 300
    live_prefix_padding_ms: int = 100

    # Business thresholds (from the idea submission, slide 5).
    undo_window_seconds: int = 60
    high_value_damage_paise: int = 5_000_00  # ₹5,000
    low_confidence_threshold: float = 0.7
    # Human in the loop (Phase 5): an approval nobody decides within this time expires and nothing is executed.
    approval_timeout_seconds: int = 600
    approval_sweep_seconds: int = 15           # how often the timeout check runs (0 = off; off in tests)

    # Event stream (Phase 7). "local" = in-process only (development, single instance); "pubsub" = also publish
    # every ops event to a Google Cloud Pub/Sub topic (deployment). The database row is always the source of truth.
    event_broker: Literal["local", "pubsub"] = "local"
    pubsub_topic: str = "pahunch-ops-events"

    # UPI provider: "sandbox" = built-in mock (default, demo); "razorpay_test" = Razorpay TEST mode (rzp_test_ keys only –
    # live keys are refused, nothing can be charged). Credentials come from the environment, never from code.
    upi_provider: Literal["sandbox", "razorpay_test"] = "sandbox"
    razorpay_key_id: str | None = None
    razorpay_key_secret: str | None = Field(default=None, repr=False)
    razorpay_webhook_secret: str | None = Field(default=None, repr=False)

    # Claim photos (local folder now; Cloud Storage when deployed).
    photo_dir: str = "var/claim_photos"
    photo_bucket: str | None = None     # set on Cloud Run → photos survive restarts (private bucket)
    max_photo_bytes: int = 8 * 1024 * 1024

    cors_origins: list[str] = [
        "http://localhost:5173", "http://localhost:4173",   # dispatcher (dev, preview)
        "http://localhost:8081", "http://localhost:4174",   # driver app (Expo dev, static web build)
    ]

    @property
    def live_model(self) -> str:
        if self.live_model_override:
            return self.live_model_override
        return "gemini-3.8-live" if self.gemini_backend == "vertex" else "gemini-4-live"


@lru_cache
def get_settings() -> Settings:
    return Settings()
