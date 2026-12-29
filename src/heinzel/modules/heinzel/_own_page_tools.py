"""A web page that a Heinzel puts into its own schedule: whose word its address is, and the first look (ADR 0258).

An address goes out from this computer again and again, so it counts at once only where the person typed exactly this
one in the chat, and nothing private and no stranger's word is in the turn. Any other waits on the card of the schedule.

hz looks once before it keeps the entry: a page it can't read is refused in words, and what changes a minute later is
news already.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._own_looks",
    "heinzel.modules.heinzel._own_pages",
    "heinzel.modules.heinzel._page_address",
    "heinzel.modules.heinzel._page_fetch",
    "heinzel.modules.heinzel._page_text",
    "heinzel.modules.heinzel._typed_words",
]

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final
from urllib.parse import unquote, urlsplit

from heinzel import HeinzelError
from heinzel.modules.heinzel._own_looks import looks_of
from heinzel.modules.heinzel._own_models import ALL_DAY, OwnWhen
from heinzel.modules.heinzel._own_page_models import PAGE_EVERY, OwnPage, page_of
from heinzel.modules.heinzel._own_pages import PageNote, first_note, is_so, net
from heinzel.modules.heinzel._page_address import named_in, site_words
from heinzel.modules.heinzel._page_fetch import look
from heinzel.modules.heinzel._page_text import host_of
from heinzel.modules.heinzel._typed_words import typed_here

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._job_models import JobWhen
    from heinzel.modules.heinzel._own_looks import Looks
    from heinzel.modules.heinzel._own_times import Kept
    from heinzel.modules.heinzel._page_fetch import Page
    from heinzel.modules.heinzel._session_crud import SessionCrud

NOT_TYPED: Final = "your person did not type exactly this address here"


def look_times(clock: "JobWhen | None", said: Mapping[str, Any]) -> dict[str, Any]:
    """The times named for a page: hz looks every quarter of an hour when nobody said, and never more often."""
    times, every = dict(said), said.get("every_minutes")
    if not times.get("at") and (every or clock is None or not (clock.times or clock.every_minutes)):
        times["every_minutes"] = max(PAGE_EVERY, every or 0)
    has_hours = clock is not None and (clock.first is not None or bool(clock.times))
    if times.get("days") and not (times.get("at") or times.get("from") or has_hours):
        times |= {"from": ALL_DAY[0], "to": ALL_DAY[1]}  # days need hours
    return times


def as_typed(crud: "SessionCrud", session: str, when: OwnWhen, before: OwnWhen | None, *, sure: bool) -> OwnWhen | None:
    """The times with the page as its person typed it; None when a card has to ask them.

    `sure`: they watch this turn, and nobody else's words and nothing private are in it.
    """
    page, had = page_of(when), page_of(before)
    if page is None or (had is not None and had.address == page.address):
        return when
    mine = _in_their_words(crud, session, page) if sure else None
    return when.model_copy(update={"page": mine}) if mine is not None else None


def _in_their_words(crud: "SessionCrud", session: str, page: OwnPage) -> OwnPage | None:
    """The page as they typed it in this chat, at this computer; None when they never named exactly this address.

    A path tells more than its site, so the site alone is not enough. A letter that is large or small is theirs.
    """
    for words in typed_here(crud, session, at_home=True):
        for mine in named_in(words):
            if (host_of(mine), _place(mine)) == (host_of(page.address), _place(page.address)):
                return page.model_copy(update={"address": mine})
    return None


def _place(address: str) -> tuple[int | None, str]:
    parts = urlsplit(address)
    where = f"{parts.path}?{parts.query}" if parts.query else parts.path
    return parts.port, unquote(where).casefold().rstrip("/")


@dataclass(frozen=True, slots=True)
class FirstLook:
    """The times of an entry that counts at once, and what hz knows of its page as it begins."""

    when: OwnWhen
    note: PageNote | None = None
    words: str = ""
    """For the model, in hz's words alone."""
    looks: "Looks | None" = None
    """Where hz keeps it; None without a page."""

    def keep(self, each: "Kept", now: datetime) -> str:
        """Keep it for the entry as it stands now; what the model hears."""
        if self.looks is not None and self.note is not None:
            self.looks.knows(each, self.note, now)
        return f"{self.words} From now on hz looks by itself, without you, and wakes you only when it turns so.".strip()


def look_after_pause(
    kernel: "Kernel | None", crud: "SessionCrud", session: str, when: OwnWhen, now: datetime
) -> FirstLook:
    """Look at the page of an entry that goes on, for what turned so during its pause wakes nobody any more."""
    if kernel is None or (page := page_of(when)) is None:
        return FirstLook(when)
    found = look(page.address, net=net(), known=False, told=True)
    so = is_so(page, found)
    note = first_note(found, so, now) if found.state != "unknown" else PageNote(tried=now)
    words = f"{_seen(found, so=so)} What was different during the pause is not told any more."
    return FirstLook(when, note, words, looks_of(kernel, crud, session))


def _seen(found: "Page", *, so: bool | None) -> str:
    if found.state != "up":
        return f"hz has just looked and can't open it now, for {found.why}. Say so."
    if so:
        return "hz has just looked, and it is so already: tell your person now. You wake when it turns so again."
    return "hz has just looked, and can read it."


def first_look(  # noqa: PLR0913, PLR0917 - whose page, and how it stood
    kernel: "Kernel | None",
    crud: "SessionCrud",
    session: str,
    when: OwnWhen,
    each: "Kept | None",
    now: datetime,
    *,
    sure: bool,
) -> FirstLook | None:
    """Look at its page once, before the entry counts; None when a card has to ask for the address first.

    Where only the times change, hz knows the page already. `sure`: as in `as_typed`.

    Raises:
        HeinzelError: If hz can't look at this page, or can't read what it has to compare.
    """
    typed = as_typed(crud, session, when, each.entry.when if each is not None else None, sure=sure)
    if typed is None or kernel is None or (page := page_of(typed)) is None:
        return FirstLook(typed) if typed is not None else None
    looks = looks_of(kernel, crud, session)
    if each is not None and page_of(each.entry.when) == page:
        return FirstLook(typed, looks.note(each), "", looks)
    found, site = look(page.address, net=net(), known=False, told=True), site_words(page.address)
    if found.state == "unknown" or (found.state == "closed" and page.turns not in {"down", "up"}):
        msg = f"Not kept: hz has just looked at {site}, and {found.why}. Say so to your person"
        raise HeinzelError(msg)
    so = is_so(page, found)
    if so is None and found.state == "up" and page.turns != "changed":
        msg = f"Not kept: {site} is so long that hz can't tell whether these words are gone. Take changed instead"
        raise HeinzelError(msg)
    return FirstLook(typed, first_note(found, so, now), _seen(found, so=so), looks)


__all__ = ["NOT_TYPED", "FirstLook", "as_typed", "first_look", "look_after_pause", "look_times"]
