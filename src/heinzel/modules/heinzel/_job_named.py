"""Whether the person's own message names the model or the effort of a job (ADR 0227).

A Heinzel may think that a job needs more; what costs more than now is then a card. Where the person has said “do this
one with Opus, high effort” it is their word, and counts at once. hz looks for that word itself and does not take the
Heinzel's word for it. A sentence that says no, or asks something without asking for a change, names nothing.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._asked_for import wishes

if TYPE_CHECKING:
    from collections.abc import Iterable

    from heinzel.kernel import Effort

_EFFORTS: "Final[dict[Effort, str]]" = {
    "low": r"low\w*|niedrig\w*|gering\w*|wenig\w*",
    "medium": r"medium|middle|mittel\w*|mittler\w*",
    "high": r"high|hoch|hohe\w*|harder|gründlich\w*",
    "xhigh": r"xhigh|x-high|(?:extra|very) high|(?:extra|sehr) ho(?:ch|he\w*)",
    "max": r"max|maxim\w*|highest|hardest|höchste\w*",
}
_WITHOUT: Final = r"(?:instead of|rather than|(?:an)?statt|without|ohne|than|als)\s+(?:\w+\s+)?"


def _names(message: str, word: str) -> bool:
    left = re.compile(rf"\b{_WITHOUT}(?:{word})\b", re.IGNORECASE)
    return any(re.search(rf"\b(?:{word})\b", each, re.IGNORECASE) for each in wishes(left.sub(" ", message)))


def names_model(message: str, words: "Iterable[str]") -> bool:
    """Whether the message wishes for this model by one of the `words` that tell it from the others."""
    return any(_names(message, re.escape(each)) for each in words)


def names_effort(message: str, effort: "Effort") -> bool:
    """Whether the message wishes for this effort."""
    return _names(message, _EFFORTS[effort])


__all__ = ["names_effort", "names_model"]
