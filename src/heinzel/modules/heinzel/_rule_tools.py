"""For a rule: what a tool answers that only reads (ADR 0264).

First hz's own tools and those of its plugins, as a widget reads them; then the tools of a server, but only at a place
its person lets the Heinzel use by itself. Whether it may is asked anew at each look. hz asks every five minutes at the
quickest, once for all rules of a Heinzel that want something of the same answer, and less often when it fails.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._artifact_models",
    "heinzel.modules.heinzel._artifact_reading",
    "heinzel.modules.heinzel._direct_tools",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_look_again",
    "heinzel.modules.heinzel._job_place_models",
    "heinzel.modules.heinzel._job_place_tools",
    "heinzel.modules.heinzel._job_unread",
    "heinzel.modules.heinzel._rule_files",
    "heinzel.modules.heinzel._rule_values",
    "heinzel.modules.heinzel._rule_words",
    "heinzel.modules.heinzel._two_places",
]

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from time import monotonic
from typing import TYPE_CHECKING, Any, Final, cast, override

from pydantic import ValidationError

from heinzel import CurrentUser, HeinzelError
from heinzel.kernel import ChatToolError
from heinzel.modules.heinzel._artifact_models import Read
from heinzel.modules.heinzel._artifact_reading import (
    NotReadError,
    Reading,
    ToolFailedError,
    in_an_answer,
    plain_name,
)
from heinzel.modules.heinzel._direct_tools import turn_toolbox
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_look_again import NothingPrivate
from heinzel.modules.heinzel._job_place_models import MayTools
from heinzel.modules.heinzel._job_place_tools import RunPlaces
from heinzel.modules.heinzel._job_unread import Unread
from heinzel.modules.heinzel._rule_files import OUTSIDE, as_entries, in_time
from heinzel.modules.heinzel._rule_models import Comparison
from heinzel.modules.heinzel._rule_sources import Entry, Look, Source, Value, as_kept
from heinzel.modules.heinzel._rule_values import (
    NothingThereError,
    in_a_phrase,
    refuse_a_clock,
    refuse_unlike,
    texts_of,
    value_of,
    wanted,
)
from heinzel.modules.heinzel._rule_words import of_others
from heinzel.modules.heinzel._two_places import clock_of, theirs
from heinzel.services.session._stays_private import keep_profile
from heinzel.spec._chat_tool_contracts import AUTHENTICATION
from heinzel.spec._place import from_outside

if TYPE_CHECKING:
    from heinzel.modules.heinzel._rule_sources import Language

_SAYS: Final = frozenset({"tool", "args", "way", "where", "take", "stamp"})
_SERVER: Final = "mcp__"
_OURS: Final = "hz"
_ANSWERS_IN: Final = 20.0
_TOGETHER: Final = 25.0
"""So many seconds one look spends on slow tools; the others are asked with the next one."""
_A_DAY: Final = 600
_LATER: Final = (10, 20, 40, 60)
"""After how many minutes a tool that failed is asked again."""
_LONGEST: Final = 20_000
TOO_MUCH: Final = {
    "system_doctor": "it runs every check hz has, which is too much for every few minutes",
}
"""The tools that only read and are refused all the same, by name: what costs AI belongs here, too."""


@dataclass(frozen=True, slots=True)
class _Answer:
    data: object
    foreign: bool
    why: str = ""


class ToolSource(Source):
    """A value in the answer of a tool."""

    every = least = timedelta(minutes=5)
    of_one = True
    private = True
    how = (
        '{"tool": "graph", "args": {}, "way": ["builds", 0, "state"]}: the answer of one of your tools that only '
        "looks, asked every 5 minutes or as every says; of hz, of a plugin, or of a server (mcp__name__tool) your "
        "person lets you use by yourself. way, where and take as for a file; in args $today and $days-ago-7 are days"
    )

    # Setting it -------------------------------------------------------------------------------------------------------

    @override
    def selected(self, look: Look, each: Comparison) -> Comparison:
        """With the tool as it is called now, and which program stands behind its name.

        Raises:
            HeinzelError: If hz may not ask it by itself, or it gives no whole answer.
            NothingThereError: If it says itself that it failed.
        """
        if from_outside():
            raise HeinzelError(OUTSIDE)
        if unknown := sorted(set(each.spec) - _SAYS):
            msg = f"A tool goes with args, way, where, take, not with {', '.join(unknown)[:80]}"
            raise HeinzelError(msg)
        name, args = each.spec["tool"], each.spec.get("args") or {}
        if not isinstance(name, str) or not name.strip() or not isinstance(args, dict):
            msg = "tool is the name of one tool, and args an object with its arguments"
            raise HeinzelError(msg)
        keep_profile(look.rights, args)
        if look.block_tool_args and args:
            msg = "A tool may receive no new arguments after this chat has heard private or outside data"
            raise HeinzelError(msg)
        _, kept = wanted(each.spec)
        name, args, stamp = _agreed_tool(look, name.strip(), args)
        stands = {"stamp": stamp} if stamp else {}
        whole = as_kept(each, {"tool": name, **({"args": args} if args else {}), **kept, **stands})
        answer = _answer(look, whole)
        if answer.why and answer.data is None and answer.foreign:
            msg = f"hz asked {name} just now, and it failed. Its words:\n{of_others([answer.why])}"
            raise NothingThereError(msg)
        if answer.why:
            msg = f"hz can't watch {name}: {answer.why}"
            raise HeinzelError(msg)
        return whole

    @override
    def fits(self, look: Look, each: Comparison) -> None:
        """Whether its answer has such a value.

        Raises:
            HeinzelError: If it can't be compared so.
            NothingThereError: If it has none.
        """
        refuse_a_clock(each)
        answer = _known(look, each)
        try:
            value = value_of(answer.data, wanted(each.spec)[0], theirs(look.now).date())
        except NothingThereError as exc:
            exc.strange = answer.foreign
            raise
        refuse_unlike(value, each.value)

    # Looking ----------------------------------------------------------------------------------------------------------

    @override
    def now(self, look: Look, each: Comparison, keep: dict[str, Any]) -> Value:
        del keep
        answer = _known(look, each)
        value = value_of(answer.data, wanted(each.spec)[0], theirs(look.now).date())
        shown = "empty" if value == "" else ""
        return Value(value, outside=answer.foreign or isinstance(value, str), strange=answer.foreign, shown=shown)

    @override
    def entries(self, look: Look, each: Comparison) -> list[Entry]:
        """The rows of its answer; each keeps its id while its text stays the same.

        Raises:
            HeinzelError: If it gave none.
        """
        return as_entries(texts_of(_known(look, each).data, wanted(each.spec)[0], theirs(look.now).date()))

    # In words ---------------------------------------------------------------------------------------------------------

    @override
    def named(self, each: Comparison) -> str:
        said = self.subject(each, "", "en")
        return f"{said}, asked with {json.dumps(args, ensure_ascii=False)}" if (args := each.spec.get("args")) else said

    @override
    def subject(self, each: Comparison, place: str, language: "Language") -> str:
        del place
        name = str(each.spec["tool"]).removeprefix(_SERVER).replace("__", ": ")
        where = {"en": f"in the answer of the tool “{name}”", "de": f"in der Antwort des Werkzeugs „{name}“"}[language]
        return in_a_phrase(each.spec, where, language)


# Which tool -----------------------------------------------------------------------------------------------------------


def _server_of(name: str) -> tuple[str, str] | None:
    """The server and its tool, if the name is one of a server; hz's own tools may be called like that, too."""
    space, _, tool = name.removeprefix(_SERVER).partition("__")
    return (space, tool) if name.startswith(_SERVER) and tool and space != _OURS else None


def _agreed_tool(look: Look, name: str, args: dict[str, Any]) -> tuple[str, dict[str, Any], str]:
    """The tool by the name it has, its arguments, and what stands behind the name.

    Raises:
        HeinzelError: If it is none that hz may ask by itself.
    """
    if (server := _server_of(name)) is not None:
        place = f"mcp:{server[0]}"
        may = next((may for may in _access(look).may if isinstance(may, MayTools) and may.place == place), None)
        if may is None:
            msg = (
                f"Your person has not let you use {place} by yourself. Ask them for this place first, then set the rule"
            )
            raise HeinzelError(msg)
        return name, args, may.stamp
    if why := TOO_MUCH.get(plain_name(name)):
        msg = f"hz does not ask {plain_name(name)} by itself: {why}"
        raise HeinzelError(msg)
    read = Reading(look.kernel, look.crud, look.session).agreed(_read_of(name, args))
    return read.tool, dict(read.args), read.stamp


def _read_of(name: str, args: Mapping[str, Any], stamp: str = "") -> Read:
    try:
        return Read(tool=name, args=dict(args), stamp=stamp)
    except ValidationError as exc:
        msg = f"This call does not fit: {exc.errors()[0]['msg'].removeprefix('Value error, ')}"
        raise HeinzelError(msg) from None


def _access(look: Look) -> Any:  # noqa: ANN401 - an Access, from a file that loads late
    with look.kernel.resolve(CurrentUser).local_read(AUTHENTICATION):
        return JobJournal(look.crud).access(look.session)


# Asking it ------------------------------------------------------------------------------------------------------------


def _known(look: Look, each: Comparison) -> _Answer:
    """The answer of a moment ago, or a new one.

    Raises:
        HeinzelError: If it gave none.
    """
    answer = _answer(look, each)
    if answer.why:
        raise HeinzelError(answer.why)
    return answer


def _answer(look: Look, each: Comparison) -> _Answer:
    call = json.dumps([each.spec["tool"], each.spec.get("args") or {}, each.spec.get("stamp", "")], sort_keys=True)
    key = f"tool\0{look.session}\0{call}"
    fresh = ToolSource.every - ToolSource.every / 10
    if (there := look.answers.get(key)) is not None and timedelta(0) <= look.now - there[0] < fresh:
        return cast("_Answer", there[1])
    if waits := _waits(look, call):
        return _Answer(None, foreign=False, why=waits)
    spent = look.answers.get(slow := f"spent\0{look.session}")
    took = cast("float", spent[1]) if spent is not None and spent[0] == look.now else 0.0
    if took >= _TOGETHER:
        return _Answer(None, foreign=False, why="other tools took long; hz asks it with the next look")
    began = monotonic()
    try:
        data, foreign = in_time(f"{look.kernel.settings.state_dir} {key}", _ANSWERS_IN, lambda: _asked(look, each))
        answer = _Answer(data, foreign, why="" if _is_whole(data) else "The answer was not complete")
    except ToolFailedError as exc:  # its own words are only for whoever sets the rule, in a frame
        answer = _Answer(None, foreign=True, why=str(exc)[:300] if look.trial else "the tool failed")
    except HeinzelError as exc:
        answer = _Answer(None, foreign=False, why=str(exc)[:300])
    look.answers[slow] = (look.now, took + monotonic() - began)
    _count(look, call, failed=bool(answer.why))
    look.answers[key] = (look.now, answer)
    return answer


def _asked(look: Look, each: Comparison) -> tuple[object, bool]:
    """What the tool says now, and whether somebody else wrote it.

    Raises:
        NotReadError: If it may not be asked any more.
        ToolFailedError: If it failed.
    """
    name, args = str(each.spec["tool"]), cast("dict[str, Any]", each.spec.get("args") or {})
    stamp = str(each.spec.get("stamp", ""))
    if (server := _server_of(name)) is None:
        return Reading(look.kernel, look.crud, look.session).answer(_read_of(name, args, stamp))
    user, rights = look.kernel.resolve(CurrentUser), cast("Any", NothingPrivate())
    with user.local_read(AUTHENTICATION):
        owner = user.principal().id
    if (box := turn_toolbox(look.kernel, look.session, owner, attended=False, rights=rights)) is None:
        msg = "No tools can be called here"
        raise NotReadError(msg)
    now = _access(look)
    if not any(isinstance(may, MayTools) and may.place == f"mcp:{server[0]}" and may.stamp == stamp for may in now.may):
        msg = "your person took this place back, or another program stands behind its name than the one they agreed to"
        raise NotReadError(msg)
    places = RunPlaces(look.kernel, box, rights, lambda: now, Unread())
    try:
        text = places.looked_up(f"mcp:{server[0]}", server[1], args)
    except ChatToolError as exc:
        first, _, others = str(exc).partition("\n")
        if others:  # the words of the server
            raise ToolFailedError(first) from None
        raise NotReadError(first) from None
    if len(text) > _LONGEST:
        msg = "The answer is too long; ask for less at once"
        raise NotReadError(msg)
    return in_an_answer(text), True


def _is_whole(data: object) -> bool:
    """Whether the answer doesn't say of itself that something is missing."""
    said = cast("dict[str, object]", data) if isinstance(data, dict) else dict[str, object]()
    return said.get("complete") is not False and not said.get("truncated")


# What it counts -------------------------------------------------------------------------------------------------------


def _counted(look: Look) -> dict[str, Any]:
    """The calls of this day, and which failed: kept with the Heinzel's memory, so a restart asks no more often."""
    mine, day = look.used.setdefault("tools", {}), theirs(look.now).date().isoformat()
    if mine.get("day") != day:
        mine.update(day=day, calls=0)
    failed = cast("dict[str, tuple[int, str]]", mine.setdefault("failed", {}))
    for call in [call for call, (_, until) in failed.items() if look.now - datetime.fromisoformat(until) > _FORGOTTEN]:
        del failed[call]
    return cast("dict[str, Any]", mine)


_FORGOTTEN: Final = timedelta(hours=2)


def _waits(look: Look, call: str) -> str:
    """Why it is not asked now; empty if it is."""
    mine = _counted(look)
    if mine["calls"] >= _A_DAY:
        return f"hz asked tools {_A_DAY} times today, which is the most; it goes on tomorrow"
    failed = cast("dict[str, tuple[int, str]]", mine["failed"])
    until = datetime.fromisoformat(failed[call][1]) if call in failed else look.now
    return f"it failed; hz asks it again at {clock_of(until)}" if look.now < until else ""


def _count(look: Look, call: str, *, failed: bool) -> None:
    mine = _counted(look)
    mine["calls"] += 1
    if not failed:
        mine["failed"].pop(call, None)
        return
    times = cast("dict[str, tuple[int, str]]", mine["failed"]).get(call, (0, ""))[0] + 1
    wait = timedelta(minutes=_LATER[min(times, len(_LATER)) - 1])
    mine["failed"][call] = [times, (look.now + wait).isoformat()]


__all__ = ["TOO_MUCH", "ToolSource"]
