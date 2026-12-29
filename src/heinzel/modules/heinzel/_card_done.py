"""What came of each card and of each Undo button, worked out from hz's records at every read.

Nothing is kept for this: the question, the answer and the change each have a record already. So a window that was
closed, another one and a phone show the same result as the one where it was pressed, and none of them says that a hat
is blue once it is another one again. No and a yes that changed nothing have a result too.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._access_words",
    "heinzel.modules.heinzel._change_models",
    "heinzel.modules.heinzel._changes",
    "heinzel.modules.heinzel._crew_undo",
    "heinzel.modules.heinzel._job_models",
    "heinzel.modules.heinzel._look_words",
    "heinzel.modules.heinzel._older_in_memory",
    "heinzel.modules.heinzel._personal_profile",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._undo_words",
]

import contextlib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, cast

from pydantic import ValidationError

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._access_words import access_words
from heinzel.modules.heinzel._card_models import CardDone
from heinzel.modules.heinzel._change_models import UndoOffer
from heinzel.modules.heinzel._changes import PROFILE, Changes
from heinzel.modules.heinzel._crew_undo import Last
from heinzel.modules.heinzel._job_limit import LIMIT, LIMIT_ASKED, dollars
from heinzel.modules.heinzel._job_models import Access, HeinzelAsk
from heinzel.modules.heinzel._job_records import ANSWERED, ASKED, ENDED, JOB_ASKED, OFFERED, STARTED, facts_of
from heinzel.modules.heinzel._look_words import ACCESSORIES, PARTS
from heinzel.modules.heinzel._older_in_memory import profile_of
from heinzel.modules.heinzel._outside_ask import ASKED as HEARS_ASKED
from heinzel.modules.heinzel._own_ask import OWN_ASKED
from heinzel.modules.heinzel._personal_profile import PersonalProfile
from heinzel.modules.heinzel._profile_ask import ASKED as PROFILE_ASKED
from heinzel.modules.heinzel._session_crud import is_retired
from heinzel.modules.heinzel._skill_ask import ASKED as SKILL_ASKED
from heinzel.modules.heinzel._talk_ask import ASKED as TALK_ASKED
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._undo_words import says as button_says

if TYPE_CHECKING:
    from heinzel.modules.heinzel._card_models import About
    from heinzel.modules.heinzel._change_models import HeinzelChange
    from heinzel.modules.heinzel._session_crud import SessionCrud

MOST: Final = 20
"""So many results are told, the latest ones."""
UNDER: Final = "card.under"
"""A card was shown again under a later answer: it stands there now, and so does its result."""
_LOOKED_AT: Final = (50, 200)
"""Among so many changes a card's are looked for, and among more of them if they are not there."""
_ABOUT: Final[Mapping[str, "About | None"]] = MappingProxyType(
    {
        ASKED: None,  # the record says itself what it is about
        JOB_ASKED: None,
        OWN_ASKED: "wake",
        TALK_ASKED: "talk",
        LIMIT_ASKED: "day",
        SKILL_ASKED: "skill",
        HEARS_ASKED: "hears",
        PROFILE_ASKED: "profile",
    }
)
"""The kinds of the questions, and what each is about."""
_SENT_AWAY: Final = "lifecycle-undo-offered-"
"""How the record begins with which the Undo button retired a Heinzel it had made."""
_LOST: Final = (HeinzelError, OSError, ValidationError)


@dataclass(frozen=True, slots=True)
class _Asked:
    """A question and the answer it came with."""

    event: SessionEvent
    turn: str | None

    @property
    def about(self) -> "About":
        return _ABOUT[self.event.kind] or cast("About", str(self.event.data.get("about")))


def _asked(events: Iterable[SessionEvent]) -> dict[str, _Asked]:
    """Every question by its id, each with the turn that was open when it was written."""
    found, turns = dict[str, _Asked](), dict[str, None]()
    for event in events:
        if event.kind in {"interactive.started", STARTED} and event.key:
            turns[event.key if event.kind != STARTED else interactive_turn_id(event.key)] = None
        elif event.kind in {"message.replied", "interactive.abandoned", ENDED} and event.key:
            turns.pop(event.key if event.kind != ENDED else interactive_turn_id(event.key), None)
        elif event.kind in _ABOUT and event.key:
            own = event.data.get("by") == "person"  # written on its page, whatever its chat did meanwhile
            found[event.key] = _Asked(event, None if own else event.turn or next(reversed(turns), None))
        elif event.kind == UNDER and event.turn and (card := str(event.data.get("card") or event.key)) in found:
            found[card] = _Asked(found[card].event, event.turn)
    return found


def _seq(change: "HeinzelChange") -> int:
    return int(change.change_id.removeprefix("change-"))


def _said(change: "HeinzelChange") -> str:
    """Its line as part of a sentence."""
    line = change.line.rstrip(". ")
    return f"{line[:1].lower()}{line[1:]}"


class _Who:
    """One Heinzel as it stands today, with what changed about it; each is read once."""

    def __init__(self, crud: "SessionCrud", session: str, name: str = "") -> None:
        self._crud, self.session, self.name, self.look = crud, session, name or "This Heinzel", None
        self._changes, self._looked, self.retired, self.deleted = list["HeinzelChange"](), 0, False, False
        self.events = list[SessionEvent]()
        with contextlib.suppress(*_LOST):
            self.deleted = crud.repository.deletion_state(session) != "live"
        with contextlib.suppress(*_LOST):
            self.events = crud.repository.control_read(session).events
            self.retired = is_retired(self.events)
            profile = profile_of(crud, session, self.events)
            self.name, self.look = profile.name, profile.appearance

    @property
    def away(self) -> str:
        """Why nothing about it counts any more, as `CardDone.stands` says it; empty while it is there."""
        return "deleted" if self.deleted else "gone" if self.retired else ""

    def changes(self, wanted: "Iterable[str] | None" = None) -> "list[HeinzelChange]":
        """The latest changes, the newest first; those that are `wanted`, if it says which."""
        for limit in _LOOKED_AT:
            if self._looked < limit:
                with contextlib.suppress(*_LOST):
                    self._changes = Changes(self._crud, self.session).seen(limit).changes
                self._looked = limit
            if wanted is None or set(wanted) <= {each.change_id for each in self._changes}:
                break
        return self._changes if wanted is None else [each for each in self._changes if each.change_id in set(wanted)]

    def undoing(self, change: "HeinzelChange") -> "HeinzelChange | None":
        """The change that took this one back, if it still does."""
        return next((e for e in self.changes() if change.change_id in e.undoes and not e.undone), None)

    def holds(self, change: "HeinzelChange") -> bool:
        """Whether what it changed is still as it left it. Of its look only what it changed: a new shirt is no hat."""
        if change.job_id is None and change.entry_id is None and any(p.what in {"name", "look"} for p in change.parts):
            with contextlib.suppress(*_LOST, StopIteration):
                return self._still_worn(change)
        return change.undo is not None and not change.undo.also

    def _still_worn(self, change: "HeinzelChange") -> bool:
        saved = [event for event in self.events if event.kind == PROFILE]
        after = next(event for event in saved if event.seq == _seq(change))
        earlier = {event.seq for event in Changes(self._crud, self.session).before(change.change_id)}
        before = [event for event in saved if event.seq in earlier][-1:]
        was, then, now = (self._worn(event) for event in (*before, after, saved[-1]))
        return all(now[part] == value for part, value in then.items() if was[part] != value)

    def _worn(self, event: SessionEvent) -> dict[str, Any]:
        profile = PersonalProfile.model_validate(self._crud.read_body(self.session, event), strict=False)
        look = profile.appearance
        worn = {f"wears {each}": each in look.accessories for each in ACCESSORIES}
        return {"name": profile.name, **{part: getattr(look, part) for part in PARTS}, **worn}

    def stands(self, changes: "Sequence[HeinzelChange]") -> dict[str, str]:
        """Whether these changes still count, and what is to be said of them: `CardDone.stands` and `.says`."""
        left = [each for each in changes if not each.undone]
        says = "; ".join(_said(each) for each in left or changes)
        if self.away:
            return {"stands": self.away, "says": says}
        if left:
            return {"stands": "so" if all(map(self.holds, left)) else "changed", "says": says}
        back = [self.undoing(each) for each in changes]
        if any(each is None or not self.holds(each) for each in back):  # it is a third one by now
            return {"stands": "changed", "says": says}
        again = {each.change_id: _said(each) for each in back if each is not None}
        return {"stands": "undone", "says": "; ".join(again.values())}


class _Results:
    """The results of one chat."""

    def __init__(self, crud: "SessionCrud", session: str, events: Sequence[SessionEvent]) -> None:
        self._crud, self._session, self._events = crud, session, events
        self._known: dict[str, _Who] = {}

    def _who(self, session: str, name: str = "") -> _Who:
        if session not in self._known:
            self._known[session] = _Who(self._crud, session, name)
        return self._known[session]

    def all(self) -> list[CardDone]:
        """The latest ones, the oldest first."""
        asked = _asked(self._events)
        answers = [each for each in self._events if each.kind == ANSWERED and each.key in asked]
        buttons = [each for each in self._events if each.kind == OFFERED and each.turn]
        found = [done for each in answers[-MOST:] if (done := self._card(asked[each.key or ""], each)) is not None]
        found += [done for each in buttons[-MOST:] if (done := self._button(each)) is not None]
        return sorted(found, key=lambda each: each.at)[-MOST:]

    def _card(self, asked: _Asked, answer: SessionEvent) -> CardDone | None:
        """What a yes or a no has done; None for a record that says nothing of the kind, for the page shows the rest."""
        yes = answer.data.get("yes") is True
        with contextlib.suppress(*_LOST):
            who, more = self._yes(asked, answer) if yes else self._no(asked)
            said = {"turn_id": asked.turn, "yes": yes} | more
            return self._done(asked.event.key or "", answer, who, said, asked.about)
        return None

    @staticmethod
    def _done(ask: str, at: SessionEvent, who: _Who, more: dict[str, Any], about: "About") -> CardDone:
        return CardDone.model_validate(
            {
                "ask_id": ask,
                "kind": "card",
                "at": at.ts,
                "about": about,
                "session_id": who.session,
                "name": who.name,
                "look": who.look,
                **more,
            }
        )

    def _no(self, asked: _Asked) -> tuple[_Who, dict[str, Any]]:
        """Nothing was changed, and it stays so."""
        of = asked.event.data.get("job_id") if asked.about == "other" else None
        return self._who(str(of or self._session)), {"did": "nothing", "stands": "so"}

    def _yes(self, asked: _Asked, answer: SessionEvent) -> tuple[_Who, dict[str, Any]]:
        if isinstance(made := answer.data.get("made"), str):
            who = self._who(made)
            if who.deleted and (new := self._question(asked).heinzel) is not None:
                who.name = new.name  # its own record is empty; the question in this chat still has it
            return who, {"did": "made", "stands": who.away or "so"}
        if isinstance(other := answer.data.get("changed"), dict):
            who = self._who(str(other.get("session_id")), str(other.get("name") or ""))
            if other.get("retired") is True:
                return who, {
                    "did": "retired",
                    "stands": "deleted" if who.deleted else "so" if who.retired else "undone",
                }
            named = [str(each) for each in cast("list[object]", other.get("changes") or [])]
            return who, self._changed(who, who.changes(named), lost=len(named))
        own = self._who(self._session)
        if asked.about in {"job", "role", "wake", "talk"}:
            return own, self._changed(own, self._own_change(own, asked, answer))
        return own, {"did": "changed"} | self._beside(own, asked, answer)

    @staticmethod
    def _changed(who: _Who, changes: "list[HeinzelChange]", *, lost: int = 0) -> dict[str, Any]:
        if not changes:  # it was so already; or the change is too old to be listed, and then nobody can say
            stands = "changed" if lost else "so"
            return {"did": "changed" if lost else "nothing", "stands": "deleted" if who.deleted else stands}
        return {"did": "changed", "changes": changes, **who.stands(changes)}

    @staticmethod
    def _own_change(own: _Who, asked: _Asked, answer: SessionEvent) -> "list[HeinzelChange]":
        """What a yes changed about this Heinzel itself, by the record that came with the answer."""
        if asked.about == "talk":  # it is written right after the answer, under a key of its own
            found = [each.seq for each in own.events if each.key == f"talk-{asked.event.key}"]
            return own.changes([f"change-{each}" for each in found]) if found else []
        event = asked.event

        def is_it(change: "HeinzelChange") -> bool:
            if not change.asked or not event.seq < _seq(change) < answer.seq:
                return False
            if asked.about == "role":
                return any(part.what == "role" for part in change.parts)
            of = change.job_id if asked.about == "job" else change.entry_id
            return of is not None and of == event.data.get("job_id" if asked.about == "job" else "entry_id")

        return [each for each in own.changes() if is_it(each)][:1]

    def _question(self, asked: _Asked) -> HeinzelAsk:
        """The question as it was written."""
        return HeinzelAsk.model_validate(self._crud.read_body(self._session, asked.event))

    def _beside(self, own: _Who, asked: _Asked, answer: SessionEvent) -> dict[str, str]:
        """What has no change in the list: the day of its jobs, what it may use, a skill, an outside agent."""
        event, stands = asked.event, True
        match asked.about:
            case "day":
                usd = event.data.get("usd")
                limit = f"its jobs may use up to {dollars(float(str(usd)))} a day" if usd is not None else ""
                limit = "there is no limit for its jobs" if event.data.get("no_limit") else limit
                on = "its jobs went on that day" if event.data.get("go_on") else ""
                says = "; ".join(filter(None, [limit, on]))
                stands = not limit or not any(e.kind == LIMIT and e.seq > answer.seq for e in self._events)
            case "access":
                says = access_words(self._question(asked).access or Access())
                newest = facts_of(self._events).access
                stands = newest is not None and newest.key == event.key
            case "skill":
                says = f"the skill “{event.data.get('skill')}”"
                says += " is in the trash for 30 days" if event.data.get("did") == "retire" else ""
            case "hears":
                says = "it may hear this"
            case "profile":
                says = "your profile, for every Heinzel"
            case _:  # a kind that came later: rather nothing than something untrue
                says = ""
        return {"says": says, "stands": own.away or ("so" if stands else "changed")}

    # The Undo button --------------------------------------------------------------------------------------------------

    def _button(self, offered: SessionEvent) -> CardDone | None:
        """What the button hz put under an answer has done; None while nobody pressed it."""
        who, key = self._who(str(offered.data.get("other"))), str(offered.data.get("change"))
        by: HeinzelChange | None = None
        if key == "made":
            pressed = next((each for each in who.events if (each.key or "").startswith(_SENT_AWAY)), None)
            stands = {"did": "retired", "stands": "so" if who.retired else "undone"}
        else:
            by = next((each for each in who.changes() if key in each.undoes and each.by == "person"), None)
            pressed = next((each for each in who.events if by is not None and each.seq == _seq(by)), None)
            stands = {"did": "changed", "stands": who.stands([by])["stands"]} if by is not None else {}
        if pressed is None or self._shown_at(pressed) is not offered:
            return None
        more = {"kind": "undo", "turn_id": offered.turn, "yes": True, "changes": [by] if by is not None else []}
        says = self._after_it(offered, who, by) if stands["stands"] == "so" else ""
        return self._done(offered.key or "", pressed, who, {**more, **stands, "says": says}, "undo")

    def _shown_at(self, pressed: SessionEvent) -> SessionEvent | None:
        """The button that stood in this chat then: only the newest one does."""
        before = (each for each in self._events if each.kind == OFFERED and each.turn and each.ts <= pressed.ts)
        return max(before, key=lambda each: each.seq, default=None)

    def _after_it(self, offered: SessionEvent, who: _Who, by: "HeinzelChange | None") -> str:
        """The button's own sentence for after the press; empty for no more than “Undone”."""
        change = None
        if by is not None:  # what the Undo has made different is what the button had promised
            kind = "made" if by.kind == "removed" else "changed"
            change = by.model_copy(update={"undo": UndoOffer(result=by.parts), "kind": kind})
        last = Last(offered.ts, who.session, who.name, "made" if change is None else "changed", change)
        with contextlib.suppress(HeinzelError, KeyError, ValueError):
            own, language = who.session == self._session, str(offered.data.get("language") or "")
            return button_says(last, who.name, own=own, language=language).done
        return ""


def cards_done(crud: "SessionCrud", session: str, events: Sequence[SessionEvent]) -> list[CardDone]:
    """What came of the latest cards and Undo buttons of this chat, the oldest first; `events`: its journal."""
    return _Results(crud, session, events).all()


__all__ = ["MOST", "UNDER", "cards_done"]
