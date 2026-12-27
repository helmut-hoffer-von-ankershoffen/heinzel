"""Says before each answer which pages of its own stand in this chat, and what hz reads them from (ADR 0238).

A Heinzel remembers what was said and not what it did, and among many tools it finds one only by looking for it. So
“keep it up to date” found it without the page and without the tool behind it.

Only words of hz stand here: an id, the name of a tool and an interval. A title, the name of a value or an argument may
repeat a stranger or something private. This line is told as hz's own, and the turn isn't marked as one that heard it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._artifact_models",
    "heinzel.modules.heinzel._artifact_pages",
    "heinzel.modules.heinzel._artifact_refresh",
    "heinzel.modules.heinzel._session_crud",
]

import contextlib
from typing import Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._artifact_journal import ArtifactJournal, Kept
from heinzel.modules.heinzel._artifact_models import Page
from heinzel.modules.heinzel._artifact_pages import how_often
from heinzel.modules.heinzel._artifact_refresh import interval_of
from heinzel.modules.heinzel._session_crud import SessionCrud

_MOST: Final = 3
"""The newest ones; of more nobody means one without its name."""


def pages_here(crud: SessionCrud, session: str, *, hears_all: bool) -> list[dict[str, str]]:
    """One line for the turn that begins now; none while no page of this Heinzel stands in its chat.

    `hears_all`: whether this turn may hear what was written after a read; else it is not told what a page reads.
    """
    with contextlib.suppress(HeinzelError, OSError):
        here = [each for each in ArtifactJournal(crud).kept(session) if "chat" in each.artifact.places]
        if said := [line for each in here[-_MOST:] if (line := _line(each, tells=hears_all or not each.repeats))]:
            newest = here[-1].artifact.artifact_id
            text = (
                f"hz: in this chat stands what you made with `widget`: {'; '.join(said)}. “It”, “the chart” or “the "
                f"page” is the newest, {newest}. To put it on Today, keep it up to date, or tell or alert your person "
                f"at a number, call widget with do=change and widget={newest} at once: hz itself reads those tools "
                "again, every hour if you say so, without you. So never ask where its numbers come from, and look for "
                "no other source. For a number per hour add to data the same tool with the arguments for hours."
            )
            return [{"role": "system", "text": text}]
    return []


def _line(kept: Kept, *, tells: bool) -> str:
    page = kept.artifact.shows
    if not isinstance(page, Page):
        return ""
    where = " and on Today" if "today" in kept.artifact.places else ""
    every = interval_of(page)
    goes_on = f"kept up to date {how_often(every)}" if every is not None else "not kept up to date yet"
    reads = [each.read.tool for each in page.data if each.read is not None] if tells else []
    of = f", its numbers from {' and '.join(dict.fromkeys(reads))}" if reads else ""
    return f"{kept.artifact.artifact_id}, a page below your answer{where}{of}, {goes_on}"


__all__ = ["pages_here"]
