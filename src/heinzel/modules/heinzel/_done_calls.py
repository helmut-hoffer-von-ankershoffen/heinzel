"""Every call of a Heinzel, under the answer it was made for, from the first day on (ADR 0242).

The journal says which tool was called, when, how long it took and how it ended. What went in and what came back is in
the copy of the answer (`_done_copies`), as far as there is one. A list is read in pieces, and a search stops after a
moment and says how far back it has looked.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._done_answers",
    "heinzel.modules.heinzel._done_hidden",
    "heinzel.modules.heinzel._helper_record",
    "heinzel.modules.heinzel._made_files",
    "heinzel.modules.heinzel._not_done",
    "heinzel.modules.heinzel._turn_at_rest",
]

import json
import re
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import cached_property
from typing import TYPE_CHECKING, Final, Literal, cast

from pydantic import JsonValue

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._command_models import Command
from heinzel.modules.heinzel._done_answers import Answers, looks_for, short
from heinzel.modules.heinzel._done_copies import ANSWER_COPY, Copy, Kept, copy_in
from heinzel.modules.heinzel._done_hidden import hidden
from heinzel.modules.heinzel._done_models import (
    LONGEST,
    DoneAnswer,
    DoneCall,
    DoneCallOpened,
    DoneCalls,
    DoneField,
    DoneTool,
)
from heinzel.modules.heinzel._helper_record import COPY as HELPER_COPY
from heinzel.modules.heinzel._helper_record import ENDED as HELPER_ENDED
from heinzel.modules.heinzel._helper_record import STARTED as HELPER_STARTED
from heinzel.modules.heinzel._made_files import MadeThings
from heinzel.modules.heinzel._not_done import ending
from heinzel.modules.heinzel._turn_at_rest import record_and_running

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._thing_models import Thing
    from heinzel.modules.heinzel._turn_progress import Titles

PIECE: Final = 60
"""So many calls come at once, and then the rest of the oldest answer among them."""
_ONE_ANSWER: Final = 300
_ONE_HELPER: Final = 100
_SECONDS: Final = 2.0
"""So long one search looks through the copies."""
_VALUE: Final = 20_000
_HELPER: Final = "hz:helper"
_SEARCHED: Final = ("web:", "hz:web-")
_READ: Final = "file:read"
_READS: Final = {
    "here": "Read a file it made",
    "mail": "Read a file from a mail",
    "web": "Read a file from the web",
    "": "Read a file",
}
"""Where it came from, for one its person did not give in the chat; empty for one hz no longer knows."""
_FILE: Final = re.compile(r"\bf-\w{6}\b")
_FAILED: Final = frozenset({"failed", "denied", "impossible"})

type Status = Literal["running", "completed", "proposed", "failed", "denied", "unchanged", "impossible", "dropped"]


@dataclass(slots=True)
class _Call:
    """One call as the journal tells it."""

    seq: int
    turn: str
    name: str
    at: datetime
    id: str = ""
    about: str = ""
    helper: str = ""
    """The sub-Heinzel that made it; empty for the Heinzel's own."""
    ended: datetime | None = None
    status: Status = "running"
    sent: str = ""
    """The sub-Heinzel it started."""
    calls: "list[_Call]" = field(default_factory=list)  # pyright: ignore[reportUnknownVariableType]
    commands: list[tuple[str, bool]] = field(default_factory=list[tuple[str, bool]])
    """The commands it started, each with whether it failed."""

    @property
    def wrong(self) -> bool:
        return self.status in _FAILED or any(failed for _, failed in self.commands)


class Calls:
    """The calls of one Heinzel."""

    def __init__(
        self,
        crud: "SessionCrud",
        session: str,
        titles: "Titles",
        commands: Sequence[tuple[Command, bool]] = (),
    ) -> None:
        """`commands`: those of this Heinzel, each with whether it failed."""
        self._crud, self._session, self._titles = crud, session, titles
        self._events = crud.repository.control_read(session).events
        self._answers = Answers(crud, session, self._events)
        self._copies = defaultdict[str, list[SessionEvent]](list)
        """The copies of each answer and each sub-Heinzel."""
        self._helpers = dict[str, SessionEvent]()
        self.all = self._collect()
        """The Heinzel's own calls, the oldest first; those of a sub-Heinzel lie in the one that started it."""
        self._place(commands)

    # From the journal -------------------------------------------------------------------------------------------------

    def _collect(self) -> list[_Call]:  # noqa: C901 - one look at each record
        found, own, ended, over = dict[str, _Call](), list[_Call](), set[str](), set[str]()
        steps = defaultdict[str, list[_Call]](list)
        for event in self._events:
            data, key = event.data, event.key or ""
            if event.kind in {"interactive.tool", "helper.step"}:
                call = found.get(key.rsplit("-", 1)[0])
                helper = str(data.get("id", "")) if event.kind == "helper.step" else ""
                if call is None:
                    given = data.get("call" if helper else "id")
                    call = _Call(event.seq, event.turn or "", str(data.get("tool")), event.ts, str(given or ""))
                    call.helper = helper
                    found[key.rsplit("-", 1)[0]] = call
                    (steps[helper] if helper else own).append(call)
                self._ends(call, event)
            elif event.kind in {ANSWER_COPY, HELPER_COPY}:
                self._copies[str(data.get("helper") or event.turn)].append(event)
            elif event.kind == HELPER_STARTED:
                self._helpers[str(data.get("id"))] = event
            elif event.kind == HELPER_ENDED:
                ended.add(str(data.get("id")))
            elif event.kind in {"message.replied", "interactive.abandoned"}:
                over.add(key)
        self._drop(own, over)
        for helper, calls in steps.items():
            for call in calls:
                if call.ended is None and helper in ended:
                    call.status = "dropped"
        return self._folded(own, steps)

    @staticmethod
    def _ends(call: _Call, event: SessionEvent) -> None:
        ended, about = ending(event.data), event.data.get("about")
        if isinstance(about, str):
            call.about = about
        if ended is not None:
            call.ended = event.ts
            call.status = "proposed" if event.data.get("proposed") is True else ended

    def _drop(self, calls: list[_Call], over: set[str]) -> None:
        """Say of a call without an end whether its answer is still being written."""
        running = dict[str, bool]()
        for call in calls:
            if call.ended is None and call.turn not in running:
                running[call.turn] = call.turn not in over and self._runs(call.turn)
            if call.ended is None and not running[call.turn]:
                call.status = "dropped"

    def _runs(self, turn: str) -> bool:
        return record_and_running(self._crud.repository, self._session, turn)[1]

    def _folded(self, own: list[_Call], steps: dict[str, list[_Call]]) -> list[_Call]:
        """Put the calls of each sub-Heinzel into the call that started it."""
        by_id = {(call.turn, call.id): call for call in own if call.id}
        for helper, begun in self._helpers.items():
            sent = by_id.get((begun.turn or "", str(begun.data.get("call", ""))))
            if sent is None:  # nobody wrote down which call it was: it stands for itself
                sent = _Call(begun.seq, begun.turn or "", _HELPER, begun.ts, status="completed")
                own.append(sent)
            sent.sent, sent.calls = helper, steps.get(helper, [])
            sent.about = str(begun.data.get("name", "")) or sent.about
        return sorted(own, key=lambda call: call.seq)

    def _place(self, commands: Sequence[tuple[Command, bool]]) -> None:
        """Put each command into the call that started it: `run` starts one call after the other."""
        runs = defaultdict[str, list[_Call]](list)
        for call in self._each():
            if call.name == "run":
                runs[call.turn if not call.helper else f"{call.turn}.{call.helper}"].append(call)
        for about, failed in commands:
            for call in runs.get(about.turn, []):
                if call.at <= about.started and (call.ended is None or about.started <= call.ended):
                    call.commands.append((about.id, failed))
                    break

    def _each(self) -> Iterator[_Call]:
        for call in self.all:
            yield call
            yield from call.calls

    # From the copies --------------------------------------------------------------------------------------------------

    def _copy(self, call: _Call) -> Copy | None:
        return copy_in(self._crud, self._session, self._copies[call.helper or call.turn])

    def _kept(self, call: _Call) -> Kept | None:
        copy = self._copy(call)
        if copy is None:
            return None
        beside = self.all if not call.helper else self._of_helper(call.helper)
        same = [each.seq for each in beside if (each.turn, each.name) == (call.turn, call.name)]
        return copy.of(call.id, call.name, same.index(call.seq) if call.seq in same else 0, len(same))

    def _of_helper(self, helper: str) -> list[_Call]:
        return next((call.calls for call in self.all if call.sent == helper), list[_Call]())

    # Files, by the names their person knows ---------------------------------------------------------------------------

    @cached_property
    def _files(self) -> "dict[str, Thing]":
        ever = datetime.fromtimestamp(0, UTC)  # also those hz no longer keeps: their names it still knows
        return {each.file: each for each in MadeThings(self._crud, self._session).all(ever, self._events)}

    def _named(self, said: str) -> str:
        """`said` with the name of each file of the talk in place of what the AI calls it."""
        return _FILE.sub(lambda found: hidden(its.name) if (its := self._files.get(found[0])) else found[0], said)

    def _title(self, call: _Call, about: str) -> str:
        """What the call was; `about`: as the AI said it. hz's own words for it say "a file you gave it"."""
        if call.name != _READ or (found := _FILE.search(about)) is None:
            return self._titles(call.name)
        its = self._files.get(found[0])
        return _READS.get(its.came_from if its is not None else "", self._titles(call.name))

    # What is shown ----------------------------------------------------------------------------------------------------

    def _shown(self, call: _Call, only: "Callable[[_Call], bool] | None" = None) -> DoneCall:
        under = [each for each in call.calls if only is None or only(each)][:_ONE_HELPER]
        kept = None if call.about else self._kept(call)
        about = call.about or (kept.about if kept is not None else "")
        return DoneCall(
            id=call.seq,
            at=call.at,
            seconds=max(0.0, (call.ended - call.at).total_seconds()) if call.ended is not None else None,
            tool=call.name,
            title=self._title(call, about),
            about=short(hidden(self._named(about))),
            status=call.status,
            commands=[which for which, _ in call.commands],
            commands_failed=sum(failed for _, failed in call.commands),
            helper=call.sent,
            calls=[self._shown(each) for each in under],
        )

    def of_helper(self, helper: str) -> list[DoneCall]:
        """What a sub-Heinzel did, the oldest first."""
        return [self._shown(call) for call in self._of_helper(helper)[:_ONE_HELPER]]

    def page(self, *, before: str = "", words: str = "", tool: str = "", failed: bool = False) -> DoneCalls:
        """A piece of the list, the newest answer first.

        Raises:
            HeinzelError: If `before` is no place in it.
        """
        if before and not before.isdecimal():
            msg = "hz doesn't know this place in the list"
            raise HeinzelError(msg)
        until = int(before) if before else None
        holds, stop = looks_for(words) if words.strip() else None, time.monotonic() + _SECONDS

        def fits(call: _Call) -> bool:
            return (
                (not tool or call.name == tool)
                and (not failed or call.wrong)
                and (holds is None or self._holds(call, holds))
            )

        found, last = list[tuple[_Call, bool]](), None
        more = False
        for call in reversed(self.all):
            if until is not None and call.seq >= until:
                continue
            full = len(found) >= PIECE and call.turn != (last.turn if last is not None else "")
            if full or len(found) >= _ONE_ANSWER or (holds is not None and time.monotonic() > stop):
                more = True
                break
            last, mine = call, fits(call)
            if mine or any(map(fits, call.calls)):
                found.append((call, mine))
        answers = dict[str, DoneAnswer]()
        for call, mine in found:
            answer = answers.setdefault(call.turn, DoneAnswer(why=self._answers.of(call.turn), calls=[]))
            answer.calls.insert(0, self._shown(call, None if mine else fits))
        return DoneCalls(
            answers=list(answers.values()),
            tools=self._tools(),
            before=str(last.seq) if more and last is not None else "",
            looked_to=last.at if more and last is not None and holds is not None else None,
        )

    def _holds(self, call: _Call, holds: "Callable[[str], bool]") -> bool:
        asked = self._answers.of(call.turn)
        said = "\n".join([self._title(call, call.about), hidden(self._named(call.about)), asked.asked, asked.job])
        if holds(said):
            return True
        kept = self._kept(call)
        return kept is not None and holds(f"{said}\n{self._named(kept.all_words())}")

    def _tools(self) -> list[DoneTool]:
        counted = Counter(call.name for call in self._each())
        return [DoneTool(tool=name, title=self._titles(name), calls=count) for name, count in counted.most_common()]

    def opened(self, seq: int) -> DoneCallOpened:
        """What went into one call, and what came back.

        Raises:
            HeinzelError: If there is no such call.
        """
        call = next((each for each in self._each() if each.seq == seq), None)
        if call is None:
            msg = "There is no such call here"
            raise HeinzelError(msg)
        kept = self._kept(call)
        if kept is None:
            return DoneCallOpened(id=seq, copy_kept=self._why_not(call))
        back = kept.back or ""
        fields = [DoneField(name=name, value=self._named(value)) for name, value in _fields(kept.args)]
        return DoneCallOpened(
            id=seq,
            copy_kept="yes",
            went_in=[each.model_copy(update={"value": each.value[:_VALUE]}) for each in fields],
            came_back=back[:LONGEST],
            whole=len(back) <= LONGEST and all(len(each.value) <= _VALUE for each in fields),
            hidden=kept.hid,
        )

    def _why_not(self, call: _Call) -> Literal["run", "search", "no"]:
        if self._answers.of(call.turn).by == "job":
            return "run"
        beside = self._of_helper(call.helper) if call.helper else [each for each in self.all if each.turn == call.turn]
        return "search" if any(each.name.startswith(_SEARCHED) for each in beside) else "no"


def _fields(args: dict[str, JsonValue]) -> Iterable[tuple[str, str]]:
    """What went in; commands with the names the Heinzel gave them.

    Yields:
        The name of each thing, and what it was.
    """
    for name, value in args.items():
        if name == "commands" and isinstance(value, list) and all(isinstance(each, dict) for each in value):
            for each in cast("list[dict[str, JsonValue]]", value):
                yield str(each.get("name") or name), str(each.get("command") or "")
        elif isinstance(value, str):
            yield name, value
        else:
            yield name, json.dumps(value, ensure_ascii=False, indent=2)


__all__ = ["PIECE", "Calls"]
