"""Every call of a Heinzel, under the answer it was made for, from the first day on (ADR 0242).

The journal says which tool was called, when, how long it took and how it ended. What went in and what came back is in
the copy of the answer (`_done_copies`), as far as there is one. A call that started commands or sent a sub-Heinzel
stands as those do (`_step_ends`). A list is read in pieces, and a search stops after a moment and says how far back it
has looked.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._done_answers",
    "heinzel.modules.heinzel._done_command",
    "heinzel.modules.heinzel._done_hidden",
    "heinzel.modules.heinzel._done_searched",
    "heinzel.modules.heinzel._helper_record",
    "heinzel.modules.heinzel._made_files",
    "heinzel.modules.heinzel._not_done",
    "heinzel.modules.heinzel._said_language",
    "heinzel.modules.heinzel._step_ends",
    "heinzel.modules.heinzel._step_kinds",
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
from heinzel.modules.heinzel._done_answers import Answers, looks_for, short
from heinzel.modules.heinzel._done_command import ALL, DoneCommand
from heinzel.modules.heinzel._done_copies import ANSWER_COPY, Copy, Kept, copy_in
from heinzel.modules.heinzel._done_hidden import HIDDEN, hidden
from heinzel.modules.heinzel._done_models import (
    LONGEST,
    DoneAnswer,
    DoneCall,
    DoneCallOpened,
    DoneCalls,
    DoneField,
    DoneTool,
)
from heinzel.modules.heinzel._done_searched import Within, address_in, searched_in
from heinzel.modules.heinzel._helper_record import COPY as HELPER_COPY
from heinzel.modules.heinzel._helper_record import STARTED as HELPER_STARTED
from heinzel.modules.heinzel._helper_record import Helper, helpers_in
from heinzel.modules.heinzel._helper_record import whole as all_it_said
from heinzel.modules.heinzel._made_files import MadeThings
from heinzel.modules.heinzel._not_done import ending
from heinzel.modules.heinzel._said_language import LastLanguage, step_title
from heinzel.modules.heinzel._step_ends import CARDS, Work, helper_as, that_asked
from heinzel.modules.heinzel._step_kinds import SAID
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
_STOPS: Final = "processes"
"""The tool a Heinzel stops its own commands and sub-Heinzels with."""
_SEARCHED: Final = ("web:", "hz:web-")
_FOREIGN: Final = (*_SEARCHED, "mcp:")
"""Tools whose answer a stranger may have written."""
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

type Status = Literal[
    "running", "completed", "stopped", "proposed", "failed", "denied", "unchanged", "impossible", "dropped"
]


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
    over: int | None = None
    """Where its end stands in the journal."""
    asked: bool = False
    """Whether it put a question before its person."""
    outside: bool = False
    """Whether a stranger's words may be in what its commands printed or its sub-Heinzel said."""
    came: Status = "running"
    """How the call itself came back; `status` says how it went."""
    sent: str = ""
    """The sub-Heinzel it started."""
    calls: "list[_Call]" = field(default_factory=list)  # pyright: ignore[reportUnknownVariableType]
    commands: "list[Work]" = field(default_factory=list)  # pyright: ignore[reportUnknownVariableType]
    """The commands it started, the oldest first."""
    not_begun: int = 0
    """How many of its commands never began."""
    works: "list[Work]" = field(default_factory=list)  # pyright: ignore[reportUnknownVariableType]
    """All it started: its commands and the sub-Heinzel."""

    @property
    def status(self) -> Status:
        """How it went: as what it started does, once the call itself has come back or was left with its answer."""
        if self.came not in {"completed", "dropped"}:
            return self.came
        if any(work.ended is None for work in self.works):
            return "running"
        if self.not_begun or any(work.bad for work in self.works):
            return "failed"
        return "stopped" if any(work.state == "stopped" for work in self.works) else self.came

    @property
    def over_at(self) -> datetime | None:
        """When the last of it had ended; None while something still goes on, and where nobody wrote an end down."""
        ends = [self.ended, *(work.ended for work in self.works)] if self.came != "dropped" else self._ends_of_works()
        known = [end for end in ends if end is not None]
        return max(known) if known and len(known) == len(ends) else None

    def _ends_of_works(self) -> list[datetime | None]:
        return [work.ended for work in self.works]

    @property
    def wrong(self) -> bool:
        return self.status in _FAILED or bool(self.not_begun) or any(work.bad for work in self.works)


class Calls:
    """The calls of one Heinzel."""

    def __init__(
        self,
        crud: "SessionCrud",
        session: str,
        titles: "Titles",
        commands: Sequence["Work"] = (),
    ) -> None:
        """`commands`: those of this Heinzel as they stand now, the oldest first."""
        self._crud, self._session, self._titles = crud, session, titles
        self._events = crud.repository.control_read(session).events
        self._answers = Answers(crud, session, self._events)
        self._copies = defaultdict[str, list[SessionEvent]](list)
        """The copies of each answer and each sub-Heinzel."""
        self._begun = dict[str, SessionEvent]()
        """How each sub-Heinzel began."""
        self._helpers = helpers_in(self._events, session)
        self._over = set[str]()
        """The answers that are there, or were set aside."""
        self._running = dict[str, bool]()
        self._last = next((event.key for event in reversed(self._events) if event.kind == "interactive.started"), None)
        """The answer begun last: no other one can still be written."""
        self._speaking = set[str]()
        """The answers whose words between the steps are in the journal."""
        self._language = ""
        self.all = self._collect()
        """The Heinzel's own calls, the oldest first; those of a sub-Heinzel lie in the one that started it."""
        self._place(commands)

    # From the journal -------------------------------------------------------------------------------------------------

    def _collect(self) -> list[_Call]:  # noqa: C901 - one look at each record
        found, own = dict[str, _Call](), list[_Call]()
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
            elif event.kind in {"message.replied", "interactive.abandoned"}:
                self._over.add(key)
            else:
                self._beside(event, own)
        self._drop(own)
        for helper, calls in steps.items():
            for call in calls:
                if call.ended is None and not self._at_work(helper):
                    call.came = "dropped"
        folded = self._folded(own, steps)
        for call in folded:
            its = self._helpers.get(call.sent)
            call.outside = its is not None and its.outside
            for each in call.calls:
                each.outside = call.outside
        return folded

    def _at_work(self, helper: str) -> bool:
        its = self._helpers.get(helper)
        return its is not None and its.ended is None

    def _beside(self, event: SessionEvent, own: list[_Call]) -> None:
        """What else the journal says of an answer: who was sent, words between its steps, and that one had to ask."""
        if event.kind == HELPER_STARTED:
            self._begun[str(event.data.get("id"))] = event
        elif event.kind == SAID:
            self._speaking.add(event.turn or "")
        elif event.kind in CARDS:
            asked = that_asked(event, [call for call in own if call.turn == event.turn and call.over is None])
            if asked is not None:
                asked.asked = True

    @staticmethod
    def _ends(call: _Call, event: SessionEvent) -> None:
        ended, about = ending(event.data), event.data.get("about")
        if isinstance(about, str):
            call.about = about
        if ended is not None:
            call.ended, call.over = event.ts, event.seq
            waits = call.asked or event.data.get("proposed") is True
            call.came = "proposed" if waits else ended
            missing = event.data.get("not_begun")
            call.not_begun = missing if isinstance(missing, int) else 0

    def _drop(self, calls: list[_Call]) -> None:
        """Say of a call without an end whether its answer is still being written."""
        for call in calls:
            if call.ended is None and not self._runs(call.turn):
                call.came = "dropped"

    def _runs(self, turn: str) -> bool:
        """Whether this answer is still being written; looked up once."""
        if turn not in self._running:
            may = turn == self._last and turn not in self._over
            self._running[turn] = may and record_and_running(self._crud.repository, self._session, turn)[1]
        return self._running[turn]

    def _folded(self, own: list[_Call], steps: dict[str, list[_Call]]) -> list[_Call]:
        """Put the calls of each sub-Heinzel into the call that started it."""
        by_id = {(call.turn, call.id): call for call in own if call.id}
        for helper, begun in self._begun.items():
            sent = by_id.get((begun.turn or "", str(begun.data.get("call", ""))))
            if sent is None:  # nobody wrote down which call it was: it stands for itself
                sent = _Call(begun.seq, begun.turn or "", _HELPER, begun.ts, came="completed")
                own.append(sent)
            sent.sent, sent.calls = helper, steps.get(helper, [])
            sent.works.append(helper_as(self._helpers[helper]))
            sent.about = str(begun.data.get("name", "")) or sent.about
        return sorted(own, key=lambda call: call.seq)

    def _place(self, commands: Sequence["Work"]) -> None:
        """Put each command into the call that started it: `run` starts one call after the other."""
        runs = defaultdict[str, list[_Call]](list)
        for call in self._each():
            if call.name == "run":
                runs[call.turn if not call.helper else f"{call.turn}.{call.helper}"].append(call)
        for work in commands:
            for call in runs.get(work.turn, []):
                if call.at <= work.started and (call.ended is None or work.started <= call.ended):
                    call.commands.append(work)
                    call.works.append(work)
                    call.outside = call.outside or work.outside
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
        beside = [] if call.id else self.all if not call.helper else self._of_helper(call.helper)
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
            return self._titles(call.name, self._language)
        its = self._files.get(found[0])
        words = _READS.get(its.came_from if its is not None else "", self._titles(call.name))
        return step_title(self._language, words)

    # What is shown ----------------------------------------------------------------------------------------------------

    def _shown(self, call: _Call, only: "Callable[[_Call], bool] | None" = None, *, says: bool = False) -> DoneCall:
        """`says`: with the words before it, which only the copy has."""
        under = [each for each in call.calls if only is None or only(each)][:_ONE_HELPER]
        kept = None if call.about and not says else self._kept(call)
        about = call.about or (kept.about if kept is not None else "")
        return DoneCall(
            id=call.seq,
            at=call.at,
            seconds=_between(call.at, call.over_at),
            waited=_between(call.at, call.ended),
            tool=call.name,
            title=self._title(call, about),
            said=kept.said if says and kept is not None else "",
            about=short(hidden(self._named(about))),
            status=call.status,
            by_you=any(self._by_its_person(work) for work in call.works),
            commands=[work.id for work in call.commands],
            went=[
                DoneCommand(
                    id=work.id, state=work.state, how=work.how, code=work.code, by_you=self._by_its_person(work)
                )
                for work in call.commands
            ],
            commands_failed=call.not_begun + sum(work.bad for work in call.commands),
            not_begun=call.not_begun,
            helper=call.sent,
            calls=[self._shown(each) for each in under],
        )

    def _by_its_person(self, work: "Work") -> bool:
        """Whether its person stopped it: somebody did, and its Heinzel was not at its own list just then."""
        if not work.by_press or work.ended is None:
            return False
        stops = (call for call in self._each() if call.name == _STOPS and call.at <= work.ended)
        return all(call.ended is not None and call.ended < work.ended for call in stops)

    def of_helper(self, helper: str) -> list[DoneCall]:
        """What a sub-Heinzel did, the oldest first."""
        return [self._shown(call) for call in self._of_helper(helper)[:_ONE_HELPER]]

    def of_answer(self, turn: str) -> DoneCalls:
        """Every call of one answer, the oldest first, in the language its person wrote last before it."""
        calls = [call for call in self.all if call.turn == turn]
        if not calls:
            return DoneCalls()
        self._language = LastLanguage(self._crud, self._session, self._events, {}).before(calls[0].seq)
        shown = [self._shown(call, says=turn not in self._speaking) for call in calls]
        began = next((e.ts for e in self._events if e.kind == "interactive.started" and e.key == turn), None)
        return DoneCalls(answers=[DoneAnswer(why=self._answers.of(turn), calls=shown, began=began)])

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

    def opened(self, seq: int, *, whole: bool = False) -> DoneCallOpened:
        """What went into one call, and what came back. `whole`: nothing of it is cut, up to a million letters.

        Raises:
            HeinzelError: If there is no such call.
        """
        call = next((each for each in self._each() if each.seq == seq), None)
        if call is None:
            msg = "There is no such call here"
            raise HeinzelError(msg)
        kept, runs = self._kept(call), call.came == "running"
        fields = [] if kept is None else [DoneField(name=n, value=self._named(v)) for n, v in _fields(kept.args)]
        if (sent := self._helpers.get(call.sent)) is not None:
            return self._of_one_sent(call, sent, fields, whole=whole)
        # The copy ends where the answer searched the web: it has what was asked for in that step, and nothing after it.
        ends_there = kept is not None and kept.back is None and not runs and self._why_not(call) == "search"
        if kept is None or ends_there:
            return self._without_copy(call, [each for each in fields if len(each.value) <= _VALUE], runs=runs)
        back, most, longest = kept.back or "", ALL if whole else _VALUE, ALL if whole else LONGEST
        coming = kept.back is None and self._may_come(call)
        return DoneCallOpened(
            id=seq,
            copy_kept="yes",
            went_in=[each.model_copy(update={"value": each.value[:most]}) for each in fields],
            came_back=back[:longest],
            back_kept=kept.back is not None or coming or call.came == "dropped",
            whole=len(back) <= longest and all(len(each.value) <= most for each in fields),
            hidden=kept.hid,
            outside=call.outside or self._may_be_foreign(call, kept) or call.name.startswith(_FOREIGN),
            coming=coming,
        )

    def _may_come(self, call: _Call) -> bool:
        """Whether the copy may still get what came back: it is written behind a step, for a sub-Heinzel at its end."""
        return self._at_work(call.helper) if call.helper else self._runs(call.turn)

    def _may_be_foreign(self, call: _Call, kept: Kept) -> bool:
        """Whether a stranger's words may be in it; in doubt they may.

        An older copy of a sub-Heinzel does not say it of each call. Its end says it for all of them, but only
        when it did what it was sent for: every other end is written without it.
        """
        if kept.outside is not None or not call.helper:
            return kept.outside is not None and kept.outside is not False
        its = self._helpers.get(call.helper)
        return its is None or its.state != "done"

    def _of_one_sent(self, call: _Call, sent: Helper, fields: list[DoneField], *, whole: bool) -> DoneCallOpened:
        """A call that sent a sub-Heinzel: its task and what it found, from its own record, also after the answer."""
        try:
            said = all_it_said(self._crud.repository, sent)
        except (HeinzelError, OSError):  # the long text is no longer kept, its beginning is
            said = sent.answer
        clean, longest = hidden(said), ALL if whole else LONGEST
        fields = fields or [DoneField(name="task", value=hidden(sent.task))]
        most = ALL if whole else _VALUE
        return DoneCallOpened(
            id=call.seq,
            copy_kept="yes",
            went_in=[each.model_copy(update={"value": each.value[:most]}) for each in fields],
            came_back=clean[:longest],
            ended=hidden(sent.words) if helper_as(sent).bad and not clean else "",
            whole=len(clean) <= longest and all(len(each.value) <= most for each in fields),
            hidden=HIDDEN in clean or any(HIDDEN in each.value for each in fields),
            outside=sent.outside,
            coming=sent.ended is None,
        )

    def _without_copy(self, call: _Call, fields: list[DoneField], *, runs: bool) -> DoneCallOpened:
        """What the journal alone has: the words of a search and who got them, or the address of a page.

        `fields`: what went in, where a copy has that much.
        """
        web = call.name.startswith(_SEARCHED)
        beside = [(e.seq, e.over) for e in self._each() if e is not call and (e.turn, e.name) == (call.turn, call.name)]
        looked = self._crud, self._session, self._events, Within(call.turn, (call.seq, call.over), beside)
        search, address = (searched_in(*looked), address_in(*looked)) if web else (None, "")
        return DoneCallOpened(
            id=call.seq,
            copy_kept=self._why_not(call),
            went_in=[DoneField(name="address", value=address)] if address else [] if search is not None else fields,
            coming=runs or (self._why_not(call) == "no" and self._may_come(call)),
            searched=search,
        )

    def _why_not(self, call: _Call) -> Literal["run", "search", "no"]:
        if self._answers.of(call.turn).by == "job":
            return "run"
        beside = self._of_helper(call.helper) if call.helper else [each for each in self.all if each.turn == call.turn]
        return "search" if any(each.name.startswith(_SEARCHED) for each in beside) else "no"


def _between(began: datetime, ended: datetime | None) -> float | None:
    return max(0.0, (ended - began).total_seconds()) if ended is not None else None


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
