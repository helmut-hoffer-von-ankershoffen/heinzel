"""Watches, without any AI, what a Heinzel wants to be woken for: that it rains, that the Mac is on battery (ADR 0206).

Such an entry has a look every five minutes, and wakes the Heinzel when something turns from not so to so. What was so
when hz first looked wakes nobody, unless its hours of the day begin with it. What hz can't tell changes nothing. If the
Heinzel does something else at that moment, it wakes afterwards, and only if it is still so.

What hz saw last stands in a small file for each Heinzel, so that a restart of hz wakes nobody again. Each is woken in a
process of its own, so one file for all of them would lose what another one noted at that moment.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._own_journal",
    "heinzel.modules.heinzel._own_models",
    "heinzel.modules.heinzel._own_page_models",
    "heinzel.modules.heinzel._own_pages",
    "heinzel.modules.heinzel._senses_so",
]

import contextlib
import hashlib
import json
import pathlib
from datetime import datetime, time, timedelta
from typing import TYPE_CHECKING, Any, Final, cast

from heinzel import HeinzelError
from heinzel.modules.heinzel._own_journal import OwnJournal
from heinzel.modules.heinzel._own_models import ALL_DAY, LOOKS_EVERY
from heinzel.modules.heinzel._own_page_models import page_of
from heinzel.modules.heinzel._own_pages import PageNews, PageNote, heard, look_again, note_of, waits_until
from heinzel.modules.heinzel._senses_so import is_so

if TYPE_CHECKING:
    from collections.abc import Callable

    from heinzel import Kernel
    from heinzel.modules.heinzel._own_times import Due, Kept
    from heinzel.modules.heinzel._session_crud import SessionCrud

_FOLDER: Final = "own-looks"
_FORGOTTEN: Final = timedelta(days=60)

type _Seen = dict[str, Any]
"""`of`: since when the entry stands as it does; `at`: the last look; `waits`: it was not so, so the next so wakes.

`page`: what hz knows of its page (`_own_pages`), for an entry that has one; `what`: a print of what it waits for."""
_TOLD_NOTHING: Final = frozenset({"failed", "skipped"})
_NEXT_PAGE: Final = timedelta(minutes=1)


class Looks:
    """What hz saw when it last looked for one Heinzel. The background service writes it, and a wish about a page."""

    def __init__(
        self,
        kernel: "Kernel",
        session: str,
        *,
        there: "Callable[[], bool]",
        outcome: "Callable[[str], str]" = lambda _run: "failed",
    ) -> None:
        """Nothing is read yet.

        `there`: whether this Heinzel is not being deleted for good; `outcome`: how one of its runs stands.
        """
        self._kernel, self._there, self._outcome = kernel, there, outcome
        self._path = kernel.settings.state_dir / _FOLDER / f"{session}.json"
        self.again: datetime | None = None
        """When hz has to look at a page once more before the next of its times."""
        self._opened = False

    def ripe(self, due: "list[Due]", now: datetime) -> "list[Due]":
        """Those whose time has come, and of those that wait for something the ones for which it has turned so."""
        return [
            its
            for its in due
            if (self._has_news(its, now) if page_of(its.kept.entry.when) else its.kept.entry.when.it_is is None)
            or self._turned(its.kept, now)
        ]

    def woke(self, each: "Kept", now: datetime) -> None:
        """It has been so for this Heinzel; it must stop being so before it wakes it again."""
        seen = self._read()
        self._write(seen | {each.entry.entry_id: {"of": _of(each), "at": now.isoformat(), "waits": False}}, now)

    # A page ----------------------------------------------------------------------------------------------------------

    def tells(self, each: "Kept", run: str, now: datetime) -> PageNews | None:
        """The news of its page that this run tells; they stay in the record until it has ended (`ended`)."""
        note = self.note(each)
        if note.news is not None:
            self.knows(each, note.model_copy(update={"run": run}), now)
        return note.news

    def ended(self, entry: str, run: str, outcome: str, now: datetime) -> None:
        """The run that told the news of this entry is over; only one that got somewhere has told them.

        The times may be others by now, for a run may change them, so this goes by the run alone.
        """
        seen = self._read()
        if (last := seen.get(entry)) is None or (note := note_of(last.get("page"))).run != run or not run:
            return
        note = note.model_copy(update={"run": ""}) if outcome in _TOLD_NOTHING else heard(note)
        self._write(seen | {entry: last | {"at": now.isoformat(), "page": note.model_dump(mode="json")}}, now)

    def knows(self, each: "Kept", note: PageNote, now: datetime) -> None:
        """Keep what hz knows of the page of an entry."""
        record: _Seen = {"of": _of(each), "at": now.isoformat(), "page": note.model_dump(mode="json")}
        record["what"] = _print_of(each)
        self._write(self._read() | {each.entry.entry_id: record}, now)

    def note(self, each: "Kept") -> PageNote:
        """What hz knows of the page of an entry; nothing yet where its times or its pause are others since.

        After a yes on a card nobody has said how the page is, so what is so already at the first look is news. If the
        card changed only the times, hz knows the page already.
        """
        last = self._read().get(each.entry.entry_id)
        if last is not None and (
            last.get("of") == _of(each) or (each.standing.by_card and last.get("what") == _print_of(each))
        ):
            return note_of(last.get("page"))
        return PageNote(so=False, unheard=True) if each.standing.by_card else PageNote()

    def _has_news(self, its: "Due", now: datetime) -> bool:
        """Look at its page if one of its times has come since the last look; one page at a time, for each takes long.

        News that nobody has heard yet needs no second look before the next of its times.
        """
        page, note, entry = page_of(its.kept.entry.when), self.note(its.kept), its.kept.entry.entry_id
        if note.run:  # hz has ended before it could note how this run ended; the journal knows
            if (outcome := self._outcome(note.run)) == "running":
                return False
            self.ended(entry, note.run, outcome, now)
            note = self.note(its.kept)
        if page is None or (note.slot is not None and its.meant_for <= note.slot <= now):
            return note.news is not None
        if (until := waits_until(note, now) or (now + _NEXT_PAGE if self._opened else None)) is None:
            before = self._stands(entry)
            self._opened, note = True, look_again(page, note, its.meant_for, now)
            if self._stands(entry) != before:  # its wish was changed during the look, which can take a minute
                return False
            self.knows(its.kept, note, now)
            until = waits_until(note, now) if note.slot != its.meant_for else None
        if until is not None:
            self.again = min(until, self.again or until)
        return note.news is not None

    def _stands(self, entry: str) -> object:
        """For which times and pause of the entry the record is; None without one."""
        return self._read().get(entry, {}).get("of")

    # Something of the closed list -------------------------------------------------------------------------------------

    def _turned(self, each: "Kept", now: datetime) -> bool:
        condition = each.entry.when.it_is
        if condition is None:
            return False
        seen = self._read()
        last = seen.get(each.entry.entry_id)
        known = last if last is not None and last.get("of") == _of(each) else None
        waits = known is not None and known.get("waits") is True
        looked = datetime.fromisoformat(known["at"]) if known is not None else None
        if looked is not None and not waits and looked <= now < looked + timedelta(minutes=LOOKS_EVERY, seconds=-30):
            return False  # it was so a moment ago, and hz looks every few minutes
        waits = waits or _hours_began(each, looked or each.since, now)
        so = is_so(self._kernel, condition)
        if so is None:
            return False
        if so and waits:
            return True
        self._write(seen | {each.entry.entry_id: {"of": _of(each), "at": now.isoformat(), "waits": not so}}, now)
        return False

    def _read(self) -> dict[str, _Seen]:
        try:
            found = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(found, dict):
            return {}
        return {key: each for key, each in cast("dict[str, _Seen]", found).items() if _is_whole(each)}

    def _write(self, seen: dict[str, _Seen], now: datetime) -> None:
        fresh = {key: each for key, each in seen.items() if now - datetime.fromisoformat(each["at"]) < _FORGOTTEN}
        new = self._path.with_suffix(".new")
        if not self._there():
            return
        with contextlib.suppress(OSError):  # then the next look notes it
            self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            new.write_text(json.dumps(fresh), encoding="utf-8")
            pathlib.Path(new).replace(self._path)
        if not self._there():  # it was deleted meanwhile, and nobody would take the file away later
            for each in (new, self._path):
                each.unlink(missing_ok=True)


def looks_of(kernel: "Kernel", crud: "SessionCrud", session: str) -> Looks:
    """What hz saw for this Heinzel, for as long as there is one."""

    def there() -> bool:
        try:
            crud.repository.control_read(session)
        except HeinzelError:
            return False
        return True

    def outcome(run: str) -> str:
        try:
            return OwnJournal(crud).run(session, run).outcome
        except HeinzelError:
            return "failed"  # nothing says that it told anything

    return Looks(kernel, session, there=there, outcome=outcome)


def _is_whole(seen: object) -> bool:
    try:
        return datetime.fromisoformat(cast("_Seen", seen)["at"]).tzinfo is not None
    except (KeyError, TypeError, ValueError):
        return False


def _of(each: "Kept") -> str:
    """Since when the entry stands as it does: other times or an end of its pause begin anew."""
    pause = each.entry.pause
    return f"{each.standing.since.isoformat()} {pause.until.isoformat() if pause and pause.until else ''}"


def _print_of(each: "Kept") -> str:
    """What about which page; only a print, for the file shows no address."""
    page = page_of(each.entry.when)
    return hashlib.sha256(page.model_dump_json().encode()).hexdigest() if page is not None else ""


def _hours_began(each: "Kept", looked: datetime, now: datetime) -> bool:
    """Whether its hours of the day have begun since that look: what is so then is news, though it began earlier."""
    when, here = each.entry.when, now.astimezone()
    if when.first is None or when.last is None or when.first >= when.last or (when.first, when.last) == ALL_DAY:
        return False
    begins = datetime.combine(here.date(), time.fromisoformat(when.first)).astimezone()
    return looked < begins <= here


__all__ = ["Looks", "looks_of"]
