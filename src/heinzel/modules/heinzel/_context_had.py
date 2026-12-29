"""What the AI had before it for one answer, kept so that a person can read it later (ADR 0242).

The talk is in the journal already, so of each message only its place, its length and a fingerprint are kept. hz's own
words and the tools are the same from one answer to the next: each text is kept once, under its fingerprint, and the
answers that had it name it. What a person may take away elsewhere, such as a note or their profile, is not copied: its
length and the name of a note stay, and a reader sees the note as it is today. Of the line with both places not even a
fingerprint stays (ADR 0251). The runs of jobs are not kept at all.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._beside",
    "heinzel.modules.heinzel._context_kept",
    "heinzel.modules.heinzel._person_profile",
    "heinzel.modules.heinzel._rewind",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._summed_ahead",
    "heinzel.modules.heinzel._turn_talk",
    "heinzel.modules.heinzel._two_places",
]

import contextlib
import hashlib
import json
from collections import deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any, Final, Literal, cast

from pydantic import Field, JsonValue, ValidationError

from heinzel import HeinzelError, SessionEvent, SessionWriter
from heinzel.modules.heinzel._beside import BESIDE, beside_key, lines_of
from heinzel.modules.heinzel._context_kept import ANSWERING, Measured, Place
from heinzel.modules.heinzel._person_profile import BEGINS as PROFILE
from heinzel.modules.heinzel._rewind import still_told
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._summed_ahead import in_use
from heinzel.modules.heinzel._turn_talk import CONTENT_OF, Prompt, length_of
from heinzel.modules.heinzel._two_places import NOW
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from pydantic_ai.tools import ToolDefinition

    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._turn_history import Told

HAD: Final = "interactive.had"
"""The event that says what one answer had before it; older versions pass over it."""
FORM: Final = "answer"
"""The place of the tool by which an AI hands over its answer; hz counts it to the rules."""
WORDS: Final = "interactive.had-words"
"""The event that keeps one text of hz's own, under its fingerprint; many answers name it."""
_SUMMARY: Final = "summary_of_older_messages"
_NOTES: Final = frozenset({"notes", "learned"})
"""What a turn hears of notes: they are files of their person's, who may take them away, so no copy of them is kept."""

type Whose = Literal["message", "beside", "summary", "content", "said", "notes", "profile", "place", "unknown"]


class Words(BaseModel):
    """A text by its fingerprint."""

    sum: str = Field(description="The fingerprint; `interactive.had-words` keeps the text under it.")
    length: int = Field(ge=0)


class HadPlace(Words):
    """The tools of one place, as they were offered."""

    name: str
    tools: int = Field(ge=0)


class Line(Words):
    """One line of what the AI was given to read."""

    whose: Whose = Field(
        description="`message` and `beside` are at `seq` in the journal, `summary` is the one written at `seq`, "
        "`content` is what is in the file `id`, `said` is kept as words, and of `notes`, "
        "`profile`, `place` and `unknown` nothing is kept."
    )
    seq: int | None = Field(default=None, exclude_if=lambda value: value is None)
    id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    names: list[str] = Field(default_factory=list[str], exclude_if=lambda value: not value)
    """The notes that stood in it, by their ids."""


class Had(BaseModel):
    """All of it, in the order the AI had it."""

    at: datetime
    model: str | None = None
    tokens: int = Field(ge=0)
    rate: float = Field(ge=0)
    rules: Words
    form: HadPlace | None = Field(default=None, description="The tool it gives its answer with.")
    places: list[HadPlace]
    waits: list[Place] = Field(description="The places it was only told of.")
    as_lines: bool = Field(default=False, description="Whether it got its tools as lines of text, not as schemas.")
    lines: list[Line]
    work: int = Field(ge=0, description="How long its own calls and what came back were by then.")


@dataclass(frozen=True, slots=True)
class Taken:
    """One request as it went to the AI; held until the answer is there, then only `Had` is kept of it."""

    rules: str
    form: "Sequence[ToolDefinition]"
    places: "Mapping[str, Sequence[ToolDefinition]]"
    waits: Sequence[Place]
    as_lines: bool
    said: Prompt
    work: int


@dataclass(slots=True)
class Heard:
    """Where in the journal the talk of a turn is."""

    told: "Told"
    accepted: SessionEvent
    """The message it answers."""


def without_unkept(body: JsonValue) -> JsonValue:
    """A copy of a turn without the line with both places and without the person's profile (ADR 0251, 0242).

    The copy stays in the chat's record and moves with its Heinzel. A turn that is taken up again hears both anew.
    """
    whole = cast("dict[str, Any]", body)
    for message in whole["conversation"]["messages"]:
        for part in message.get("parts", []):
            if part.get("part_kind") != "user-prompt":
                continue
            said = part["content"]
            if isinstance(said, str):
                part["content"] = _kept_lines(said)
            else:
                part["content"] = [_kept_lines(each) if isinstance(each, str) else each for each in said]
    return whole


def _kept_lines(text: str) -> str:
    return "\n".join(raw for raw in text.split("\n") if not _unkept(raw))


def _unkept(raw: str) -> bool:
    said = _json(raw)
    if not said:
        return raw.startswith(NOW)  # as raw text where a turn is taken up again
    return said.get("role") == "system" and str(said.get("text")).startswith((NOW, PROFILE))


def note_heard(session: str, told: "Told", accepted: SessionEvent) -> None:
    """Tell whoever keeps this turn's record which messages its talk is made of."""
    if (answering := ANSWERING.get(session)) is not None:
        with contextlib.suppress(AttributeError):  # the meter of an hz that updated itself has no place for it
            answering.heard = Heard(told, accepted)


def sum_of(text: str) -> str:
    """The fingerprint of a text."""
    return hashlib.sha256(text.encode(errors="replace")).hexdigest()[:24]


def tools_text(tools: "Iterable[ToolDefinition]") -> str:
    """The tools of one place, each as it is offered."""
    offered = [
        {"name": tool.name, "description": tool.description or "", "parameters": tool.parameters_json_schema}
        for tool in tools
    ]
    return json.dumps(offered, ensure_ascii=False)


def _json(line: str) -> dict[str, Any]:
    with contextlib.suppress(ValueError):
        if isinstance(found := json.loads(line), dict):
            return cast("dict[str, Any]", found)
    return {}


@dataclass
class _Lines:
    """Finds each line of the talk where it is kept."""

    crud: "SessionCrud"
    session: str
    events: list[SessionEvent]
    heard: Heard | None
    words: dict[str, str] = field(default_factory=dict[str, str])
    """The texts to keep, by their fingerprints."""

    def of(self, said: Prompt) -> list[Line]:
        """Each line of it, with its place."""
        waiting, beside = self._messages()
        texts = [each for each in ([said] if isinstance(said, str) else said) if isinstance(each, str)]
        found = [self._line(raw, waiting, beside) for text in texts for raw in text.split("\n") if raw]
        if not isinstance(said, str):
            self._with_pictures(found, said)
        return found

    def _messages(self) -> tuple[deque[tuple[int, dict[str, Any]]], dict[str, deque[int]]]:
        """The messages of the talk in their order, and hz's lines beside them by their words, each with its places."""
        if self.heard is None:
            return deque(), {}
        held, accepted = self.heard.told.held, self.heard.accepted
        entries = self.heard.told.entries[len(self.heard.told.entries) - len(held) :]
        messages = deque((event.seq, entry) for event, entry in zip(held, entries, strict=True))
        # The same words can stand beside several messages, as the line about the language does.
        beside: dict[str, deque[int]] = {}
        for event, entry in zip(held, entries, strict=True):
            for line in entry.get(BESIDE, ()):
                beside.setdefault(line, deque()).append(event.seq)
        with contextlib.suppress(HeinzelError, OSError):
            words = self.crud.read_message(self.session, accepted)
            messages.append((accepted.seq, {"role": words.role, "text": words.text}))
        kept = next((each for each in self.events if each.key == beside_key(accepted.key or "")), None)
        if kept is not None:
            for line in lines_of(self.crud, self.session, kept):
                beside.setdefault(line, deque()).append(accepted.seq)
        return messages, beside

    def _line(self, raw: str, waiting: deque[tuple[int, dict[str, Any]]], beside: dict[str, deque[int]]) -> Line:
        said = _json(raw)
        role, text = said.get("role"), said.get("text")
        line = Line(sum=sum_of(raw), length=len(raw) + 1, whose="unknown")
        if (str(text) if role == "system" else raw).startswith(NOW):  # as raw text where a turn is taken up again
            line.whose, line.sum = "place", sum_of(NOW)  # hz keeps no record of where anybody was, also no trace of it
        elif CONTENT_OF in said:
            line.whose, line.id = "content", str(said[CONTENT_OF])
        elif role == _SUMMARY:
            line.seq = next((event.seq for event in reversed(self.events) if in_use(event)), None)
            line.whose = "summary" if line.seq is not None else "unknown"
        elif (at := self._is_message(role, text, waiting)) is not None:
            line.whose, line.seq = "message", at
        elif role == "system" and isinstance(text, str) and text.startswith(PROFILE):
            line.whose = "profile"  # the person's own words are in their profile and its versions, and not here
        elif role == "system" and isinstance(text, str) and beside.get(text):
            line.whose, line.seq = "beside", beside[text].popleft()
        elif role in _NOTES:
            fit = cast("list[dict[str, Any]]", said.get("fit", []))
            line.whose, line.id = "notes", str(role)
            line.names = [str(note.get("note", "")) for note in fit]
        elif role == "system":
            line.whose = "said"
            self.words[line.sum] = raw
        return line

    @staticmethod
    def _is_message(role: object, text: object, waiting: deque[tuple[int, dict[str, Any]]]) -> int | None:
        """Where the message with these words is in the journal; the ones before it are passed, for they keep order."""
        for at, (seq, entry) in enumerate(waiting):
            if (entry.get("role"), entry.get("text")) == (role, text):
                for _ in range(at + 1):
                    waiting.popleft()
                return seq
        return None

    @staticmethod
    def _with_pictures(found: list[Line], said: Sequence[Any]) -> None:
        """Count each picture to the file it stands behind."""
        files, at = [line for line in found if line.whose == "content"], -1
        for each in said:
            if isinstance(each, str):
                at += sum(CONTENT_OF in _json(raw) for raw in each.split("\n") if raw.startswith(f'{{"{CONTENT_OF}"'))
            elif 0 <= at < len(files):
                files[at].length += length_of([each])


def keep_had(  # noqa: PLR0913, PLR0917 - one request, its measure and where it goes
    crud: "SessionCrud",
    session: str,
    turn: str,
    taken: Taken,
    measured: Measured,
    heard: Heard | None,
    key: str,
) -> None:
    """Write down what this answer had: a line for the answer, and each text that is not kept yet."""
    events = still_told(crud, session, crud.repository.control_read(session).events)  # as the turn itself went by them
    lines = _Lines(crud, session, events, heard)
    talk = lines.of(taken.said)
    texts = {sum_of(taken.rules): taken.rules}

    def kept(name: str, tools: "Sequence[ToolDefinition]", length: int) -> HadPlace:
        text = tools_text(tools)
        texts[sum_of(text)] = text
        return HadPlace(name=name, tools=len(tools), length=length, sum=sum_of(text))

    sizes = {place.name: place.length for place in measured.places}
    had = Had(
        at=measured.at,
        model=measured.model,
        tokens=measured.tokens,
        rate=measured.rate,
        rules=Words(sum=sum_of(taken.rules), length=len(taken.rules)),
        form=kept(FORM, taken.form, max(0, measured.rules - len(taken.rules))) if taken.form else None,
        places=[kept(name, tools, sizes.get(name, 0)) for name, tools in taken.places.items()],
        waits=list(taken.waits),
        as_lines=taken.as_lines,
        lines=talk,
        work=taken.work,
    )
    with crud.repository.control_writer(session) as writer:
        there = {event.key for event in crud.repository.control_read(session).events if event.kind == WORDS}
        for name, text in (texts | lines.words).items():
            if f"had-{name}" not in there:
                writer.append(WORDS, key=f"had-{name}", data=_body(writer, "had-words", text))
        writer.append(HAD, key=key, turn=turn, data=_body(writer, "had", had.model_dump(mode="json")))


def _body(writer: SessionWriter, stem: str, value: JsonValue) -> dict[str, Any]:
    return immutable_body(writer, stem, value, control=True).model_dump(mode="json")


def had_by(crud: "SessionCrud", session: str, events: Iterable[SessionEvent], turn: str | None = None) -> Had | None:
    """What this answer had, or without a `turn` the newest one of the chat; None when hz has not kept it."""
    for event in reversed(list(events)):
        if event.kind == HAD and turn in {None, event.turn}:
            with contextlib.suppress(HeinzelError, OSError, ValidationError):
                return Had.model_validate(crud.read_body(session, event))
    return None


def words_of(crud: "SessionCrud", session: str, events: Iterable[SessionEvent], name: str) -> str | None:
    """The text with this fingerprint; None when hz has none, or what it has is another one."""
    for event in events:
        if event.kind == WORDS and event.key == f"had-{name}":
            with contextlib.suppress(HeinzelError, OSError):
                text = crud.read_body(session, event)
                return text if isinstance(text, str) and sum_of(text) == name else None
    return None


__all__ = [
    "FORM",
    "HAD",
    "WORDS",
    "Had",
    "HadPlace",
    "Heard",
    "Line",
    "Taken",
    "Words",
    "had_by",
    "keep_had",
    "note_heard",
    "without_unkept",
]
