"""External systems behind interfaces. `upi()` picks the UPI provider from settings:
the built-in mock (default) or Razorpay test mode – never a live gateway."""

from typing import Any

_upi: Any = None


def upi() -> Any:
    global _upi
    if _upi is None:
        from app.config import get_settings
        from app.providers import sandbox

        s = get_settings()
        if s.upi_provider == "razorpay_test":
            from app.providers.razorpay_test import RazorpayTestUpi

            _upi = RazorpayTestUpi(s)
        else:
            _upi = sandbox.upi
    return _upi


def set_upi(p: Any) -> None:
    """Tests swap the provider (None = rebuild from settings)."""
    global _upi
    _upi = p
