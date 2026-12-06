from decimal import Decimal

import pytest

from app.domain.money import format_inr, rupees_to_paise


@pytest.mark.parametrize(
    ("value", "paise"),
    [(12000, 1_200_000), ("12,000", 1_200_000), ("₹6,400.50", 640_050), (Decimal("0.005"), 1), ("0", 0)],
)
def test_rupees_to_paise(value, paise):
    assert rupees_to_paise(value) == paise


def test_float_is_rejected():
    with pytest.raises(TypeError):
        rupees_to_paise(12.5)


@pytest.mark.parametrize("bad", ["-5", "abc", ""])
def test_invalid_amounts(bad):
    with pytest.raises(ValueError):
        rupees_to_paise(bad)


@pytest.mark.parametrize(
    ("paise", "text"),
    [(0, "₹0"), (1_200_000, "₹12,000"), (640_050, "₹6,400.50"), (123_456_789, "₹12,34,567.89"), (-500, "-₹5")],
)
def test_format_inr_uses_indian_grouping(paise, text):
    assert format_inr(paise) == text
