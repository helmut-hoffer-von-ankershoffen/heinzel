"""One Undo button under an answer, where "undo" can't be said (ADR 0220).

Once a stranger's words are in a chat, no words take anything back there, for a page could ask for it. Then hz puts one
button under the answer: for a change it finds in its own records, in its own words, and never for one whose Undo gives
a Heinzel more than it has now. What stands on it is worked out anew each time the page asks and again at the press,
and the press is the page's own Undo: it leaves no message, so nobody takes it for words of the person.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._card_done",
    "heinzel.modules.heinzel._changes",
    "heinzel.modules.heinzel._commands",
    "heinzel.modules.heinzel._crew_undo",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._undo_names",
    "heinzel.modules.heinzel._undo_words",
]

import contextlib
import hashlib
import json
import unicodedata
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._card_done import cards_done
from heinzel.modules.heinzel._change_models import UndoHere
from heinzel.modules.heinzel._changes import Changes
from heinzel.modules.heinzel._commands import Commands
from heinzel.modules.heinzel._crew_undo import Lasts, meant, which_one
from heinzel.modules.heinzel._job_records import OFFERED, RETIRED
from heinzel.modules.heinzel._undo_names import naming
from heinzel.modules.heinzel._undo_words import WORDS, says

if TYPE_CHECKING:
    from collections.abc import Callable

    from pydantic import JsonValue

    from heinzel import Kernel, SessionEvent
    from heinzel.modules.heinzel._change_models import ChangePart
    from heinzel.modules.heinzel._crew_undo import Last
    from heinzel.modules.heinzel._session_crud import SessionCrud

_NAME: Final = 40
_LOOKED_AT: Final = 50
_BY_BUTTON: Final = "undo-offered-"
_SENT_AWAY: Final = f"lifecycle-{_BY_BUTTON}"
"""How the record begins with which this button retired one."""
_NO_SIGN: Final = frozenset({"Cc", "Cf", "Co", "Cs", "Cn"})
_STANDS: Final = (
    "That change still counts, for nothing was taken back now, and hz puts no Undo button for it here. Tell your "
    "person both, and that they can take it back in the app, inside the Heinzel, under Done: every change stands there"
)
_ON_ITS_CARD: Final = (
    "That change still counts, for nothing was taken back now, and hz puts no second button for it here. Tell your "
    "person both, and that “Undo” stands on the card above in this chat, where they said yes to it"
)
_NOTHING: Final = "Nothing was changed here that can be taken back. Say so"
_ALREADY: Final = "What was done here last was an Undo, and it worked: that change is undone already. "
"""What the model hears first when nothing was done here since; without it, it says that the change still counts."""
_NO_MORE: Final = (
    "Nothing more was taken back now. Say in one short sentence that it is undone already and how it is again. What "
    "was done before that they can take back in the app, inside the Heinzel, under Done"
)
_BEFORE_IT: Final = "Say that first; what follows is about the change before it. "
_ABOUT_YOU: Final = "This is about you, so say “I” and “my”, never your own name."
_LOOK_AGAIN: Final = "This is not what you saw, so nothing was undone; look again"


def named(name: str) -> str:
    """A Heinzel's name for the button: one short line without signs that nobody sees."""
    seen = "".join(" " if each.isspace() else each for each in name if each.isspace() or _is_seen(each))
    line = " ".join(seen.split())
    return (f"{line[: _NAME - 1]}…" if len(line) > _NAME else line) or "This Heinzel"


def _is_seen(sign: str) -> bool:
    return unicodedata.category(sign) not in _NO_SIGN


def gives_no_more(last: "Last") -> bool:
    """Whether a Heinzel has no more after this Undo than now: no job that runs again, no time, nobody back at work."""
    change = last.change
    if change is None:
        return last.did == "made"
    if change.undo is None or change.undo.also:  # something came after it, so this is not the last of it
        return False
    if change.kind != "changed":
        return change.kind == "made" and (change.job_id or change.entry_id) is not None
    if change.entry_id is not None or not change.undo.result:
        return False
    return all(_no_more(part) for part in change.undo.result)


def _no_more(part: "ChangePart") -> bool:
    """Whether one thing put back is no more than now; `part`: as it is, and as it will be."""
    return part.what in WORDS or (part.what == "state" and part.was == "on" and part.now != "on")


def _is_look(last: "Last") -> bool:
    """Whether it changed a look and nothing else: only then does it tell nobody anything that its words fit."""
    undo = last.change.undo if last.change is not None else None
    return undo is not None and bool(undo.result) and all(part.what.startswith("look") for part in undo.result)


class UndoButtons:
    """The button of one chat, from the records of it."""

    def __init__(self, crud: "SessionCrud", session: str, *, hears_all: bool = True) -> None:
        """`session`: the Heinzel whose chat this is; `hears_all`: whether its model may hear what came from a read."""
        self._crud, self._session, self._hears_all = crud, session, hears_all
        self._lasts = Lasts(crud, session)

    def _here(self) -> "list[Last]":
        """What was done or pressed in this chat and still stands; nothing the person did on a page."""
        return [
            each
            for each in self._lasts.here()
            if each.session != self._session
            or (
                each.change is not None
                and each.change.by == "heinzel"
                and (each.change.turn_id is not None or each.change.asked)  # a pressed card has no turn
            )
        ]

    def _undone_at(self) -> "datetime | None":
        """When something that was done here was taken back for the last time, also by this button from another one."""
        found = [self._lasts.undone_at]
        with contextlib.suppress(HeinzelError, OSError, ValueError):
            event = self._offer()
            other, change = (
                (str(event.data.get(each)) for each in ("other", "change")) if event is not None else ("", "")
            )
            if other and other != self._session:
                found += [
                    each.at for each in Changes(self._crud, other).seen(_LOOKED_AT).changes if change in each.undoes
                ]
                theirs = self._crud.repository.control_read(other).events
                found += [
                    each.ts for each in theirs if each.kind == RETIRED and (each.key or "").startswith(_SENT_AWAY)
                ]
        return max(filter(None, found), default=None)

    def _offer(self) -> "SessionEvent | None":
        """The newest button that was put into this chat."""
        events = self._crud.repository.control_read(self._session).events
        return next((each for each in reversed(events) if each.kind == OFFERED and each.turn), None)

    def _may_stand(self, last: "Last") -> bool:
        """Whether a button may take this back: it gives no more than now, and no words that came from a read.

        Whoever asks for it here may be a stranger, and those could be a stranger's words. Then the person looks at them
        on the page first. What they had corrected still counts as such while a word of it was left.
        """
        if not gives_no_more(last) or last.back_from_a_read:
            return False
        change = last.change
        if change is None or change.undo is None or change.kind != "changed":
            return True  # it goes, so no words come back
        try:
            changes = Changes(self._crud, last.session)
            before = changes.before(change.change_id)
            strange = changes.written_after_a_read(before)
        except (HeinzelError, OSError, StopIteration, ValueError):
            return False
        if not before:
            return False  # nothing says whose words come back
        back = {part.what for part in change.undo.result}
        kinds = {"job"} if change.job_id is not None else {"role", "profile"}
        return not any(kind in kinds and of == (change.job_id or "") and what in back for (kind, of), what in strange)

    def offer(
        self, turn: str, words: str, given: set[str], heard: "Callable[[Last], str]", *, language: str = ""
    ) -> str:
        """Put a button under the answer of `turn` for the last change here, or for the one that is named.

        `given`: the changes hz has named in this turn, each with its Heinzel; only one of those can be named, and it
        grows with those the model hears of now. `heard`: a change in words this chat may hear. `language`: of the
        button for as long as it stands, by its English name.

        Raises:
            HeinzelError: If there is none; the text is for the model.
        """
        found = self._here()
        undone_at = self._undone_at()
        since = [each for each in found if undone_at is None or each.at > undone_at]
        already = _ALREADY if undone_at is not None and not since else ""
        named_ones = [each for each in found if each.key == words.strip() and _key(each) in given]
        last = next(iter(named_ones or meant(found, words, datetime.now(UTC), only_last=True)), None)
        if last is None:
            its = next(iter(meant(found, words, datetime.now(UTC)) if naming(words) else []), None)
            if (
                its is not None and _is_look(its) and not self._may_stand(its)
            ):  # known which one, and no button may stand
                raise HeinzelError(self._where(its))
            fine = [each for each in found if self._may_stand(each)]
            given.update(_key(each) for each in fine)
            if fine:
                raise HeinzelError(already + which_one(fine, heard, self._heard_name))
            raise HeinzelError(already + _NO_MORE if already else self._where(found[0]) if found else _NOTHING)
        if not self._may_stand(last):
            raise HeinzelError(already + _NO_MORE if already else self._where(last))
        with self._crud.repository.control_writer(self._session) as writer:
            data: dict[str, JsonValue] = {"other": last.session, "change": last.key, "language": language}
            writer.append(OFFERED, key=f"{turn}-undo", turn=turn, data=data)
        one = self._button(turn, last, language, self._heard_name(last))
        own = last.session == self._session
        return (
            f"{already}{_BEFORE_IT if already else ''}Nothing is undone yet. hz has put one Undo button right "
            f"below your answer: “{one.label}. {one.will_be}” "
            "Only your person can press it, and it says “Undo” in every language. Tell them in one short sentence that "
            f"they press “Undo” if they mean this, and never that it is undone. {_ABOUT_YOU if own else ''}".rstrip()
        )

    def _where(self, last: "Last") -> str:
        """Where the person takes this back themselves: on its card, if that stands in this chat with an Undo."""
        with contextlib.suppress(HeinzelError, OSError, ValueError):
            events = self._crud.repository.control_read(self._session).events
            here = [each for each in cards_done(self._crud, self._session, events) if each.turn_id and each.yes]
            if any(change.change_id == last.key and change.undo for each in here for change in each.changes):
                return _ON_ITS_CARD
        return _STANDS

    def seen(self) -> list[UndoHere]:
        """The newest button as it stands now; none once that is undone, or the same thing has changed since."""
        found = self._last()
        return [self._button(*found)] if found is not None else []

    def _last(self) -> "tuple[str, Last, str] | None":
        event = self._offer()
        if event is None:
            return None
        key = f"{event.data.get('other')} {event.data.get('change')}"
        last = next((each for each in self._here() if _key(each) == key), None)
        if last is None or not self._may_stand(last):
            return None
        return event.turn or "", last, str(event.data.get("language") or "")

    def _heard_name(self, last: "Last") -> str:
        return named(self._lasts.heard_name(last, hears_all=self._hears_all))

    def _button(self, turn: str, last: "Last", language: str, who: str = "") -> UndoHere:
        """What it says; `who`: how the model may hear the name, where the page shows it as it is."""
        on = says(last, who or named(last.name), own=last.session == self._session, language=language)
        what = [turn, last.session, last.key, on.label, on.will_be, on.done, self._newest(last)]
        digest = hashlib.sha256(json.dumps(what, ensure_ascii=False).encode()).hexdigest()
        return UndoHere(
            turn_id=turn, session_id=last.session, label=on.label, will_be=on.will_be, done=on.done, digest=digest
        )

    def _newest(self, last: "Last") -> str:
        changes = Changes(self._crud, last.session).seen(1).changes
        return changes[0].change_id if changes else ""

    def press(self, kernel: "Kernel", origin: str, turn: str, digest: str) -> None:
        """Take back what the button says, if it still says that.

        Raises:
            HeinzelError: If it is another one by now, or gone.
        """
        found = self._last()
        if found is None or (now := self._button(*found)).turn_id != turn or now.digest != digest:
            raise HeinzelError(_LOOK_AGAIN)
        last = found[1]
        if last.change is not None:
            Changes(self._crud, last.session, kernel).undo(last.change.change_id, [], newest=self._newest(last))
            return
        self._crud.retire(last.session, f"{_BY_BUTTON}{digest[:40]}", origin=origin)
        Commands(kernel, self._crud, last.session).end_all("retired")


def _key(last: "Last") -> str:
    return f"{last.session} {last.key}"


__all__ = ["UndoButtons", "gives_no_more", "named"]
