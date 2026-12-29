"""Makes the one call behind a value of a page, exactly as agreed, and takes the rows out of its answer (ADR 0238).

Only an operation of hz or of an installed plugin that is known to read only can be such a call: no server of somebody
else, no web page, no message. It goes out as this Heinzel with nobody watching, through the tool policy that every call
of a Heinzel passes, so what is closed to it stays closed here. For the person's own data only their Always counts.

What comes back is a value or it is not: an answer that says it is not complete, that names a problem or lacks the field
is a failed look, and never a zero.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._native_repeat",
    "heinzel.modules.heinzel._session_crud",
]

import hashlib
import json
import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from difflib import get_close_matches
from typing import TYPE_CHECKING, Any, Final, cast

from heinzel import HeinzelError, clean_text
from heinzel.kernel import ChatTool, ChatToolError, CurrentUser, McpChatSessions, chat_tools
from heinzel.modules.heinzel._artifact_models import MAX_ROWS, Cell, Read, Row
from heinzel.modules.heinzel._data_journal import always_since
from heinzel.modules.heinzel._native_repeat import choices_in
from heinzel.modules.heinzel._session_crud import SessionCrud, is_retired
from heinzel.services.ai._callers import calling
from heinzel.services.core._browser import BROWSER_MODULE
from heinzel.services.session._data_guard import kinds_behind
from heinzel.spec._untrusted import framed

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import JsonValue

    from heinzel.kernel import Kernel
    from heinzel.spec._private_data import DataKind, DataRead, DataRights

_AUTHENTICATION: Final = "mcp-stdio"
_OURS_TOO: Final = re.compile(r"^(?:mcp__)?hz(?:__|[._:/])")
"""How an AI may begin the name of a tool of hz: `mcp__hz__sm_merged_by`, `hz.sm_merged_by`."""
_TEXT: Final = 200
_COLUMNS: Final = 20
_WHY: Final = 200
_NOT_HERE: Final = (BROWSER_MODULE,)
"""Modules whose reads look at something a person has open; nobody is there for that."""
_CUT: Final = "…(cut)"
_SAYS, _OPENS, _, _CLOSES = (
    re.escape(line).replace("MARK", "(?P=mark)") for line in framed("", mark="MARK").split("\n")
)
_FRAME: Final = re.compile(
    rf"\A(?:[^\n]*\n)?{_SAYS.replace('(?P=mark)', '(?P<mark>[A-Za-z0-9_-]+)', 1)}\n"
    rf"{_OPENS.removesuffix('>')}[^>]*>\n(?P<text>.*)\n{_CLOSES}\s*\Z",
    re.DOTALL,
)
"""hz's frame around words of others, known again as `framed` writes it; before the person's own data stands one more
line."""
_MOMENT: Final = re.compile(r"\$(today|now|hour|days-ago-(\d{1,3})|hours-ago-(\d{1,3}))\Z")
MOMENTS: Final = "$today, $days-ago-7 (a day like 2027-01-31), $now, $hour (the last full hour), $hours-ago-24"


ONCE: Final = (
    "The tool of a server they connected can't feed a widget. If you have read it already, draw it now in your answer "
    "with a ```chart block (over time) or ```bars (to compare), and say that it shows what you read just now"
)
"""What a Heinzel does instead: without it, it told its person that no chart can be drawn at all."""

_WRONG: Final = ("problem", "problems", "error", "errors", "warning", "warnings")


class NotReadError(HeinzelError):
    """The look brought no value; the text says why, for the card."""


class ToolFailedError(NotReadError):
    """The tool itself said that it failed: these are its words, not hz's."""


@dataclass(frozen=True, slots=True)
class Got:
    """What one look brought."""

    rows: list[Row]
    as_of: datetime
    private: bool
    """Whether it is the person's own data."""
    foreign: bool
    """Whether words of somebody else may stand in it."""
    whole: bool = True
    """False when it says itself that something is still missing: it can be drawn, and no rule is for it."""
    once: bool = False
    """Whether it could only be read because the person said "This time": hz can't read it again by itself."""
    lists: tuple[str, ...] = ()
    """The names of the lists in it when it is one row that holds nothing else to show: each needs its own `pick`."""


class _Unwatched:
    """The rights of a call with nobody there: the person's Always, asked anew each time, and nothing else.

    It keeps no record for a turn, for no turn hears the answer.
    """

    def __init__(self, kernel: "Kernel", crud: SessionCrud, session: str, turn: "DataRights | None") -> None:
        self._kernel, self._crud, self._session, self._turn = kernel, crud, session, turn
        self.private = self.foreign = self.once = False
        self.in_a_turn = turn is not None

    def holds(self, kind: "DataKind") -> bool:
        """Whether they said Always, or, for a look inside a turn, what holds in that turn."""
        if self.always(kind):
            return True
        said = self._turn is not None and self._turn.holds(kind) is True
        self.once = self.once or said
        return said

    def always(self, kind: "DataKind") -> bool:
        with self._kernel.resolve(CurrentUser).local_read(_AUTHENTICATION):  # a tool's call has no identity of its own
            events = self._crud.repository.control_read(self._session).events
        return not is_retired(events) and kind in always_since(events)

    def refusal(self, kind: "DataKind") -> str | None:
        if self.holds(kind):
            return None
        # Their chat asks them, as for any other reading in this turn.
        asked = self._turn.refusal(kind) if self._turn is not None else None
        return asked or f"You have not said that it may always read your {kind}"

    def note_read(self, what: "DataRead") -> None:
        del what
        self.private = True

    def note_stranger(self, where: str) -> None:
        del where
        self.foreign = True

    def keeps_in(self) -> bool:
        """Whether a model that read private data wrote the arguments just now, with nobody there to see it."""
        return self._turn is not None and self._turn.keeps_in()

    def note_kept_in(self) -> None:
        """No turn went without anything."""


def _filled(value: "JsonValue", now: datetime) -> "JsonValue":
    """A moment in the place of its word; every other text is as it was agreed."""
    if isinstance(value, dict):
        return {key: _filled(each, now) for key, each in value.items()}
    if isinstance(value, list):
        return [_filled(each, now) for each in value]
    if not isinstance(value, str) or (found := _MOMENT.match(value)) is None:
        return value
    here = now.astimezone()
    word, days, hours = found.groups()
    if days or word == "today":
        return (here.date() - timedelta(days=int(days or 0))).isoformat()
    if word == "now":
        return here.isoformat(timespec="seconds")
    full = here.replace(minute=0, second=0, microsecond=0)
    return (full - timedelta(hours=int(hours or 1))).isoformat(timespec="seconds")


def digest(read: Read) -> str:
    """What the person's word is for: this tool of this plugin, these arguments, this part of the answer."""
    said = json.dumps([read.tool, read.stamp, read.args, read.pick], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(said.encode()).hexdigest()


def plain_name(tool: str) -> str:
    """The tool as hz calls it, without what an AI sees before it."""
    return _OURS_TOO.sub("", tool.strip()).replace("-", "_").replace(".", "_")


class Reading:
    """The looks of one Heinzel."""

    def __init__(self, kernel: "Kernel", crud: SessionCrud, session: str, turn: "DataRights | None" = None) -> None:
        """Keep the workspace, the store and whose looks they are.

        `turn`: the rights of the turn in which the call was written; None when hz makes it again by itself. Such a call
        has frozen arguments: nothing that was read since can be in them.
        """
        self._kernel, self._crud, self._session = kernel, crud, session
        self._rights = _Unwatched(kernel, crud, session, turn)

    def _tool(self, name: str) -> ChatTool:
        """The tool, if it is one hz may call again and again.

        Raises:
            NotReadError: If it isn't there, or does more than read.
        """
        if not self._kernel.provides(McpChatSessions):
            msg = "No tools can be called here"
            raise NotReadError(msg)
        user = self._kernel.resolve(CurrentUser)
        with user.using(None), user.local_read(_AUTHENTICATION):
            actions = self._kernel.resolve(McpChatSessions).heinzel_actions(self._session)
        offered = chat_tools(self._kernel, actions, attended=False, rights=self._rights)
        found = next((each for each in offered if each.name == plain_name(name)), None)
        if found is None:
            near = get_close_matches(plain_name(name), [each.name for each in offered if each.read_only], n=3)
            mean = f"; do you mean {' or '.join(near)}?" if near else f". {ONCE}"
            msg = f"There is no tool {plain_name(name)} of hz or of a plugin that hz could call by itself{mean}"
            raise NotReadError(msg)
        if found.kind != "operation" or not found.read_only or found.item.record.qualname in _NOT_HERE:
            msg = f"{found.name} does more than read, so hz never calls it by itself"
            raise NotReadError(msg)
        return found

    def is_of_a_plugin(self, name: str) -> bool:
        """Whether this tool that only reads is a plugin's; False when hz can't tell."""
        try:
            return self._tool(name).item.record.origin.builtin is False
        except HeinzelError:
            return False

    @staticmethod
    def _stamp(tool: ChatTool) -> str:
        record = tool.item.record
        return f"{record.origin.distribution}:{record.qualname}.{tool.item.operation.name}"

    def agreed(self, read: Read) -> Read:
        """The call with what hz knows of the tool, for the record.

        Raises:
            NotReadError: If hz can't make this call.
        """
        tool = self._tool(read.tool)
        # Said again tomorrow, the day of today is another one: a model that writes its date means "until now".
        today = datetime.now(UTC).astimezone().date().isoformat()
        args = {name: "$today" if each == today else each for name, each in read.args.items()}
        return read.model_copy(update={"tool": tool.name, "args": args, "stamp": self._stamp(tool), "frozen": ""})

    def is_private(self, read: Read) -> bool:
        """Whether it reads the person's own data."""
        return bool(self._kinds(read))

    def _kinds(self, read: Read) -> "tuple[DataKind, ...]":
        tool = self._tool(read.tool)
        return kinds_behind(tool.item.operation, tool.item.record.module.lets)[0]

    def may_repeat(self, read: Read) -> bool:
        """Whether hz may read it by itself later: the person's own data only with their Always."""
        return all(self._rights.always(kind) for kind in self._kinds(read))

    def choices(self, read: Read) -> dict[str, set[str]]:
        """The fixed words each argument of this tool can take."""
        return choices_in(self._tool(read.tool).schema())

    def now(self, read: Read, *, again: bool = False) -> Got:
        """Make the call once. `again`: nobody asked for it just now, so it must be the call the person's word is for.

        Raises:
            NotReadError: If it may not go out any more, or brought no value.
        """
        self._refuse_retired()
        if again and (read.asks or read.frozen != digest(read)):
            msg = "You have not said yes to this look yet"
            raise NotReadError(msg)
        tool, now = self._same_tool(read), datetime.now(UTC)
        try:
            answer = self._called(tool, read, now)
            rows, whole = rows_of(answer, read.pick), _is_whole(_on_the_way(answer, read.pick))
        except (ChatToolError, NotReadError) as exc:
            if self._rights.private and self._rights.in_a_turn:  # the words would tell its model something of the data
                msg = "it gave no value with these args and this pick"
                raise NotReadError(msg) from None
            raise NotReadError(_why(str(exc))) from None
        return Got(
            rows,
            _from_when(answer, now),
            self._rights.private,
            self._rights.foreign,
            whole,
            self._rights.once,
            _lists_in(_on_the_way(answer, read.pick)[-1]),
        )

    def _refuse_retired(self) -> None:
        if is_retired(self._crud.repository.control_read(self._session).events):
            msg = "This Heinzel is retired"
            raise NotReadError(msg)

    def _same_tool(self, read: Read) -> ChatTool:
        """The tool that was agreed.

        Raises:
            NotReadError: If it is gone, or another one has its name now.
        """
        tool = self._tool(read.tool)
        if self._stamp(tool) != read.stamp:
            msg = f"{tool.name} is another tool now than the one you said yes to"
            raise NotReadError(msg)
        return tool

    def _called(self, tool: ChatTool, read: Read, now: datetime) -> object:
        self._rights.private = self._rights.foreign = self._rights.once = False
        arguments = cast("dict[str, Any]", _filled(cast("JsonValue", read.args), now))
        with calling(tool.caller):
            text = str(tool.call(arguments))
        return _parsed(text)

    def answer(self, read: Read) -> tuple[object, bool]:
        """What the tool answers, whole, and whether words of somebody else may stand in it; for a rule (ADR 0264).

        Raises:
            NotReadError: If it may not be asked any more, or its answer was cut.
            ToolFailedError: If it failed.
        """
        self._refuse_retired()
        tool = self._same_tool(read)
        if not self.may_repeat(read):
            msg = f"your person has not said that you may always read what {tool.name} tells"
            raise NotReadError(msg)
        try:
            answer = self._called(tool, read, datetime.now(UTC))
        except ChatToolError as exc:
            raise ToolFailedError(_why(str(exc))) from None
        return answer, self._rights.foreign or tool.item.record.origin.builtin is False


def _why(text: str) -> str:
    """The reason in one line, without the frame around the words of a service."""
    lines = [
        each for each in clean_text(text).splitlines() if each.strip() and not each.startswith(("<", "Everything "))
    ]
    said = " ".join(" ".join(lines).split())
    return said if len(said) <= _WHY else f"{said[: _WHY - 1].rstrip()}…"


def _parsed(text: str) -> object:
    """The answer without hz's frame around it.

    Raises:
        NotReadError: If it was cut, or is no JSON.
    """
    if (around := _FRAME.search(text)) is not None:
        text = around["text"]
    if text.endswith(_CUT):
        msg = "The answer is too long; ask for less at once"
        raise NotReadError(msg)
    try:
        return json.loads(text)
    except ValueError:
        msg = "The answer has no fields to take a value from"
        raise NotReadError(msg) from None


def _from_when(answer: object, now: datetime) -> datetime:
    """From when the answer is, as it says itself; else from now. Nothing is from the future."""
    said = cast("dict[str, object]", answer).get("as_of") if isinstance(answer, dict) else None
    try:
        at = datetime.fromisoformat(str(said))
    except ValueError:
        return now
    return min(at.astimezone(UTC), now) if at.tzinfo is not None else now


def _on_the_way(answer: object, pick: str) -> list[object]:
    """The answer, and each part of it down to the one the path names: fields and places in a list, no expression.

    Raises:
        NotReadError: If it isn't there.
    """
    way = [answer]
    for part in filter(None, re.split(r"[./]|\[(\d+)\]", pick.removeprefix("$").strip())):
        here = way[-1]
        if isinstance(here, dict) and part in here:
            way.append(cast("dict[str, object]", here)[part])
        elif isinstance(here, list) and part.isdigit() and int(part) < len(cast("list[object]", here)):
            way.append(cast("list[object]", here)[int(part)])
        else:
            msg = f"The answer has no {pick}"
            raise NotReadError(msg)
    return way


def _is_whole(way: list[object]) -> bool:
    """Whether no part on the way says of itself that something is missing.

    Raises:
        NotReadError: If one says that something went wrong.
    """
    whole = True
    for each in way:
        if not isinstance(each, dict):
            continue
        said = cast("dict[str, object]", each)
        if any(said.get(name) for name in _WRONG):
            msg = "The tool answered with a problem"
            raise NotReadError(msg)
        whole = whole and said.get("complete") is not False and not said.get("truncated")
    return whole


def _listed(answer: object) -> object:
    """Without a path: the one list of rows an answer holds, else the answer as it is."""
    if isinstance(answer, dict):
        held: list[object] = list(cast("dict[str, object]", answer).values())
        lists = [at for at, each in enumerate(held) if isinstance(each, list)]
        return held[lists[0]] if len(lists) == 1 else cast("object", answer)
    return answer


def _lists_in(found: object) -> tuple[str, ...]:
    """The lists of rows beside each other in an answer without a number of its own."""
    if not isinstance(found, dict):
        return ()
    held = cast("dict[str, object]", found)
    lists = {name: cast("list[object]", each) for name, each in held.items() if isinstance(each, list)}
    numbers = any(isinstance(each, int | float) and not isinstance(each, bool) for each in held.values())
    if numbers or len(lists) < 2 or not any(isinstance(row, dict) for rows in lists.values() for row in rows):  # noqa: PLR2004
        return ()
    return tuple(clean_text(name)[:60] for name in lists)[:_COLUMNS]


def _cell(value: object) -> Cell:
    if value is None or isinstance(value, bool | int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            msg = "The answer holds something that is no number"
            raise NotReadError(msg)
        return value
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = " ".join(clean_text(text).split())
    return text if len(text) <= _TEXT else f"{text[: _TEXT - 1]}…"


def rows_of(answer: object, pick: str) -> list[Row]:
    """The rows an answer holds at `pick`; a single number or text is one row with `value`.

    Raises:
        NotReadError: If the answer is not whole, has no such part, or it is too long.
    """
    way = _on_the_way(answer, pick)
    found = way[-1] if pick.strip() else _listed(answer)
    if not _is_whole(way) and not isinstance(found, list):
        msg = "The answer was not complete"
        raise NotReadError(msg)
    if found is None or isinstance(found, bool):
        msg = f"{pick or 'The answer'} is no number, text or list"
        raise NotReadError(msg)
    many = cast("list[object]", found) if isinstance(found, list) else [found]
    if len(many) > MAX_ROWS:
        msg = f"The answer has more than {MAX_ROWS} rows; ask for less at once"
        raise NotReadError(msg)
    rows = list[Row]()
    for each in many:
        fields = cast("Mapping[str, object]", each) if isinstance(each, dict) else {"value": each}
        rows.append({clean_text(str(key))[:60]: _cell(value) for key, value in list(fields.items())[:_COLUMNS]})
    return rows


def in_an_answer(text: str) -> object:
    """What the answer of a server's tool holds, for a rule (ADR 0264).

    Raises:
        NotReadError: If it was cut, or is no JSON.
    """
    return _parsed(text)


__all__ = [
    "MOMENTS",
    "Got",
    "NotReadError",
    "Reading",
    "ToolFailedError",
    "digest",
    "in_an_answer",
    "plain_name",
    "rows_of",
]
