"""What changed since a number, every Heinzel once and as it stands now: the row of the list, and what is beside it.

Read after it was told, so what is in here is at least as new as its number. Whoever asks gets what they may read
themselves: the row to whom the list is open, role, tags and open questions only to the person.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_limit",
    "heinzel.modules.heinzel._job_reader",
    "heinzel.modules.heinzel._levels",
    "heinzel.modules.heinzel._news_models",
    "heinzel.modules.heinzel._news_parts",
    "heinzel.modules.heinzel._note_book",
    "heinzel.modules.heinzel._one_row",
    "heinzel.modules.heinzel._outside_ask",
    "heinzel.modules.heinzel._own_ask",
    "heinzel.modules.heinzel._profile_ask",
    "heinzel.modules.heinzel._session_models",
    "heinzel.modules.heinzel._skill_ask",
    "heinzel.modules.heinzel._talk_ask",
    "heinzel.modules.heinzel._waiting_cards",
]

import logging
from collections.abc import Collection
from typing import TYPE_CHECKING, Final

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_limit import open_day_ask
from heinzel.modules.heinzel._job_reader import hides_a_run, is_the_owner
from heinzel.modules.heinzel._levels import HeinzelIntelligence
from heinzel.modules.heinzel._news_models import HeinzelNews, HeinzelNow
from heinzel.modules.heinzel._news_parts import PARTS
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._one_row import summary_of
from heinzel.modules.heinzel._outside_ask import open_outside_asks
from heinzel.modules.heinzel._own_ask import open_own_asks
from heinzel.modules.heinzel._profile_ask import open_profile_asks
from heinzel.modules.heinzel._session_models import SessionList, SessionSummary
from heinzel.modules.heinzel._skill_ask import open_skill_asks
from heinzel.modules.heinzel._talk_ask import open_talk_ask
from heinzel.modules.heinzel._waiting_cards import with_cards
from heinzel.services.core import _heinzel_news as told
from heinzel.services.core._logging import get_logger, log_event

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._session_crud import SessionCrud

log = get_logger("news")

_UNREAD: Final = (HeinzelError, OSError, ValueError)
_PRESSES: Final = 12
"""So many of the last changes of a profile are named: a window has fewer of its own on their way."""


def news_since(kernel: "Kernel", crud: "SessionCrud", number: int, only: Collection[str] | None = None) -> HeinzelNews:
    """What was told after `number`. `only`: of these Heinzels alone, for the answer of the press that changed them.

    An answer that has only some says 0 as its number: it knows nothing of the others, and must not say so.
    """
    root = kernel.resolve(CurrentUser).directory.parent
    newest, words = told.number(root), told.since(root, number)  # in this order: a word in between is in both
    if words is None and only is None:
        return HeinzelNews(number=newest, all=True)
    of = {word.session: word for word in words or ()}
    shared = of.pop("", None)
    if only is not None:
        of = {each: of.get(each) or told.Word(newest, each, PARTS) for each in dict.fromkeys(only)}
    return HeinzelNews(
        number=0 if only is not None else max([newest, *(word.number for word in words or ())]),
        heinzels=_as_they_stand(kernel, crud, list(of.values())),
        gone=[session for session in of if _is_gone(crud, session)],
        shared=list(shared.parts) if shared is not None and only is None else [],
    )


def _is_gone(crud: "SessionCrud", session: str) -> bool:
    """Whether this one was deleted for good, or is being deleted; not one that nobody here ever made."""
    try:
        return crud.repository.deletion_state(session) != "live"
    except _UNREAD:
        return False


def _as_they_stand(kernel: "Kernel", crud: "SessionCrud", words: "list[told.Word]") -> list[HeinzelNow]:
    if not words:
        return []
    heads, now = {head.session: head for head in crud.repository.heads()}, crud.clock()
    rows = dict[str, tuple[SessionSummary, HeinzelIntelligence, int]]()
    for word in words:
        if (head := heads.get(word.session)) is None:
            continue  # somebody else's, deleted, or one that is only being made
        try:
            if hides_a_run(crud, word.session):
                continue  # that a trigger was met tells where the person is, so no agent hears of that hour (ADR 0264)
            rows[word.session] = summary_of(crud, head, now), *crud.intelligence(word.session)
        except _UNREAD as exc:  # one that is damaged says so in the list; the others are told all the same
            log_event(log, "heinzel.news.unread", level=logging.WARNING, error_type=type(exc).__name__)
    counted = with_cards(SessionList(sessions=[row for row, *_ in rows.values()]), kernel)
    standing = {row.session_id: row for row in counted.sessions}
    person = is_the_owner(kernel.resolve(CurrentUser))
    tags = _tags(kernel) if person and standing else None
    return [
        HeinzelNow(
            number=word.number,
            parts=list(word.parts),
            now=standing[word.session],
            profile_revision=rows[word.session][2],
            intelligence=rows[word.session][1],
            role=_role(crud, word.session) if person else None,
            tags=None if tags is None else tags.get(word.session, []),
            asks=_asks(crud, word.session) if person else None,
            presses=_presses(crud, word.session),
        )
        for word in words
        if word.session in standing
    ]


def _presses(crud: "SessionCrud", session: str) -> list[str]:
    """The last requests whose change of the profile stands in its record, so a window knows its own as counted."""
    try:
        events = crud.repository.control_read(session).events
    except _UNREAD:
        return []
    made = [event.key for event in events if event.kind == "profile.updated" and event.key]
    return [key.removeprefix("profile-") for key in made[-_PRESSES:] if key.startswith("profile-")]


def _role(crud: "SessionCrud", session: str) -> str | None:
    try:
        return JobJournal(crud).standing(session).role
    except _UNREAD:
        return None


def _asks(crud: "SessionCrud", session: str) -> list[str] | None:
    """The questions that `jobs` lists, in its order; a test holds the two together."""
    try:
        now = JobJournal(crud).standing(session)
        if now.retired:
            return [ask.ask_id for ask in now.asks]
        one = [ask for each in (open_day_ask, open_talk_ask) if (ask := each(crud, session)) is not None]
        beside = [*open_own_asks(crud, session), *open_outside_asks(crud, session), *one]
        last = [*open_skill_asks(crud, session), *open_profile_asks(crud, session)]
        return [ask.ask_id for ask in [*now.asks, *beside, *last]]
    except _UNREAD:
        return None


def _tags(kernel: "Kernel") -> dict[str, list[str]] | None:
    """The tags on each page of this workspace, as the person sees them there."""
    try:
        book = NoteBook(kernel)
        with book.looking() as look:
            return {page.about: page.tags for page in look.pages() if page.workspace == book.folder.own}
    except _UNREAD:
        return None


__all__ = ["news_since"]
