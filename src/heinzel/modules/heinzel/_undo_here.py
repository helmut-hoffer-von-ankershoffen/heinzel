"""What an "undo" in words takes back, and when its person is asked first (ADR 0220).

Three rules. A part that is named goes alone: "undo the glasses" leaves the blue shirt that came in the same answer.
Nothing goes along unsaid: where later changes of the same thing would go too, the Heinzel asks. And "undo that" never
reaches past what was done last: a limit, a topic, a note, the checklist, a skill or a mood has no Undo in words, so hz
says what it was and how it is taken back, before anything older goes.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_itself",
    "heinzel.modules.heinzel._artifact_refresh",
    "heinzel.modules.heinzel._changes",
    "heinzel.modules.heinzel._crew_named",
    "heinzel.modules.heinzel._crew_undo",
    "heinzel.modules.heinzel._job_limit",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._place_undo",
    "heinzel.modules.heinzel._skill_back",
    "heinzel.modules.heinzel._undo_names",
]

import contextlib
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._about_itself import LEFT_OUT
from heinzel.modules.heinzel._artifact_refresh import brought_back
from heinzel.modules.heinzel._changes import Changes
from heinzel.modules.heinzel._crew_named import plain
from heinzel.modules.heinzel._crew_undo import ALL_OF_IT, UNDO_ASKED, meant, part_name, take_back, unasked
from heinzel.modules.heinzel._job_limit import LIMIT, USUAL, day_limit, dollars
from heinzel.modules.heinzel._job_records import ANSWERED, ASKED, TAKEN
from heinzel.modules.heinzel._place_undo import remember
from heinzel.modules.heinzel._skill_back import UNDO_ASKED as SKILL_ASKED
from heinzel.modules.heinzel._undo_names import named_parts, naming, phrases, same

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence
    from datetime import datetime

    from pydantic import JsonValue

    from heinzel import SessionEvent
    from heinzel.kernel import Kernel
    from heinzel.modules.heinzel._change_models import Author
    from heinzel.modules.heinzel._crew_undo import Last, Lasts
    from heinzel.modules.heinzel._other_heinzels import Others
    from heinzel.modules.heinzel._session_crud import SessionCrud

_LIMIT: Final = "limit limits money dollar dollars budget grenze geld"
_ACCESS: Final = "access data zugriff daten"
_NO_UNDO: Final[dict[str, tuple[str, str, str]]] = {
    "tag:follow": ("who follows a topic was changed", "tag_follow puts that right", "topic follow following thema"),
    "tag:join": ("two tags were made one", "tag_join with `old` and `undo` brings the old one back", "tags stichworte"),
    "note:write": ("a note was written", "note_write with `note` and `undo` takes that back", "note notes notiz"),
    "note:delete": ("a note was deleted", "note_write with `note` and `undo` brings it back", "note notes notiz"),
    "todo": ("your checklist was changed", "todo with the points as they were puts that right", "checklist checkliste"),
    "skill:write": ("a skill was written", "skill_write with its `name` and `undo` takes that back", "skill skills"),
    "skill:retire": ("a skill was put away", "skill_write with its `name` and `undo` brings it back", "skill skills"),
    "mood:set": ("you said how you are", "mood_set says it anew", "mood laune stimmung"),
    "message:send": ("you wrote to another Heinzel", "what is sent can't be taken back", "message nachricht"),
}
"""The tools whose work stands in no list of changes: what each did, how it is taken back, and how people call it."""
_ON_THE_PAGE: Final = (
    "Nothing was taken back: a later change of the same thing would go too, and it was written after private data was "
    "read. Your person can look at it and take it back on the Heinzel's page in the app; say so"
)
_BY_ITSELF: Final = frozenset({"mood:set", "todo"})
"""What a Heinzel does beside an answer, so nobody means it with "undo that" when that answer did something else."""


class AskFirstError(HeinzelError):
    """Nothing is taken back before the person has answered; the text is for the model."""


@dataclass(frozen=True, slots=True)
class Beside:
    """Something that was done in this chat and has no Undo in words."""

    at: "datetime"
    turn: str
    tool: str
    what: str
    how: str
    names: str

    @property
    def line(self) -> str:
        """What it was, and how it is taken back."""
        return f"{self.what}, and undo doesn't reach that: {self.how}"


def _limited(events: "Sequence[SessionEvent]", at: int, usual: float) -> tuple[str, str, str]:
    now, was = (day_limit(events[:end], usual=usual).usd for end in (at + 1, at))
    said = [f"{dollars(usd)} a day" if usd is not None else "no limit" for usd in (now, was)]
    back = f"usd {was:g}" if was is not None else "no_limit"
    return (
        f"what your jobs may use in a day was set to {said[0]}",
        f"it was {said[1]} before, and day_limit with {back} brings that back or asks for it on a card",
        _LIMIT,
    )


def besides(crud: "SessionCrud", session: str, turn: str | None) -> "list[Beside]":
    """What was done in this chat before this `turn` without an Undo in words, the newest first."""
    events = crud.repository.control_read(session).events
    usual = getattr(crud.costs(), "jobs_day_max_usd", USUAL)
    access = {each.key for each in events if each.kind == ASKED and each.data.get("about") == "access"}
    open_turn, found = "", list[Beside]()
    for at, event in enumerate(events):
        tool, words = str(event.data.get("tool")), None
        if event.kind == "interactive.started":
            open_turn = event.key or ""
        elif event.kind == LIMIT:
            tool, words = "day:limit", _limited(events, at, usual)
        elif event.kind == TAKEN or (event.kind == ANSWERED and event.key in access and event.data.get("yes") is True):
            did = "allowed" if event.kind == ANSWERED else "taken back"
            tool = "access"
            words = f"what your jobs may use was {did}", "your person changes that on your page in the app", _ACCESS
        elif event.kind == "interactive.tool" and event.data.get("status") == "completed":
            heard_only = tool == "note:write" and not event.data.get("about")
            words = _NO_UNDO.get(tool) if not heard_only and event.data.get("proposed") is not True else None
        elif event.kind == SKILL_ASKED:  # a bare “undo” took the skill back or passed it over, and then asked
            found = [each for each in found if not each.tool.startswith("skill:")]
        if words is not None and (its := event.turn or open_turn) != turn:
            found.append(Beside(event.ts, its, tool, *words))
    return found[::-1]


class Settles:
    """Decides for one call what is taken back now."""

    def __init__(
        self,
        crud: "SessionCrud",
        session: str,
        turn: str | None,
        heard: "Callable[[Last], str]",
        name: "Callable[[Last], str]",
    ) -> None:
        """Whose chat it is, and in which `turn`; `heard` and `name`: a change and whose it is, as it may hear them."""
        self._crud, self._session, self._turn, self._heard, self._name = crud, session, turn, heard, name
        self._beside = besides(crud, session, turn)

    def of(self, lasts: "Lasts", words: str, message: str, last: "Sequence[Last]", asked: "list[Last]") -> "list[Last]":
        """What to take back.

        `last`: what the `words` of the call mean; `asked`: what the Heinzel had asked about right before the
        person's `message`.

        Raises:
            AskFirstError: If the person has to be asked first.
        """
        named = naming(words)
        if asked and not named:  # it is the answer to what the Heinzel asked, whatever came last
            asked = [self._as_meant(each) for each in asked]
            self._with_it(asked)  # their words may be a stranger's still
            return asked
        last = [self._as_meant(each) for each in self._named_alone(last, words)]
        if not last:
            self._nothing_here(named)
            return []
        newest = max(each.at for each in last)
        since = next((each for each in self._beside if each.at > newest and not _goes_with(each, last)), None)
        since = None if named else since
        with_it = self._with_it(last) if named else []
        known = {(each.session, each.key) for each in last} <= lasts.asked_about
        if known or not (unasked(last, words, message, lasts) or with_it or since):
            return last
        if since is not None:
            why = f"what was done here last is that {since.line}. Do that at once if they mean it"
        elif with_it:
            why = f"later changes of the same thing would go too: {'; '.join(dict.fromkeys(with_it))}"
        else:
            why = "the last thing here was an undo already"
        raise AskFirstError(self._ask(last, why))

    @staticmethod
    def _named_alone(last: "Sequence[Last]", words: str) -> "list[Last]":
        """What is meant, and of a change with several parts only those that are named."""
        if len(last) != 1 or last[0].parts or words.strip().removesuffix(f":{ALL_OF_IT}") == last[0].key:
            return [*last]
        return [replace(last[0], parts=named_parts(last[0].named, phrases(words)))]

    def _as_meant(self, last: "Last") -> "Last":
        """Where only parts of a change are meant, its Undo is that of these parts: what goes too, and what is then."""
        if not last.parts or last.change is None or last.change.undo is None:
            return last
        offer = Changes(self._crud, last.session).offer_part(last.change.change_id, last.parts)
        return replace(last, change=last.change.model_copy(update={"undo": offer}))

    def _nothing_here(self, named: set[str]) -> None:
        """Where no change is meant it may be something that has no Undo in words.

        Raises:
            HeinzelError: If it is; the text is for the model.
        """
        that = [e for e in self._beside if not named or any(same(a, b) for a in named for b in e.names.split())]
        if (one := next(iter(that), None)) is not None:
            msg = f"Nothing was taken back: it was done here that {one.line}. Do that if they mean it, else say it"
            raise HeinzelError(msg)

    def _with_it(self, last: "Sequence[Last]") -> list[str]:
        """The later changes that go too, in words this chat may hear; the turn is marked before a stranger's are told.

        Raises:
            HeinzelError: If this chat may not hear one of them, so that its person can't be asked about it here.
        """
        lines = list[str]()
        for each in last:
            if each.change is None or each.change.undo is None or not each.change.undo.also:
                continue
            strange = Changes(self._crud, each.session).after_reading()
            for ref in each.change.undo.also:
                later = {"line": ref.line, "after_reading": ref.change_id in strange}
                line = self._heard(replace(each, change=each.change.model_copy(update=later), parts=frozenset()))
                if line == LEFT_OUT:
                    raise HeinzelError(_ON_THE_PAGE)
                lines.append(line)
        return lines

    def _ask(self, last: "Sequence[Last]", why: str) -> str:
        """What the model hears where its person has to be asked; hz writes down that it was to ask, and about what."""
        if self._turn is not None:
            about: list[JsonValue] = [[each.session, each.key] for each in last]
            events = self._crud.repository.control_read(self._session).events
            before = [each for each in events if each.kind == UNDO_ASKED and each.turn == self._turn]
            if not before or before[-1].data.get("changes") != about:
                key = f"{self._turn}-undo-asked-{len(before)}"  # a turn that runs again may have to ask something else
                with self._crud.repository.control_writer(self._session) as writer:
                    writer.append(UNDO_ASKED, key=key, turn=self._turn, data={"changes": about})
        lines = "; ".join(f"{self._name(each)}: {self._heard(each)}" for each in last).rstrip(".")
        return (
            f"Nothing was taken back now: {why.rstrip('.')}. Done before it was: {lines}. Ask your person in one "
            "short sentence that names all of it whether that shall go too, and say what was done or undone last. Only "
            "when their next message wants it, call this again with `last` and no `name`"
        )

    def left_there(self, last: "Iterable[Last]") -> str:
        """What the same answer did that an "undo" does not take back, for the model to say; empty for nothing."""
        turns = {each.said_with for each in last} - {""}
        lines = [each.line for each in self._beside if each.turn in turns and each.tool not in _BY_ITSELF]
        return f" Not taken back, so say it: {'; '.join(dict.fromkeys(lines))}." if lines else ""


def which_parts(last: "Sequence[Last]", words: str, heard: "Callable[[Last], str]") -> str:
    """The parts of the one change whose key the model said where hz could not place its person's words.

    Else the model takes back all of a change of which only the dots were meant. Empty where there is nothing to choose.
    """
    if len(last) != 1 or last[0].parts or last[0].key != words.strip() or len(last[0].named) < _SEVERAL:
        return ""
    [one] = last
    hidden = heard(one) == LEFT_OUT
    says = {part.fine: f": {part.says}" if part.says and not hidden else "" for part in one.named}
    said = "; ".join(f"{one.key}:{fine} ({part_name(fine)}{words})" for fine, words in says.items())
    return (
        "Nothing was taken back yet, for that change did several things and hz can't tell which of them is meant. Call "
        f"this again with the first word of the one they named: {said}. Several are joined like "
        f"{one.key}:{'+'.join(part.fine for part in one.named[:2])}, and {one.key}:{ALL_OF_IT} is all of it. Can't you "
        "tell either, then ask your person which"
    )


_SEVERAL: Final = 2


def of_another(
    lasts: "Lasts", others: "Others", name: str, words: str, now: "datetime"
) -> "tuple[list[Last], list[Last], list[Last]]":
    """What there is of the one that is called so, what of it `words` mean, and what the person's answer is for."""
    found = [each for each in lasts.here() if plain(each.name) == plain(name)]  # a retired one is only there
    with contextlib.suppress(HeinzelError):
        found += lasts.of(others.named(name, "").session)
    found = list({(each.session, each.key): each for each in reversed(found)}.values())
    return found, meant(found, words, now, whom=True), lasts.asked(words, found)


def _goes_with(beside: Beside, last: "Sequence[Last]") -> bool:
    """Whether the Heinzel did it by itself in the very answer that is meant."""
    return beside.tool in _BY_ITSELF and beside.turn in {each.said_with for each in last}


def take_that_back(kernel: "Kernel | None", crud: "SessionCrud", last: "Last", by: "Author") -> None:
    """Undo one change, or only the parts of it that are meant, for `by`."""
    if last.change is None or last.change.undo is None:
        return
    if not last.parts:
        going = [each.change_id for each in last.change.undo.also]
        take_back(kernel, crud, last.session, last.change.change_id, going, by)
        return
    remember(kernel)
    Changes(crud, last.session, kernel).undo_part(last.change.change_id, last.parts, by)
    if kernel is not None:
        brought_back(kernel, crud, last.session, pressed=False)


__all__ = ["AskFirstError", "Beside", "Settles", "besides", "of_another", "take_that_back"]
