"""One thing of what a Heinzel's AI has before it, word for word: for the next question, or for an answer it gave.

Whatever a view of the context names can be read here, and only here: the same way for what goes along now and for what
an old answer had (`_context_had.py`). Of an old answer nothing is made up. A text says whether it is exactly what the
AI got, only its words, or how it is today, and what hz has not kept says so.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._beside",
    "heinzel.modules.heinzel._chat_room",
    "heinzel.modules.heinzel._chat_rules",
    "heinzel.modules.heinzel._context",
    "heinzel.modules.heinzel._context_had",
    "heinzel.modules.heinzel._context_kept",
    "heinzel.modules.heinzel._context_text_models",
    "heinzel.modules.heinzel._done_calls",
    "heinzel.modules.heinzel._done_hidden",
    "heinzel.modules.heinzel._given_folders",
    "heinzel.modules.heinzel._instruction_kept",
    "heinzel.modules.heinzel._instruction_turn",
    "heinzel.modules.heinzel._instructions",
    "heinzel.modules.heinzel._note_book",
    "heinzel.modules.heinzel._note_shown",
    "heinzel.modules.heinzel._person_profile",
    "heinzel.modules.heinzel._record_index",
    "heinzel.modules.heinzel._rewind",
    "heinzel.modules.heinzel._thing_journal",
    "heinzel.modules.heinzel._tool_words",
    "heinzel.modules.heinzel._turn_history",
    "heinzel.modules.heinzel._turn_progress",
    "heinzel.modules.heinzel._turn_talk",
]

import json
from collections import Counter
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path, PurePath
from typing import Any, Final, cast

from heinzel import CurrentUser, HeinzelError, Kernel, SessionEvent
from heinzel.kernel import FoundMcpServers
from heinzel.modules.heinzel._beside import BESIDE, as_said, beside_key, lines_of
from heinzel.modules.heinzel._chat_room import ChatRoom
from heinzel.modules.heinzel._chat_rules import Rules, rules_now
from heinzel.modules.heinzel._context import said_of_itself, with_instructions
from heinzel.modules.heinzel._context_had import FORM, HAD, Had, Line, had_by, sum_of, words_of
from heinzel.modules.heinzel._context_kept import OWN
from heinzel.modules.heinzel._context_models import ContextItem, ContextPart, Kind, What
from heinzel.modules.heinzel._context_text_models import AnswerContext, ContextEntry, ContextField, ContextText, Kept
from heinzel.modules.heinzel._done_calls import Calls
from heinzel.modules.heinzel._done_hidden import hidden, hidden_in
from heinzel.modules.heinzel._given_folders import folders_of
from heinzel.modules.heinzel._instruction_kept import InstructionBook
from heinzel.modules.heinzel._instruction_turn import TurnInstructions, tops
from heinzel.modules.heinzel._instructions import Instructs
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_shown import shown
from heinzel.modules.heinzel._person_profile import BEGINS as PROFILE
from heinzel.modules.heinzel._person_profile import kept_profile_lines
from heinzel.modules.heinzel._record_index import RecordIndex
from heinzel.modules.heinzel._rewind import still_told
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._thing_journal import ThingJournal
from heinzel.modules.heinzel._tool_words import BRIEF, ToolWords
from heinzel.modules.heinzel._turn_history import RUN_BEGAN, RUN_WROTE, entry_of, kept_summary
from heinzel.modules.heinzel._turn_progress import Titles
from heinzel.modules.heinzel._turn_talk import line

"""The place of the tool an answer is given with."""
_GONE: Final = "This is not in what its AI had before it"
_PRETTY: Final = 2
_FILLED: Final = frozenset({"default", "const", "examples"})
"""Where the schema of an argument holds a value for it."""
_LONGEST: Final = 400_000
"""So many letters of one text are shown; hz's own files are no longer than that."""


@dataclass(frozen=True, slots=True)
class _Raw:
    """A text letter for letter as the AI got it, and the same without what looks like a key.

    Keys are taken out of the values before these are written as JSON: in JSON a line break is a sign and a letter, and
    a word behind it no longer begins where one looks for it. The name of a value counts too, as in `password`.
    """

    exact: str = ""
    safe: str = ""


def _written(*entries: dict[str, Any]) -> _Raw:
    """Lines of the talk, as they go to the AI."""
    return _Raw("\n".join(map(line, entries)), "\n".join(line(cast("Any", hidden_in(each))) for each in entries))


def _tool_hidden(value: object, name: str = "") -> Any:  # noqa: ANN401 - a tool as it came, in any shape
    """A tool without what looks like a key; an argument called `password` still says what it is for."""
    if isinstance(value, dict):
        given = cast("dict[str, Any]", value).items()
        return {key: _tool_hidden(each, name if key in _FILLED else key) for key, each in given}
    if isinstance(value, list):
        return [_tool_hidden(each, name) for each in cast("Iterable[Any]", value)]
    return cast("dict[str, Any]", hidden_in({name: cast("Any", value)}))[name]


def _message_place(event: SessionEvent) -> tuple[str | None, int]:
    said = event.data.get("message_id")
    return said if isinstance(said, str) else None, event.seq


def _what_of(role: str) -> What:
    return "run" if role in {RUN_BEGAN, RUN_WROTE} else "yours" if role == "user" else "its"


@dataclass
class ContextReader:
    """Reads what one chat's AI has before it, or had for one of its answers."""

    kernel: Kernel
    crud: SessionCrud
    current: CurrentUser
    room: ChatRoom
    session: str
    turn: str | None = None

    @cached_property
    def _events(self) -> list[SessionEvent]:
        return list(self.crud.repository.control_read(self.session).events)

    @cached_property
    def _had(self) -> Had | None:
        """What that answer had; for the next question what the newest one had, whose rules and tools it repeats."""
        return had_by(self.crud, self.session, self._events, self.turn)

    @cached_property
    def _then(self) -> list[SessionEvent]:
        """The journal as it was when that answer was given."""
        if self.turn is None:
            return self._events
        last = max((each.seq for each in self._events if each.kind == HAD and each.turn == self.turn), default=0)
        return [each for each in self._events if each.seq < last]

    @cached_property
    def _counted(self) -> list[SessionEvent]:
        """What of that journal counted, for a person may go back in a talk: the AI had no word of the rest."""
        return still_told(self.crud, self.session, self._then)

    @cached_property
    def _record(self) -> RecordIndex:
        return RecordIndex(self._then)

    @cached_property
    def _rules(self) -> Rules:
        return rules_now(self.kernel, self.current, self.crud, self.session, self._events)

    @cached_property
    def _sums(self) -> frozenset[str]:
        return frozenset(each.sum for each in self._had.lines) if self._had is not None else frozenset()

    # What an answer had -----------------------------------------------------------------------------------------------

    def of_answer(self) -> AnswerContext:
        """The parts of what it had, each with its things; nothing where hz had not kept it yet."""
        had = self._had
        if self.turn is None or had is None:
            return AnswerContext(session_id=self.session, turn_id=self.turn or "", recorded=False)
        items: dict[Kind, list[ContextItem]] = {}

        def add(kind: Kind, what: What, length: int, **more: Any) -> None:  # noqa: ANN401 - fields of the item
            items.setdefault(kind, []).append(ContextItem(what=what, tokens=max(1, round(length * had.rate)), **more))

        add("rules", "rules", had.rules.length, ref="rules")
        if had.form is not None:
            add("rules", "answer-form", had.form.length, ref=f"place:{FORM}")
        for each in had.places:
            own = {"name": None if each.name == OWN else each.name, "tools": each.tools, "ref": f"place:{each.name}"}
            hz = each.name == OWN
            add("tools" if hz else "connectors", "hz-tools" if hz else "mcp-server", each.length, **own)
        beside: Counter[int] = Counter()
        for row in had.lines:
            if row.whose == "beside" and row.seq is not None:
                beside[row.seq] += row.length
            else:
                kind, what, more = self._line(row)
                add(kind, what, row.length, **more)
        for seq, length in beside.items():
            said = self._at(seq)
            message = said.data.get("message_id") if said is not None else None
            add("around", "around", length, id=message, seq=seq, ref=f"beside:{seq}")
        files, rest = with_instructions(self.crud, self.session, self.turn, had.work)
        for file in files:
            add("work", "instructions", **file)
        if rest:
            add("work", "tool-answers", rest, ref="work")
        parts = [
            ContextPart(
                kind=kind,
                tokens=sum(each.tokens for each in found),
                items=found if kind in {"talk", "around"} else sorted(found, key=lambda each: -each.tokens),
            )
            for kind, found in items.items()
        ]
        return AnswerContext(
            session_id=self.session,
            turn_id=self.turn,
            recorded=True,
            at=had.at,
            model=had.model,
            tokens=had.tokens,
            parts=sorted(parts, key=lambda part: -part.tokens),
            waiting=[
                ContextItem(
                    what="mcp-server",
                    tokens=0,
                    name=each.name,
                    tools=each.tools,
                    on_demand=True,
                    ref=f"place:{each.name}",
                )
                for each in had.waits
            ],
        )

    def _line(self, each: Line) -> tuple[Kind, What, dict[str, Any]]:
        """Which part a line belongs to, what it is, and how it is read."""
        match each.whose:
            case "message":
                event = self._at(each.seq)
                message, seq = _message_place(event) if event is not None else (None, each.seq)
                what: What = "yours" if event is None or event.kind == "message.accepted" else "its"
                return "talk", what, {"id": message, "seq": seq, "ref": f"message:{seq}"}
            case "summary":
                return "talk", "summary", {"ref": "summary"}
            case "content":
                thing = next((t for t in self._things if t.file == each.id), None)
                return "files", "file", {"id": each.id, "name": thing.name if thing else None, "ref": f"file:{each.id}"}
            case "notes":
                return "memory", "notes", {"tools": None, "ref": f"notes:{each.sum}"}
            case "said" | "profile" as whose:
                said, ref = whose == "said", f"said:{each.sum}"
                return "itself", "note" if said else "profile", {"ref": ref if said else "profile"}
            case _:
                return "itself" if each.whose in {"profile", "place"} else "talk", "note", {}

    @cached_property
    def _things(self) -> Sequence[Any]:
        return ThingJournal(self.crud, self.session).all()

    def _at(self, seq: int | None) -> SessionEvent | None:
        """What stands there; for the next question nothing that its person went back from."""
        events = self._counted if self.turn is None else self._events
        return next((each for each in events if each.seq == seq), None)

    # One thing --------------------------------------------------------------------------------------------------------

    def text(self, ref: str) -> ContextText:
        """The one thing that `ref` names.

        Raises:
            HeinzelError: If the AI has, or had, no such thing before it.
        """
        kind, _, rest = ref.partition(":")
        whole: dict[str, Callable[[], ContextText]] = {
            "rules": self._rules_text,
            "front": self._front,
            "profile": self._profile,
            "role": lambda: self._of_itself("you_are_there_for", "role", can="change-role"),
            "others": lambda: self._of_itself("other_heinzels", "other-heinzels"),
            "summary": self._summary,
            "work": self._work,
        }
        one: dict[str, Callable[[str], ContextText]] = {
            "job": self._job,
            "place": self._place,
            "tool": self._tool,
            "message": self._message,
            "beside": self._beside,
            "file": self._file,
            "said": self._said,
            "notes": self._notes,
            "note": self._note,
            "instructions": self._instructions,
            "call": self._call,
        }
        if self.turn is not None and self._had is None:
            msg = "hz has not kept what its AI had before it for this answer"
            raise HeinzelError(msg)
        if ref in whole:
            return whole[ref]()
        if kind in one and rest:
            return one[kind](rest)
        raise HeinzelError(_GONE)

    def _shown(
        self,
        ref: str,
        what: str,
        text: str,
        kept: Kept,
        *,
        raw: _Raw = _Raw(),
        **more: Any,  # noqa: ANN401 - fields
    ) -> ContextText:
        """The text without what looks like a key, and how long it was for the AI."""
        length = len(raw.exact or text)
        safe, plain = hidden(text), raw.safe if raw.exact != text else ""
        rate = self._had.rate if self._had is not None else None
        return ContextText(
            ref=ref,
            what=cast("Any", what),
            text=safe[:_LONGEST],
            raw=plain[:_LONGEST],
            kept=kept,
            letters=length,
            tokens=round(length * rate) if rate is not None and length else None,
            hidden=safe != text or raw.safe != raw.exact,
            whole=len(safe) <= _LONGEST and len(plain) <= _LONGEST,
            **more,
        )

    def _rules_text(self) -> ContextText:
        if self._had is not None:
            text = words_of(self.crud, self.session, self._events, self._had.rules.sum)
            if text is not None:
                return self._shown("rules", "rules", text, "exact", form="markdown", at=self._had.at)
            if self.turn is not None:
                return self._shown("rules", "rules", "", "no")
        return self._shown("rules", "rules", self._rules.text, "today", form="markdown")

    # Tools

    def _tools_of(self, place: str) -> tuple[list[dict[str, Any]], Kept]:
        """The tools of one place, and whether these are the very ones the AI got."""
        had = self._had
        if had is not None:
            found = had.form if place == FORM else next((each for each in had.places if each.name == place), None)
            if found is not None:
                text = words_of(self.crud, self.session, self._events, found.sum)
                return (cast("list[dict[str, Any]]", json.loads(text)), "exact") if text is not None else ([], "no")
        if place == OWN:
            return self._rules.tools, "today"
        if not self.kernel.provides(FoundMcpServers):
            return [], "no"
        there = self.kernel.resolve(FoundMcpServers).tools_for(place)
        return [{"name": t.title, "description": t.description, "parameters": t.schema} for t in there], "today"

    def _place(self, place: str) -> ContextText:
        tools, kept = self._tools_of(place)
        fetched = place in {FORM, OWN} or (
            self._had is not None and any(each.name == place for each in self._had.places)
        )
        what = "answer-form" if place == FORM else "hz-tools" if place == OWN else "mcp-server"
        found = self._shown(
            f"place:{place}",
            what,
            "",
            kept if tools else "no",
            name=None if place in {FORM, OWN} else place,
            on_demand=not fetched,
            entries=[
                ContextEntry(
                    ref=f"tool:{place}:{tool['name']}",
                    name=str(tool["name"]).rsplit("__", 1)[-1],
                    text=hidden(str(tool["description"]).strip().split("\n")[0])[:300],
                )
                for tool in tools
            ],
            can=None if what != "mcp-server" else "connection-settings",
        )
        measured = [] if self._had is None else [*self._had.places, *([self._had.form] if self._had.form else [])]
        by_itself = sum(len(json.dumps(tool, ensure_ascii=False)) for tool in tools)
        # As the list says it: the AI may get them in another form than the one hz keeps.
        found.letters = next((each.length for each in measured if each.name == place and each.length), by_itself)
        found.tokens = round(found.letters * self._had.rate) if self._had is not None and found.letters else None
        return found

    def _tool(self, name: str) -> ContextText:
        place, _, called = name.partition(":")
        tools, kept = self._tools_of(place)
        tool = next((each for each in tools if each["name"] == called), None)
        if tool is None:
            raise HeinzelError(_GONE)
        words = ToolWords(called, str(tool["description"]), tool["parameters"])
        safe = _tool_hidden(tool)
        # A kind names the choices there are, and one of them may look like a key.
        kinds = {each: kind for each, kind, *_ in ToolWords(called, "", safe["parameters"]).arguments}
        as_lines = self._had is not None and self._had.as_lines

        def as_got(tool: dict[str, Any]) -> str:
            if not as_lines:
                return json.dumps(tool, ensure_ascii=False, indent=_PRETTY)
            words = ToolWords(called, str(tool["description"]), tool["parameters"])
            return words.line if called.startswith(BRIEF) else words.whole

        return self._shown(
            f"tool:{name}",
            "tool",
            words.description,
            kept,
            raw=_Raw(as_got(tool), as_got(safe)),
            name=called.rsplit("__", 1)[-1],
            place=place,
            form="markdown",
            fields=[
                ContextField(name=each, kind=kinds[each], needed=needed, text=hidden(text))
                for each, _, needed, text in words.arguments
            ],
        )

    # The talk

    def _message(self, at: str) -> ContextText:
        event = self._at(int(at)) if at.isdecimal() else None
        if event is None or event.kind not in {"message.accepted", "message.replied", "interactive.abandoned"}:
            raise HeinzelError(_GONE)
        entry = entry_of(self.crud, self.session, self._record, event)
        ref, (message, seq) = f"message:{at}", _message_place(event)
        if entry is None:
            return self._shown(ref, "its", "", "expired", id=message, seq=seq, at=event.ts)
        raw = _written({name: value for name, value in entry.items() if name != BESIDE})
        exact = self.turn is None or sum_of(raw.exact) in self._sums
        return self._shown(
            ref,
            _what_of(str(entry["role"])),
            str(entry["text"]),
            "exact" if exact else "words",
            raw=raw if exact else _Raw(),
            form="markdown",
            id=message,
            seq=seq,
            at=event.ts,
        )

    def _beside(self, at: str) -> ContextText:
        event = self._at(int(at)) if at.isdecimal() else None
        kept = self._record.keyed(beside_key(event.key or "")) if event is not None else ()
        if event is None or not kept:
            raise HeinzelError(_GONE)
        said = as_said(lines_of(self.crud, self.session, kept[-1]))
        exact = self.turn is None or all(sum_of(line(each)) in self._sums for each in said)
        text, raw = "\n\n".join(each["text"] for each in said), _written(*said) if exact else _Raw()
        more = {"seq": event.seq, "at": event.ts}
        return self._shown(f"beside:{at}", "around", text, "exact" if exact else "words", raw=raw, **more)

    def _summary(self) -> ContextText:
        kept = kept_summary(self.crud, self.session, self._counted)
        if kept is None:
            return self._shown("summary", "summary", "", "no")
        raw = _written(kept.entry())
        exact = self.turn is None or sum_of(raw.exact) in self._sums
        return self._shown(
            "summary",
            "summary",
            kept.text,
            "exact" if exact else "words",
            raw=raw if exact else _Raw(),
            form="markdown",
            can="see-notes" if self.turn is None else None,
        )

    def _file(self, file: str) -> ContextText:
        thing = next((each for each in self._things if each.file == file), None)
        if thing is None:
            return self._shown(f"file:{file}", "file", "", "expired", id=file)
        text = ""
        if thing.kind in {"pdf", "text", "table"}:
            text = "\n\n".join(ThingJournal(self.crud, self.session).pages(thing)).strip()
        about: dict[str, Any] = {"name": thing.name, "id": file, "at": thing.came_at, "place": thing.kind}
        can = "remove" if self.turn is None else None
        return self._shown(f"file:{file}", "file", text, "words" if text else "no", can=can, **about)

    # What hz says of the Heinzel itself

    @cached_property
    def _in_front(self) -> list[str]:
        return [each["text"] for each in self.room.talk(self.session).front]

    def _about(self) -> dict[str, Any]:
        return said_of_itself(self._in_front)

    def _profile(self) -> ContextText:
        """What the person wants of every Heinzel; the versions of their profile say how it was for an old answer.

        Raises:
            HeinzelError: If the AI has, or had, none before it.
        """
        had = next((each for each in self._had.lines if each.whose == "profile"), None) if self._had else None
        if self.turn is None:
            now = next((text for text in self._in_front if text.startswith(PROFILE)), None)
            if now is None:
                raise HeinzelError(_GONE)
            wanted, can = sum_of(_of_hz(now)), "change-profile"
        elif had is None:
            raise HeinzelError(_GONE)
        else:
            wanted, can = had.sum, None
        kept = list(kept_profile_lines(self.kernel))
        for said, at, text in kept:
            if sum_of(_of_hz(said)) == wanted:
                raw = _written({"role": "system", "text": said})
                return self._shown("profile", "profile", text, "exact", raw=raw, form="markdown", at=at, can=can)
        if not kept:
            return self._shown("profile", "profile", "", "no")
        _, at, text = kept[0]
        return self._shown("profile", "profile", text, "today", form="markdown", at=at, can=can)

    def _instructions(self, name: str) -> ContextText:
        """One instruction file of a folder: the very text an answer had, or how the file is now.

        Raises:
            HeinzelError: If that answer had no such text, or nothing has it now.
        """
        book, there = InstructionBook(self.crud, self.session), None
        if self.turn is not None:
            there = next((each for each in book.heard(self.turn) or [] if each.digest == name), None)
            if there is None:
                raise HeinzelError(_GONE)
        ref, text = f"instructions:{name}", book.text(name)
        more: dict[str, Any] = {"form": "markdown", "can": "see-instructions" if self.turn is None else None}
        if there is not None:
            more |= {"name": there.path, "place": PurePath(there.folder).name}
            if text is not None:  # one that was too long for the answer is shown whole, and says so
                return self._shown(ref, "instructions", text, "exact" if there.whole else "words", **more)
        for folder, file in self._instruction_files():
            if file.digest == name and not file.why:
                more |= {"name": file.path, "place": folder.name}
                return self._shown(ref, "instructions", file.text, "today" if text is None else "exact", **more)
        if text is not None:
            return self._shown(ref, "instructions", text, "exact", **more)
        if there is None:
            raise HeinzelError(_GONE)
        return self._shown(ref, "instructions", "", "no", **more)

    def _instruction_files(self) -> Iterator[tuple[Path, Instructs]]:
        """Those in the folders this Heinzel has now.

        Yields:
            Each with its folder.
        """
        now = TurnInstructions(self.kernel, self.crud, self.session, None, sees=lambda _whose: None)
        for folder in tops(each.path for each in folders_of(self.crud, self.session) if not each.why):
            yield from ((folder, file) for file in now.files(folder).everywhere()[0])

    def _of_itself(self, field: str, what: What, **more: Any) -> ContextText:  # noqa: ANN401 - fields of the text
        found = self._about().get(field)
        if found is None:
            raise HeinzelError(_GONE)
        ref = "role" if what == "role" else "others"
        if isinstance(found, str):
            return self._shown(ref, what, found, "exact", form="markdown", **more)
        return self._data(ref, what, found, **more)

    def _data(self, ref: str, what: What, found: object, **more: Any) -> ContextText:  # noqa: ANN401 - fields of the text
        """What the AI gets as data: each thing in it on a line of its own, and the data itself."""
        raw = _Raw(*(json.dumps(each, ensure_ascii=False) for each in (found, hidden_in(cast("Any", found)))))
        return self._shown(ref, what, "", "exact", raw=raw, fields=_fields_of(found), **more)

    def _job(self, at: str) -> ContextText:
        jobs = cast("list[dict[str, Any]]", self._about().get("your_jobs", []))
        if not at.isdecimal() or int(at) >= len(jobs):
            raise HeinzelError(_GONE)
        job = jobs[int(at)]
        return self._data(f"job:{at}", "job", job, name=hidden(str(job["title"])), can="open-job")

    def _front(self) -> ContextText:
        return self._from_hz("front", [_of_hz(text) for text in self._in_front if not text.startswith(PROFILE)])

    def _said(self, name: str) -> ContextText:
        text = words_of(self.crud, self.session, self._events, name) if name in self._sums else None
        return self._from_hz(f"said:{name}", [text]) if text is not None else self._shown("said", "note", "", "no")

    def _from_hz(self, ref: str, lines: Sequence[str]) -> ContextText:
        """What hz says before the talk: its sentences, and under them what stands in them as data."""
        words, fields, safe = list[str](), list[ContextField](), list[str]()
        for each in lines:
            entry = json.loads(each)
            text = str(entry["text"])
            at = text.find("{")
            try:
                data = json.loads(text[at:]) if at >= 0 else None
            except ValueError:
                data = None
            words.append(text[:at].strip() if data is not None else text)
            fields += _fields_of(data) if data is not None else []
            if data is not None:  # data within the sentence is JSON twice over
                entry["text"] = f"{hidden(text[:at])}{json.dumps(hidden_in(data), ensure_ascii=False)}"
            safe.append(line(entry if data is not None else cast("Any", hidden_in(entry))))
        raw = _Raw("\n".join(lines), "\n".join(safe))
        return self._shown(ref, "note", "\n\n".join(filter(None, words)), "exact", raw=raw, fields=fields)

    # Notes

    def _notes(self, name: str) -> ContextText:
        found = next((each for each in self._had.lines if each.sum == name), None) if self._had is not None else None
        if found is None:
            raise HeinzelError(_GONE)
        entries = list[ContextEntry]()
        for note in filter(None, found.names):
            try:
                title = shown(NoteBook(self.kernel), note).row.title
            except HeinzelError:
                title = ""
            entries.append(ContextEntry(ref=f"note:{note}", name=hidden(title), text=""))
        text = self._shown(f"notes:{name}", "notes", "", "today" if entries else "no", entries=entries)
        return text.model_copy(update={"letters": found.length})

    def _note(self, note: str) -> ContextText:
        if self._had is None or not any(note in each.names for each in self._had.lines):
            raise HeinzelError(_GONE)
        try:
            there = shown(NoteBook(self.kernel), note)
        except HeinzelError:
            return self._shown(f"note:{note}", "notes", "", "expired", id=note)
        name = hidden(there.row.title)
        return self._shown(f"note:{note}", "notes", there.text, "today", form="markdown", name=name, id=note)

    # What its tools gave back

    @cached_property
    def _calls(self) -> Calls:
        return Calls(self.crud, self.session, Titles(self.kernel))

    def _work(self) -> ContextText:
        turn = self.turn or next((e.turn for e in reversed(self._events) if e.kind == "interactive.started"), None)
        titles = Titles(self.kernel)
        entries = [
            ContextEntry(ref=f"call:{each.seq}", name=titles(each.name), text=hidden(each.about))
            for each in self._calls.all
            if each.turn == turn
        ]
        return self._shown("work", "tool-answers", "", "exact" if entries else "no", entries=entries)

    def _call(self, at: str) -> ContextText:
        call = next((each for each in self._calls.all if str(each.seq) == at), None)
        if call is None or (self.turn is not None and call.turn != self.turn):
            raise HeinzelError(_GONE)
        opened = self._calls.opened(call.seq)
        fields = [ContextField(name=each.name, text=each.value) for each in opened.went_in]
        more: dict[str, Any] = {"name": Titles(self.kernel)(call.name), "at": call.at, "fields": fields}
        kept: Kept = "exact" if opened.copy_kept == "yes" else "no"
        shown = self._shown(f"call:{at}", "tool-answers", opened.came_back, kept, **more)
        return shown.model_copy(update={"hidden": shown.hidden or opened.hidden})  # taken out when it was kept


def _of_hz(text: str) -> str:
    """A sentence of hz's before the talk, as it goes to the AI."""
    return line({"role": "system", "text": text})


def _fields_of(found: object) -> list[ContextField]:
    """What stands in data, each under its name in plain words; what lies deeper stays together."""
    found = hidden_in(cast("Any", found))
    if isinstance(found, dict):
        return [_field(str(name), value) for name, value in cast("dict[str, Any]", found).items()]
    if isinstance(found, list):
        return [_field("", value) for value in cast("Iterable[Any]", found)]
    return [_field("", found)]


def _field(name: str, value: object) -> ContextField:
    if isinstance(value, (dict, list)):
        text = "\n".join(_plain(cast("dict[str, Any] | list[Any]", value)))
    else:
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return ContextField(name=name.replace("_", " "), text=text)


def _plain(value: "dict[str, Any] | list[Any]", depth: int = 0) -> Iterable[str]:
    """Data as an indented list a person can read.

    Yields:
        One line for each thing in it.
    """
    pad = "  " * depth
    named = value.items() if isinstance(value, dict) else (("", one) for one in value)
    for name, each in named:
        label = f"{name.replace('_', ' ')}: " if name else "- "
        if isinstance(each, (dict, list)) and each:
            yield f"{pad}{label.rstrip()}"
            yield from _plain(cast("dict[str, Any] | list[Any]", each), depth + 1)
        else:
            yield f"{pad}{label}{each if isinstance(each, str) else json.dumps(each, ensure_ascii=False)}"


__all__ = ["ContextReader"]
