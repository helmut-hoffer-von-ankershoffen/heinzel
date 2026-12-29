"""The words the app has for how hard a Heinzel thinks and how long a talk gets, so that it says them, too (ADR 0220).

A person looks for "Thoroughly" on the page, and nowhere finds "high". They are the ones in `web/src/messages`;
`heinzel_effort_words_test.py` holds both sides together. In a German line of hz a level is a German word.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from heinzel.kernel import Effort
    from heinzel.modules.heinzel._levels import Level
    from heinzel.modules.heinzel._model_names import RanOn

LEVELS: Final["dict[Level, str]"] = {"auto": "Auto", "low": "Quickly", "medium": "Normally", "high": "Thoroughly"}
"""What the page of a Heinzel offers for how hard it thinks."""
SUMS_UP_BY_ITSELF: Final = "By itself"
SUMS_UP_AT: Final = "about {count} of talk"
"""What a chat offers for when its older part is summed up."""
_GERMAN: Final["dict[Effort, str]"] = {
    "low": "Niedrig",
    "medium": "Mittel",
    "high": "Hoch",
    "xhigh": "Sehr hoch",
    "max": "Maximal",
}


def effort_said(run: "RanOn", language: str) -> str:
    """How hard a talk thinks, for a line of hz in `language`; empty where its AI takes no effort."""
    if run.effort is None:
        return ""
    return _GERMAN[run.effort] if language == "German" else run.effort_title or run.effort


def kilo(tokens: int) -> str:
    """Tokens as the app writes them: 640, 9.4K, 200K, 1.2M (`kilo` in `room.ts`)."""
    if tokens < 1000:  # noqa: PLR2004 - a thousand
        return str(tokens)
    size, unit = (tokens / 1000, "K") if tokens < 999_950 else (tokens / 1_000_000, "M")  # noqa: PLR2004
    return f"{size:.1f}".removesuffix(".0") + unit


__all__ = ["LEVELS", "SUMS_UP_AT", "SUMS_UP_BY_ITSELF", "effort_said", "kilo"]
