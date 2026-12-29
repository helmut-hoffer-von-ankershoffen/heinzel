"""What went into the calls of an answer and what came back, from the copy hz keeps of the answer (ADR 0242).

The journal names a call and says how it ended. Its words are only in the copy the engine leaves after each step
(`interactive.checkpoint`, `helper.checkpoint`). There is none of a job's run, and none from the moment an answer has
searched the web: nobody may keep what a search found (ADR 0226). Of a sub-Heinzel there is one copy, written when it
has ended, with its calls alone and without keys; none if it searched the web at all. Keys and sign-ins are taken out
here, before anybody cuts, searches or sends the words.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._done_answers",
    "heinzel.modules.heinzel._done_hidden",
    "heinzel.modules.heinzel._done_orders",
    "heinzel.modules.heinzel._step_kinds",
    "heinzel.modules.heinzel._turn_words",
]

import json
import re
from collections import Counter, OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass, field
from threading import RLock
from typing import TYPE_CHECKING, Any, Final, cast

from pydantic import JsonValue

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._done_answers import short
from heinzel.modules.heinzel._done_hidden import HIDDEN, hidden, hidden_in
from heinzel.modules.heinzel._done_orders import for_a_person, text_that_was_cut
from heinzel.modules.heinzel._step_kinds import is_data
from heinzel.modules.heinzel._turn_words import activity_name
from heinzel.spec._untrusted import framed

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud

ANSWER_COPY: Final = "interactive.checkpoint"
_HELD: Final = 24
"""So many copies stay in memory, for whoever opens one call after the other."""
_ABOUT: Final = 90
_FIRST: Final = ("query", "words", "name", "title", "task", "path", "file", "url", "page", "text", "to", "heinzel")
"""What says best what a call was on; else the first text among what went in."""
_SAYS: Final = framed("", mark="{mark}").splitlines()[0] + "\n"
_FRAME: Final = re.compile(re.escape(_SAYS.strip()).replace(re.escape("{mark}"), r"([A-Za-z0-9_-]{43})"))
_RENAMED: Final = {"search-tools": "hz-tool-search"}


@dataclass(slots=True)
class Kept:
    """One call as the copy has it."""

    id: str
    name: str
    args: dict[str, JsonValue]
    together: int
    """Calls with the same number were asked for at the same time."""
    back: str | None = None
    """None: the copy ends before the answer to it."""
    hid: bool = False
    """Whether a key was taken out."""
    outside: bool | None = None
    """Whether it came back in the frame that says where a stranger's words end.

    None: nobody can tell, for the frame was taken off before hz wrote down that there was one.
    """
    said: str = ""
    """What the AI wrote in front of it, without keys."""

    @property
    def about(self) -> str:
        """On what it was, in a few words."""
        given = self.args
        many = given.get("commands")
        if isinstance(many, list):
            return short(", ".join(str(each.get("name", "")) for each in many if isinstance(each, dict)), _ABOUT)
        texts = {key: _joined(value) for key, value in given.items()}
        best = [texts[key] for key in _FIRST if texts.get(key)] or [each for each in texts.values() if each]
        return short(best[0], _ABOUT) if best else ""

    def all_words(self) -> str:
        """Everything in it, to look through."""
        return "\n".join([json.dumps(self.args, ensure_ascii=False), self.back or ""])


@dataclass(slots=True)
class Copy:
    """The calls of one answer or of one sub-Heinzel."""

    calls: list[Kept] = field(default_factory=list[Kept])

    def of(self, call: str, name: str, at: int, count: int) -> Kept | None:
        """The call with this id. One from before hz wrote the id down is found by its place among those of its name.

        `at`: its place among the `count` calls of this `name`. When several of that name were asked for at the same
        time, nobody can tell which was which, and there is none.
        """
        if call:
            return next((each for each in self.calls if each.id == call), None)
        same = [each for each in self.calls if each.name == _plain(name)]
        if len(same) != count or at >= count:
            return None
        found = same[at]
        return found if sum(each.together == found.together for each in same) == 1 else None


_LOCK = RLock()
_COPIES: Final[OrderedDict[tuple[str, str, int], Copy]] = OrderedDict()
_FORGOTTEN: Final = Counter[str]()
"""How often something of a storage was forgotten for good: a read that began before that is not held."""


def copy_in(crud: "SessionCrud", session: str, events: Sequence[SessionEvent]) -> Copy | None:
    """The newest copy among these events, which are those of one answer or one sub-Heinzel; None when there is none."""
    last = next((each for each in reversed(events) if each.kind.endswith(".checkpoint")), None)
    if last is None:
        return None
    key = (crud.repository.search_storage_id, session, last.seq)
    with _LOCK:
        if (known := _COPIES.get(key)) is not None:
            _COPIES.move_to_end(key)
            return known
        began = _FORGOTTEN[key[0]]
    try:
        copy = _read(crud.read_body(session, last))
    except (HeinzelError, OSError):
        return None  # it is no longer kept
    with _LOCK:
        if began != _FORGOTTEN[key[0]]:
            return copy  # its Heinzel may be deleted by now
        _COPIES[key] = copy
        while len(_COPIES) > _HELD:
            _COPIES.popitem(last=False)
    return copy


def forget(storage: str, session: str) -> None:
    """Hold nothing more of a Heinzel that was deleted for good, also not what a read brings that began before."""
    with _LOCK:
        _FORGOTTEN[storage] += 1
        for key in [each for each in _COPIES if each[:2] == (storage, session)]:
            del _COPIES[key]


def calls_only(body: JsonValue) -> JsonValue:
    """What is kept of a sub-Heinzel's work: its calls, without what looks like a key, and nothing else it was told."""
    messages = dict[int, list[JsonValue]]()
    for call in _read(body).calls:
        parts = messages.setdefault(call.together, [])
        parts.append({"part_kind": "tool-call", "tool_name": call.name, "tool_call_id": call.id, "args": call.args})
        if call.back is not None:
            back: dict[str, JsonValue] = {
                "tool_call_id": call.id,
                "content": call.back,
                "outside": call.outside is True,
            }
            parts.append({"part_kind": "tool-return", **back})
    return {
        "conversation": {
            "messages": [{"parts": messages.get(each, [])} for each in range(max(messages, default=-1) + 1)]
        }
    }


def _read(body: JsonValue) -> Copy:
    whole = cast("dict[str, Any]", body) if isinstance(body, dict) else {}
    copy, by_id = Copy(), dict[str, Kept]()
    for number, message in enumerate(whole.get("conversation", {}).get("messages", [])):
        wrote = list[str]()
        for part in message.get("parts", []):
            kind, call = part.get("part_kind"), str(part.get("tool_call_id", ""))
            if kind == "text":
                wrote.append(str(part.get("content") or "").strip())
            elif kind == "tool-call" and call not in by_id:
                kept = _call(part, call, number)
                kept.said, wrote = hidden("\n\n".join(text for text in wrote if text and not is_data(text))), []
                by_id[call] = kept
                copy.calls.append(kept)
            elif kind in {"tool-return", "retry-prompt"} and call in by_id:
                said = part.get("content")
                framed_in = _FRAME.search(json.dumps(said, ensure_ascii=False, default=str)) is not None
                by_id[call].outside = framed_in or part.get("outside")
                said, clean = _said(said), hidden(_said(_clean(_said(said))))
                by_id[call].back = clean
                by_id[call].hid |= clean != said or HIDDEN in clean
    return copy


def _call(part: dict[str, Any], call: str, number: int) -> Kept:
    name, args = str(part.get("tool_name", "")), part.get("args")
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except ValueError:
            args = {"text": args}
    args = cast("dict[str, JsonValue]", args) if isinstance(args, dict) else {}
    if name == "use_tool":  # the door to all others: what it opened is the call
        name, inner = str(args.get("name", "")), args.get("arguments")
        args = inner if isinstance(inner, dict) else {}
    given: dict[str, JsonValue] = {key: value for key, value in args.items() if value is not None}  # models fill in all
    clean = cast("dict[str, JsonValue]", hidden_in(given))
    return Kept(
        call,
        _plain(activity_name(name) if name.startswith("mcp__") else name),
        clean,
        number,
        hid=clean != given or HIDDEN in json.dumps(clean, ensure_ascii=False),
    )


def _plain(name: str) -> str:
    """The same for `note_write`, as the model calls it, and `note:write`, as the record does."""
    plain = re.sub(r"[^a-z0-9]+", "-", name.lower())
    return _RENAMED.get(plain, plain)


def _said(content: object) -> str:
    """What came back, as a person reads it: a text as it is, and data in lines."""
    content = for_a_person(_opened(content))
    if isinstance(content, str):
        for mark in set(_FRAME.findall(content)):
            content = _bare(content, mark)
    return content if isinstance(content, str) else json.dumps(content, ensure_ascii=False, indent=2)


def _bare(text: str, mark: str) -> str:
    """The text without the frame that tells the AI where a stranger's words end; no other word goes."""
    text = text.replace(_SAYS.format(mark=mark), "")
    return re.sub(rf"\n?</?[a-z-]{{1,40}}-{re.escape(mark)}([^>\n]*)>\n?", lambda tag: f"\n{tag[1].strip()}\n", text)


def _clean(content: object) -> object:
    return hidden_in(cast("JsonValue", _opened(content)))


def _opened(content: object) -> object:
    """What is in a text that is JSON itself; any other text as it is."""
    if isinstance(content, str) and content[:1] in {'"', "{", "["}:
        try:
            return json.loads(content)
        except ValueError:
            return text_that_was_cut(content) or content
    return content


def _joined(value: JsonValue) -> str:
    if isinstance(value, str):
        return value.strip()
    return ", ".join(filter(None, map(_joined, value))) if isinstance(value, list) else ""


__all__ = ["ANSWER_COPY", "Copy", "Kept", "calls_only", "copy_in", "forget"]
