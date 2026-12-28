"""How full a chat is: what its next question takes along of it, and what that costs (ADR 0203).

It goes by what the next turn itself goes by (`_interactive_turn.py`): the same room for the talk, the same newest
messages, the same summary before them. How many tokens that is follows from the last request, which the AI has counted
(`_context_meter.py`). Before the first answer nobody has counted, and hz says that it guesses.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_itself",
    "heinzel.modules.heinzel._beside",
    "heinzel.modules.heinzel._context_had",
    "heinzel.modules.heinzel._context_kept",
    "heinzel.modules.heinzel._instruction_kept",
    "heinzel.modules.heinzel._instruction_turn",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._never_answered",
    "heinzel.modules.heinzel._person_profile",
    "heinzel.modules.heinzel._skill_tools",
    "heinzel.modules.heinzel._summed_ahead",
    "heinzel.modules.heinzel._talk_length",
    "heinzel.modules.heinzel._thing_journal",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_history",
    "heinzel.modules.heinzel._turn_pace",
    "heinzel.modules.heinzel._turn_talk",
]

import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import PurePath
from typing import TYPE_CHECKING, Any, Final, cast

from heinzel import SessionEvent
from heinzel.modules.heinzel._about_itself import about_itself
from heinzel.modules.heinzel._beside import BESIDE
from heinzel.modules.heinzel._context_had import FORM, Had, had_by
from heinzel.modules.heinzel._context_kept import (
    ANSWERING,
    CLAUDE_WINDOW,
    OWN,
    Measured,
    Place,
    files_again,
    goes_along_for,
    last_kept,
)
from heinzel.modules.heinzel._context_models import ChatContext, ContextItem, ContextPart, Kind, TalkLength, What
from heinzel.modules.heinzel._instruction_kept import InstructionBook
from heinzel.modules.heinzel._instruction_turn import ROOM, folders_line
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._never_answered import answerable
from heinzel.modules.heinzel._person_profile import BEGINS as PROFILE
from heinzel.modules.heinzel._person_profile import profile_line
from heinzel.modules.heinzel._skill_tools import skills_line
from heinzel.modules.heinzel._summed_ahead import in_use
from heinzel.modules.heinzel._talk_length import LENGTHS, chosen_length
from heinzel.modules.heinzel._thing_journal import ThingJournal
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_history import (
    ADDED,
    RUN_BEGAN,
    RUN_WROTE,
    Told,
    kept_summary,
    messages_before,
    newest_that_fit,
    older_part,
)
from heinzel.modules.heinzel._turn_pace import TurnPace, files_for, fitting
from heinzel.modules.heinzel._turn_talk import in_front

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._plugin_choice import PluginTurnChoice
    from heinzel.modules.heinzel._session_crud import SessionCrud

LISTED: Final = 20
"""So many things of a part are named."""
RESERVE: Final = 16_000
"""What stays free for the answer itself, in tokens."""
_RATE: Final = 0.3
"""How many tokens one letter of a request is until the AI has counted: hz's rules, tools and talks came to that."""
_RULES: Final = 7_000
_TOOLS: Final = (21, 17_000)
"""How long hz's own part is until a first request was measured: its rules, how many tools, and how long those are."""
_BY_KEY: Final = timedelta(minutes=5)
_BY_PLAN: Final = timedelta(hours=1)
"""How long an AI keeps what it has read."""
_CLAUDE: Final = "claude-code"
_LEAST: Final = 4_000
"""A talk shorter than this has nothing to gain from a summary."""
_ITSELF: Final = '{"your_name"'
"""How the data begins that a Heinzel hears of itself (`_about_itself.py`)."""
_AS_SAID: Final = frozenset[Kind]({"talk", "around"})
"""The parts nobody can follow by size: the messages, and what hz said beside them."""
_ROLES: Final[dict[str, What]] = {"user": "yours", "assistant": "its"}


def _size(value: object) -> int:
    """How long it is among what the AI reads."""
    return len(json.dumps(value, ensure_ascii=False)) + 1


def _takes(value: object) -> int:
    """How much of the room for the talk it takes, as `newest_that_fit` counts it."""
    return len(json.dumps(value, ensure_ascii=True)) + 2


def first_unanswered(events: list[SessionEvent]) -> SessionEvent | None:
    """The oldest message that has neither an answer nor a word that it gets none."""
    ended = {event.key for event in events if event.kind in {"message.replied", "interactive.abandoned"}}
    asked = (event for event in events if event.kind == "message.accepted")
    return next((e for e in asked if interactive_turn_id(str(e.data.get("message_id"))) not in ended), None)


@dataclass(frozen=True, slots=True)
class Talk:
    """What the next question takes along of the talk, and what stands around it."""

    told: Told
    front: list[dict[str, str]]
    """What hz says before it."""
    room: int
    """What is left for the talk itself, in bytes of JSON."""
    earlier: list[SessionEvent]

    @property
    def length(self) -> int:
        """How much of the room the talk takes."""
        return sum(_takes(entry) for entry in self.told.entries)


def talk_of(
    crud: "SessionCrud", session: str, events: list[SessionEvent], room: int, kernel: "Kernel | None" = None
) -> Talk:
    """The talk as the next turn hears it; while an answer is being written, as that turn has heard it.

    `kernel`: what knows the profile, the skills and the folders; without one the talk hears nothing of them.
    """
    upto = first_unanswered(events) or (events[-1].model_copy(update={"seq": events[-1].seq + 1}) if events else None)
    earlier = messages_before(events, upto, crud.repository.principal_id) if upto is not None else []
    front = in_front(
        profile_line(kernel),
        about_itself(crud, session, room),
        skills_line(kernel, session),
        folders_line(kernel, crud, session) if kernel is not None else None,
    )
    room = max(0, room - _takes(front))
    told = newest_that_fit(crud, session, events, earlier, room, kept_summary(crud, session, events))
    return Talk(told, front, room, earlier)


def can_sum_up(crud: "SessionCrud", session: str, events: list[SessionEvent], talk: Talk) -> bool:
    """Whether a summary now would make the talk shorter."""
    if talk.told.left_out:
        return True
    if talk.length < _LEAST:
        return False
    return older_part(crud, session, events, talk.earlier, talk.length, talk.told.summary) is not None


class _Parts:
    """Turns lengths into tokens, and things into parts: the largest first, but a talk in its own order."""

    def __init__(self, rate: float, *, every: bool = False) -> None:
        self._rate, self._every = rate, every
        self.all: list[ContextPart] = []

    def tokens(self, length: int) -> int:
        return round(length * self._rate)

    def item(self, what: What, length: int, **more: Any) -> ContextItem:  # noqa: ANN401 - fields of the item
        return ContextItem(what=what, tokens=self.tokens(length), **_known(more))

    def add(self, kind: Kind, items: Iterable[ContextItem]) -> int:
        """Keep the part unless it is empty; how many tokens it takes."""
        found = list(items)
        ordered = sorted(found, key=lambda item: item.tokens, reverse=True)
        tokens = sum(item.tokens for item in ordered)
        if ordered:
            listed = ordered if self._every else ordered[:LISTED]
            if kind in _AS_SAID:
                listed = [each for each in found if any(each is one for one in listed)]
            self.all.append(ContextPart(kind=kind, tokens=tokens, items=listed, more=len(ordered) - len(listed)))
        return tokens


def _known(more: dict[str, Any]) -> dict[str, Any]:
    """What this item can hold: an hz that updated itself still has the class it started with (ADR 0180)."""
    return {name: value for name, value in more.items() if name in ContextItem.model_fields}


def _what(role: str) -> What:
    return "run" if role in {RUN_BEGAN, RUN_WROTE} else _ROLES.get(role, "its")


def _of_the_talk(parts: _Parts, told: Told) -> list[ContextItem]:
    held = told.held
    before = told.entries[: len(told.entries) - len(held)]
    items = [
        parts.item("summary", _size(entry), can="see-notes", ref="summary")
        if entry["role"] == "summary_of_older_messages"
        else parts.item("note", _size(entry))
        for entry in before
    ]
    for event, entry in zip(held, told.entries[len(before) :], strict=True):
        message = event.data.get("message_id")
        said = {"id": message if isinstance(message, str) else None, "seq": event.seq, "ref": f"message:{event.seq}"}
        words = {name: value for name, value in entry.items() if name not in {"things", BESIDE}}
        items.append(parts.item(_what(entry["role"]), _size(words), **said))
    return items


def _around(parts: _Parts, told: Told) -> list[ContextItem]:
    """What hz said beside those messages of its surroundings and of how it is."""
    held = told.held
    return [
        parts.item("around", length, id=event.data.get("message_id"), seq=event.seq, ref=f"beside:{event.seq}")
        for event, entry in zip(held, told.entries[len(told.entries) - len(held) :], strict=True)
        if (length := sum(map(_size, entry.get(BESIDE, ()))))
    ]


def _files(  # noqa: PLR0913, PLR0917 - the chat, and what the last request held of its files
    parts: _Parts,
    crud: "SessionCrud",
    session: str,
    told: Told,
    waiting: SessionEvent | None,
    held: dict[str, int],
) -> list[ContextItem]:
    """The files of those messages, with what the last request `held` of them; the others are only named."""
    asked = cast("list[str]", waiting.data.get("things", [])) if waiting is not None else []
    given = dict.fromkeys([*(file for entry in told.entries for file in entry.get("things", ())), *asked])
    here = {thing.file: thing for thing in ThingJournal(crud, session).all()} if given else {}
    return [
        parts.item(
            "file",
            _size({"id": file, "kind": here[file].kind, "name": here[file].name}) + held.get(file, 0),
            id=file,
            name=here[file].name,
            can="remove",
            ref=f"file:{file}",
        )
        for file in given
        if file in here
    ]


def _asked_now(parts: _Parts, crud: "SessionCrud", session: str, waiting: SessionEvent | None) -> list[ContextItem]:
    """The message that has no answer yet: it stands behind the talk the AI hears."""
    if waiting is None:
        return []
    message = crud.read_message(session, waiting)
    said = {"id": message.id, "seq": waiting.seq, "ref": f"message:{waiting.seq}"}
    return [parts.item("yours", _size({"role": message.role, "text": message.text}), **said)]


def said_of_itself(front: Iterable[str]) -> dict[str, Any]:
    """What a Heinzel hears of itself, as data, among all that hz says before the talk."""
    for text in front:
        at = text.find(_ITSELF)
        if at >= 0 and not text.startswith(PROFILE):  # what a person wrote may look like it
            return cast("dict[str, Any]", json.loads(text[at:]))
    return {}


def with_instructions(crud: "SessionCrud", session: str, turn: str, length: int) -> tuple[list[dict[str, Any]], int]:
    """The instruction files an answer had, each with its length, and how much else its tools gave back."""
    book, items = InstructionBook(crud, session), list[dict[str, Any]]()
    for each in book.heard(turn) or []:
        size = min(len(book.text(each.digest) or ""), ROOM, length)
        length -= size
        items.append(
            {
                "length": size,
                "name": f"{PurePath(each.folder).name}/{each.path}",
                "ref": f"instructions:{each.digest}",
            }
        )
    return items, length


def _at_work(  # noqa: PLR0913, PLR0917 - the chat, its question, and what was measured
    parts: _Parts, crud: "SessionCrud", session: str, asked: SessionEvent, worked: int, rate: float
) -> list[ContextItem]:
    """What it read in this answer until now: the instruction files by name, and all else its tools gave back."""
    turn = interactive_turn_id(str(asked.data.get("message_id")))
    files, _ = with_instructions(crud, session, turn, round(worked / rate) if rate else 0)
    found = [parts.item("instructions", can="see-instructions", **each) for each in files]
    rest = max(0, worked - sum(each.tokens for each in found))
    return [*found, ContextItem(what="tool-answers", tokens=rest, **_known({"ref": "work"}))]


def _of_itself(parts: _Parts, crud: "SessionCrud", session: str, talk: Talk) -> list[ContextItem]:
    """What the Heinzel hears about itself: its role and its jobs, one by one."""
    rest = _size(talk.front)
    said = said_of_itself(note["text"] for note in talk.front)
    ids = {each.job.title: each.job.job_id for each in JobJournal(crud).standing(session).jobs} if said else {}
    found = (
        [parts.item("role", _size(said["you_are_there_for"]), can="change-role", ref="role")]
        if "you_are_there_for" in said
        else []
    )
    lengths = [_size(said.get("you_are_there_for", ""))] if found else []
    for at, job in enumerate(said.get("your_jobs", [])):
        lengths.append(_size(job))
        about = {"name": job["title"], "id": ids.get(job["title"]), "ref": f"job:{at}"}
        found.append(parts.item("job", lengths[-1], can="open-job", **about))
    if (profile := next((note for note in talk.front if note["text"].startswith(PROFILE)), None)) is not None:
        lengths.append(_size(profile))
        found.append(parts.item("profile", lengths[-1], can="change-profile", ref="profile"))
    if "other_heinzels" in said:
        lengths.append(_size(said["other_heinzels"]))
        found.append(parts.item("other-heinzels", lengths[-1], ref="others"))
    return [*found, parts.item("note", max(0, rest - sum(lengths)), ref="front")]


def _of_the_tools(parts: _Parts, places: Iterable[Place]) -> list[ContextItem]:
    """The tools that go along with every question."""
    return [
        parts.item("hz-tools", each.length, tools=each.tools, ref=f"place:{OWN}")
        if each.name == OWN
        else parts.item(
            "mcp-server",
            each.length,
            name=each.name,
            id=each.name,
            tools=each.tools,
            can="connection-settings",
            ref=f"place:{each.name}",
        )
        for each in places
        if each.length
    ]


def _of_the_rules(parts: _Parts, length: int, had: Had | None) -> list[ContextItem]:
    """The rules, and how an answer is handed over by itself, where hz knows how long that was."""
    form = had.form.length if had is not None and had.form is not None else 0
    if not 0 < form < length:
        return [parts.item("rules", length, ref="rules")]
    return [
        parts.item("rules", length - form, ref="rules"),
        parts.item("answer-form", form, ref=f"place:{FORM}"),
    ]


def _not_fetched(parts: _Parts, places: Iterable[Place]) -> list[ContextItem]:
    """The places the AI only hears of, with what their tools take once it fetches them; the largest first."""
    found = [
        ContextItem(
            what="mcp-server",
            tokens=0,
            name=each.name,
            id=each.name,
            tools=each.tools,
            on_demand=True,
            waits=parts.tokens(each.waits) if each.waits is not None else None,
            can="connection-settings",
            **_known({"ref": f"place:{each.name}"}),
        )
        for each in places
        if not each.length
    ]
    return sorted(found, key=lambda item: item.waits or 0, reverse=True)


def _price(choice: "PluginTurnChoice | None", again: int, kept: int) -> float | None:
    """What reading so many tokens costs: again from the cache, and anew into it."""
    if choice is None or choice.source.billing == "plan":
        return None
    from pydantic_ai.messages import ModelResponse  # noqa: PLC0415 - a heavy import, only where a key pays
    from pydantic_ai.usage import RequestUsage  # noqa: PLC0415

    from heinzel.services.ai._spent import list_price  # noqa: PLC0415

    usage = RequestUsage(input_tokens=again + kept, cache_read_tokens=again, cache_write_tokens=kept)
    usd = list_price(ModelResponse(parts=[], usage=usage, model_name=choice.offer.id), choice.source.prices)
    return None if usd is None else round(usd, 6)


def _answers_next(seen: Measured, choice: "PluginTurnChoice | None") -> bool:
    """Whether the AI that was measured is the one that is chosen now: another has its own room, and nothing cached."""
    if choice is None:
        return seen.access in {None, _CLAUDE}
    return (seen.asked or seen.model) == choice.offer.id and seen.access in {None, choice.source.name}


def context_of(  # noqa: PLR0913 - the chat, and what answers it next
    crud: "SessionCrud",
    session: str,
    room: int,
    choice: "PluginTurnChoice | None",
    *,
    known: bool = True,
    every: bool = False,
    kernel: "Kernel | None" = None,
) -> ChatContext:
    """How full the AI's memory of this chat is; `room`: how much of the talk goes along, `choice`: a plugin's model.

    Not `known`: which AI answers next can't be said right now, so what the last one was stands. `every`: nothing is
    left out of the lists.
    """
    events = answerable(crud, session, crud.repository.control_read(session).events)
    now, waiting = datetime.now(UTC), first_unanswered(events)
    live = ANSWERING.get(session) if waiting is not None else None
    seen = (live.last if live is not None else None) or last_kept(crud, session, events)
    talk = talk_of(crud, session, events, room, kernel)
    places = seen.places if seen is not None else [Place(name=OWN, tools=_TOOLS[0], length=_TOOLS[1])]
    same = seen is not None and (live is not None or not known or _answers_next(seen, choice))
    until = _cached_until(seen if same else None, by_key=choice is not None and choice.source.billing != "plan")
    warm = until is not None and until > now
    parts = _Parts(seen.rate if seen is not None else _RATE, every=every)
    in_talk = parts.add("talk", [*_of_the_talk(parts, talk.told), *_asked_now(parts, crud, session, waiting)])
    in_talk += parts.add("around", _around(parts, talk.told))  # it stands between the messages and takes their room
    if live is not None and waiting is not None and seen is not None and live.last is seen and seen.worked:
        parts.add("work", _at_work(parts, crud, session, waiting, seen.worked, seen.rate))
    chosen = choice.offer.context_window if choice is not None else CLAUDE_WINDOW
    held = seen.files if seen is not None else {}
    if live is None or live.last is not seen:  # the next question takes them as `Things` does, whoever answered before
        before = [each for each in events if waiting is None or each.seq < waiting.seq]
        stored, asked_at = goes_along_for(claude_plan=choice is None), waiting.ts if waiting is not None else now
        again = {file for files in files_again(before, asked_at, stored) for file in files}
        again.update(cast("list[str]", waiting.data.get("things", [])) if waiting is not None else [])
        held = {file: min(size, files_for(chosen, room)) for file, size in held.items() if file in again}
    parts.add("files", _files(parts, crud, session, talk.told, waiting, held))
    tools, waiting_places = _of_the_tools(parts, places), _not_fetched(parts, places)
    parts.add("tools", [each for each in tools if each.what == "hz-tools"])
    parts.add("connectors", [each for each in tools if each.what != "hz-tools"])
    parts.add("rules", _of_the_rules(parts, seen.rules if seen is not None else _RULES, had_by(crud, session, events)))
    parts.add("itself", _of_itself(parts, crud, session, talk))
    used = sum(part.tokens for part in parts.all)
    limit = seen.limit if seen is not None and same else chosen
    if limit is not None:
        reserve = min(RESERVE, max(0, limit - used))
        parts.all.append(ContextPart(kind="reserve", tokens=reserve))
        parts.all.append(ContextPart(kind="free", tokens=max(0, limit - used - reserve)))
    fresh = parts.tokens(_not_in_cache(talk, events, seen)) if seen is not None else used
    cold = _price(choice, 0, used)
    room_tokens = parts.tokens(talk.room)
    asked = sum(event.kind == "message.accepted" for event in talk.told.held)
    each = in_talk / asked if asked else 0
    summary = talk.told.summary
    return ChatContext(
        session_id=session,
        model=seen.model if seen is not None else None,
        limit=limit,
        used=used,
        measured=seen is not None,
        counted=seen.tokens if seen is not None else None,
        counted_at=seen.at if seen is not None else None,
        answering=live is not None,
        parts=parts.all,
        on_demand=sum(place.tools for place in places if place.length == 0),
        waiting=waiting_places if every else waiting_places[:LISTED],
        waiting_more=0 if every else max(0, len(waiting_places) - LISTED),
        talk=in_talk,
        talk_room=room_tokens,
        questions_left=max(0, int((room_tokens - in_talk) / each)) if each else None,
        next_billing=choice.source.billing if choice is not None else "plan" if known else None,
        next_usd=_price(choice, max(0, used - fresh), fresh) if warm else cold,
        next_usd_cold=cold,
        cached_until=until,
        summed_up_at=next((e.ts for e in reversed(events) if in_use(e)), None) if summary is not None else None,
        summed_up=summary.messages if summary is not None else 0,
        summed_up_to=summary.through if summary is not None else 0,
        can_sum_up=waiting is None and can_sum_up(crud, session, events, talk),
        sums_up_at=chosen_length(events),
        lengths=[
            TalkLength(kb=kb, tokens=parts.tokens(max(0, kb * 1000 - _takes(talk.front))))
            for kb in LENGTHS
            if fitting(TurnPace(history_bytes=kb * 1000), limit).history_bytes == kb * 1000
        ],
    )


def _not_in_cache(talk: Talk, events: list[SessionEvent], seen: Measured) -> int:
    """How much of the next question the AI has not read yet: its last answer, or all of the talk once that changed."""
    if any((event.kind == ADDED or in_use(event)) and event.ts > seen.at for event in events):
        return sum(map(_size, (*talk.front, *talk.told.entries)))
    return sum(
        _size(entry)
        for entry, event in zip(reversed(talk.told.entries), reversed(talk.told.held), strict=False)
        if event.ts > seen.at
    )


def _cached_until(seen: Measured | None, *, by_key: bool) -> datetime | None:
    return seen.at + (_BY_KEY if by_key else _BY_PLAN) if seen is not None and seen.cached else None
