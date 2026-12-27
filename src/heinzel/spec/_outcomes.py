"""How a change ended that hz can't be sure of (ADR 0197).

Between "done" and "failed" lies a third: it was handed over, and the answer got lost. Whoever calls that a failure
offers to do it again, and then a mail goes out twice. So it has an error of its own, and only a person repeats it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from typing import Final

from heinzel.spec._errors import HeinzelError

_SAYS_SO: Final = re.compile(r"\bmay (?:or may not )?have (?:happened|been|gone)\b", re.IGNORECASE)
_LATE: Final = frozenset({"ReadTimeout", "TimeoutExpired", "WriteTimeout"})
"""What programs and web clients call an answer that did not come in time, where it is no `TimeoutError`."""


class UnknownOutcomeError(HeinzelError):
    """A change was handed over, and nobody knows whether it was made."""

    code = "unsure"


def _late(error: BaseException | None) -> bool:
    """Whether it says that an answer did not come in time."""
    return isinstance(error, TimeoutError) or type(error).__name__ in _LATE


def nobody_knows(error: Exception) -> bool:
    """Whether an error says that its change may have been made all the same.

    It does by its kind, when the time was over before an answer came, or in a connector's words.
    """
    if isinstance(error, UnknownOutcomeError) or _late(error) or _late(error.__cause__):
        return True
    return isinstance(error, HeinzelError) and (
        getattr(error, "code", "") == "unsure" or _SAYS_SO.search(str(error)) is not None
    )


class SaidNo(str):
    """What a tool answered that says of itself that it did not work: the change was not made."""

    __slots__ = ()


__all__ = ["SaidNo", "UnknownOutcomeError", "nobody_knows"]
