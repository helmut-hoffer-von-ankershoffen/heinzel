"""What a Heinzel may use, as part of a sentence: "read your calendars" (ADR 0193, ADR 0196).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._job_models", "heinzel.modules.heinzel._job_place_models"]

from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._job_models import MayFolder, MayRead
from heinzel.modules.heinzel._job_place_models import MayTools

if TYPE_CHECKING:
    from collections.abc import Mapping

    from heinzel.modules.heinzel._job_models import Access, May

_READS: Final["Mapping[str, str]"] = {
    "work-items": "your issues",
    "mail": "your mail",
    "calendar": "your calendars",
    "documents": "your documents",
    "messages": "your chat messages",
}
"""As its page calls them (`jobs.access.*`)."""


def _one(may: "May") -> str:
    match may:
        case MayRead():
            answers = " and write answers that wait for your yes" if may.answers else ""
            return f"read {_READS.get(may.data, may.data)}{answers}"
        case MayFolder():
            return f"work in {may.folder} with your rights"
        case MayTools():
            does = " and prepare changes there that wait for your yes" if may.changes else ""
            return f"look things up in {may.name or may.place}{does}"


def access_words(access: "Access") -> str:
    """All of it in one part of a sentence: "in its jobs it may read your mail and read your calendars"."""
    if not access.may:
        return "in its jobs it uses nothing of yours"
    *most, last = [_one(may) for may in access.may]
    return f"in its jobs it may {', '.join(most)}{' and ' if most else ''}{last}"


__all__ = ["access_words"]
