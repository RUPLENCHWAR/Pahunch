"""Domain constants shared across layers. Pure Python – no I/O."""

from enum import StrEnum


class Language(StrEnum):
    """Languages the driver can choose. Code-switching (e.g. Hinglish) is handled by the model."""

    HINGLISH = "hinglish"
    HINDI = "hi-IN"
    ENGLISH = "en-IN"
    GUJARATI = "gu-IN"
    MARATHI = "mr-IN"


LANGUAGE_LABELS: dict[Language, str] = {
    Language.HINGLISH: "Hinglish",
    Language.HINDI: "हिंदी",
    Language.ENGLISH: "English",
    Language.GUJARATI: "ગુજરાતી",
    Language.MARATHI: "मराठी",
}
