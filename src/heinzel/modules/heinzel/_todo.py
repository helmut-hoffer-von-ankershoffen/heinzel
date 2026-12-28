"""What a Heinzel has to do: a short checklist on its page, which outlives the talk and the night (ADR 0206).

It is the section “To do” of the Heinzel's own page, one line of Markdown for each item, so that its person can read
and change it by hand as well. A line hz does not understand is an open item and stays.

    - [ ] Choose the day · waiting for you: which one suits you
    - [ ] Book the van · stuck: no price · waits for a person: Nele · since 2026-12-26 12:40

The Heinzel sends its whole list. What its person added, ticked or took out since it last saw the list stays so.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._note_profile"]

import re
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Annotated, Final, Literal

from pydantic import AwareDatetime, ConfigDict, Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._note_models import NO_MARK, NoteBy, NoteMark
from heinzel.modules.heinzel._note_profile import Profiles, section_of
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel import Kernel

HEADING: Final = "To do"
MOST: Final = 30
MAX_WHAT: Final = 200
MAX_WHY: Final = 80
LONG: Final = timedelta(days=1)
"""How long something is stuck before the person hears of it, once."""

type TodoState = Literal["open", "doing", "waiting", "done", "stuck"]
type WaitsFor = Literal["command", "message", "time", "person"]

_LINE: Final = re.compile(r"\s*[-*+]\s+(?:\[(?P<mark>[ xX])\]\s*)?(?P<rest>.*\S)\s*")
_BETWEEN: Final = " · "
_SAID: Final = "your person knows"
_FOR_YOU: Final = "waiting for you"
_WAITS: Final = re.compile(r"waits for a (command|message|time|person)(?:: (.*))?")


class TodoItem(BaseModel):
    """One thing to do."""

    model_config = ConfigDict(extra="forbid")

    what: Annotated[str, Field(min_length=1, max_length=MAX_WHAT, description="What is to be done, in a few words.")]
    state: TodoState = Field(default="open", description="How it stands; `waiting` is for you, `doing` may be several.")
    why: Annotated[str, Field(max_length=MAX_WHY, description="Why it is stuck, or what it needs from you.")] = ""
    waits_for: WaitsFor | None = Field(default=None, description="The kind of thing it waits for; null for nothing.")
    waits_on: Annotated[str, Field(max_length=MAX_WHY, description="Which one: a name, a time, a command.")] = ""
    since: AwareDatetime | None = Field(default=None, description="Since when it is stuck.")
    said: bool = Field(default=False, description="Whether the person was told that it is stuck.")

    @property
    def key(self) -> str:
        """The same words are the same item, however they are written."""
        return " ".join(self.what.casefold().split())

    @property
    def line(self) -> str:
        """It as a line of its page."""
        parts = [f"- [{'x' if self.state == 'done' else ' '}] {self.what}"]
        if self.state == "doing":
            parts.append("doing")
        if self.state == "waiting":
            parts.append(f"{_FOR_YOU}: {self.why}" if self.why else _FOR_YOU)
        if self.state == "stuck":
            parts.append(f"stuck: {self.why}" if self.why else "stuck")
        if self.state != "done" and self.waits_for is not None:
            parts.append(f"waits for a {self.waits_for}{f': {self.waits_on}' if self.waits_on else ''}")
        if self.state == "stuck" and self.since is not None:
            parts.append(f"since {self.since.astimezone():%Y-%m-%d %H:%M}")
        if self.state == "stuck" and self.said:
            parts.append(_SAID)
        return _BETWEEN.join(parts)

    def long_stuck(self, now: datetime) -> bool:
        """Whether its person should hear now that it is stuck."""
        return self.state == "stuck" and not self.said and self.since is not None and now - self.since >= LONG


def _read_line(line: str) -> TodoItem | None:
    if (found := _LINE.fullmatch(line)) is None:
        rest = line.strip()
        return TodoItem(what=rest[:MAX_WHAT]) if rest else None
    what, *parts = found["rest"].split(_BETWEEN)
    fields: dict[str, object] = {}
    while parts and (known := _part(parts[-1])):
        fields = known | fields
        parts.pop()
    if found["mark"] in {"x", "X"}:
        fields = {"state": "done"}
    return TodoItem.model_validate({"what": _BETWEEN.join([what, *parts])[:MAX_WHAT], **fields})


def _part(text: str) -> dict[str, object]:
    """What hz wrote behind an item; nothing when somebody else did."""
    if text in {"doing", _SAID}:
        return {"state": "doing"} if text == "doing" else {"said": True}
    for word, state in (("stuck", "stuck"), (_FOR_YOU, "waiting")):
        if text == word or text.startswith(f"{word}: "):
            return {"state": state, "why": text.removeprefix(word).removeprefix(": ")[:MAX_WHY]}
    if (waits := _WAITS.fullmatch(text)) is not None:
        return {"waits_for": waits[1], "waits_on": (waits[2] or "")[:MAX_WHY]}
    if text.startswith("since "):
        try:
            return {"since": datetime.strptime(text, "since %Y-%m-%d %H:%M").astimezone()}
        except ValueError:
            return {}
    return {}


def items_of(text: str) -> list[TodoItem]:
    """The list as its section says it; the same words twice are one item."""
    return _once(item for line in text.splitlines() if (item := _read_line(line)) is not None)


def text_of(items: Iterable[TodoItem]) -> str:
    """The list as lines of Markdown."""
    return "\n".join(item.line for item in items)


def _once(items: Iterable[TodoItem]) -> list[TodoItem]:
    found = dict[str, TodoItem]()
    for item in items:
        found.setdefault(item.key, item)
    return list(found.values())


def _plain(item: TodoItem, before: TodoItem | None, now: datetime) -> TodoItem:
    """The item as hz keeps it: one line, and stuck since when it first was."""
    clean = {name: " ".join(getattr(item, name).replace("·", "-").split()) for name in ("what", "why", "waits_on")}
    stuck = item.state == "stuck"
    same = stuck and before is not None and before.state == "stuck"
    since = (before.since if same and before is not None else None) or now if stuck else None
    said = same and before is not None and before.said
    return item.model_copy(update={**clean, "since": since, "said": said})


def together(wanted: list[TodoItem], seen: list[TodoItem], now: list[TodoItem]) -> list[TodoItem]:
    """What the Heinzel wants, and what its person did since it last saw the list, which counts more."""
    was, there, wants = ({item.key: item for item in items} for items in (seen, now, wanted))
    kept = list[TodoItem]()
    for item in wanted:
        if item.key in was and item.key not in there:
            continue  # taken out meanwhile
        ticked = item.key in there and there[item.key].state == "done"
        kept.append(there[item.key] if ticked and (item.key not in was or was[item.key].state != "done") else item)
    return kept + [item for item in now if item.key not in was and item.key not in wants]


class Todos:
    """The lists of the Heinzels of whoever is signed in."""

    def __init__(self, kernel: "Kernel") -> None:
        """Look up where the pages are."""
        self._pages = Profiles(kernel)

    def read(self, session: str) -> tuple[list[TodoItem], NoteMark]:
        """The list, and what its page may repeat."""
        with self._pages.book.looking() as look:
            page = look.page_of(session)
        if page is None:
            return [], NO_MARK
        note = self._pages.book.opened(page)
        return items_of(section_of(note.text, HEADING)), note.head.mark

    def write(
        self, session: str, wanted: list[TodoItem], seen: list[TodoItem], by: NoteBy, mark: NoteMark
    ) -> list[TodoItem]:
        """Keep the whole list as the Heinzel sends it.

        Raises:
            HeinzelError: If it is too long.
        """

        def make(text: str) -> str:
            now, moment = items_of(text), datetime.now(UTC)
            before = {item.key: item for item in now}
            new = together(_once(_plain(item, before.get(item.key), moment) for item in wanted), seen, now)
            if len(new) > MOST:
                msg = f"{MOST} items are the most, and this would be {len(new)}. Leave out what is done"
                raise HeinzelError(msg)
            return text_of(new)

        return items_of(self._pages.change_section(session, HEADING, make, by, mark=mark))

    def change(self, session: str, do: Literal["add", "tick", "untick", "strike"], what: str) -> list[TodoItem]:
        """Do one thing to the list for its person.

        Raises:
            HeinzelError: If there is no such item, no words, or the list is full.
        """
        if not what.strip():
            msg = "Say what is to be done"
            raise HeinzelError(msg)
        one = _plain(TodoItem(what=what), None, datetime.now(UTC))

        def make(text: str) -> str:
            now = items_of(text)
            there = any(item.key == one.key for item in now)
            if do == "add":
                if len(now) >= MOST:
                    msg = f"{MOST} items are the most; take one out first"
                    raise HeinzelError(msg)
                return text_of(now if there else [*now, one])
            if not there:
                msg = "This is not on the list any more; reload to see how it stands"
                raise HeinzelError(msg)
            if do == "strike":
                return text_of(item for item in now if item.key != one.key)
            state: TodoState = "done" if do == "tick" else "open"
            return text_of(TodoItem(what=item.what, state=state) if item.key == one.key else item for item in now)

        return items_of(self._pages.change_section(session, HEADING, make, version=do in {"add", "strike"}))

    def told(self, session: str, items: list[TodoItem]) -> None:
        """Write down that the person hears of these."""
        keys = {item.key for item in items}

        def make(text: str) -> str:
            now = items_of(text)
            return text_of(item.model_copy(update={"said": True}) if item.key in keys else item for item in now)

        self._pages.change_section(session, HEADING, make, version=False)


__all__ = ["HEADING", "MAX_WHAT", "TodoItem", "Todos", "items_of", "text_of", "together"]
