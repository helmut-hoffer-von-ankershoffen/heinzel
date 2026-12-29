"""The record of the tasks that outside agents gave (ADR 0247): who gave which, what was said, and how each run ended.

It stands in a store of its own beside the messages. The words are bodies of it, so that they can be put away.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._session_bodies",
]

import hashlib
import json
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, cast

from pydantic import JsonValue, ValidationError

from heinzel import HeinzelError, SessionEvent, SessionWriter
from heinzel.modules.heinzel._session_bodies import BodyRef, immutable_body
from heinzel.services.session._outside_names import as_now
from heinzel.services.session._outside_tasks import ALL_OPEN, MOST_OPEN, MOST_WORDS, Agent, TaskState

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.services.session._session_store import SessionStore

GIVEN: Final = "task.given"
"""An agent gave a task, by the task's id."""
SAID: Final = "task.said"
"""An agent said something more about it."""
BEGAN: Final = "task.began"
"""A run began with all that was said until then, by the run's id."""
ENDED: Final = "task.ended"
"""That run is over: its answer, or why there is none."""
HELD: Final = "task.held"
"""It can't begin now, and why."""
STOPPED: Final = "task.stopped"
"""The agent stopped it."""
_MONTHS: Final = 3


def _nothing(_before: "dict[str, JsonValue]", _event: SessionEvent) -> "dict[str, JsonValue]":
    return {}


def _digest(*parts: str) -> str:
    return hashlib.sha256("\0".join(parts).encode(errors="surrogatepass")).hexdigest()


@dataclass(frozen=True, slots=True)
class Line:
    """One word of the talk, before it is read."""

    journal: str
    event: SessionEvent
    theirs: bool
    """Whether the agent said it; else it is the answer of a run."""


@dataclass(slots=True)
class Run:
    """One turn of the Heinzel for a task."""

    run_id: str
    at: datetime
    until: int
    """How many lines of the talk it began with."""
    ended: SessionEvent | None = None


@dataclass(slots=True)
class Known:
    """One task, as the record has it."""

    key: str
    agent: str
    agent_name: str
    client: str
    heinzel: str
    name: str
    given: SessionEvent
    lines: list[Line] = field(default_factory=list[Line])
    runs: list[Run] = field(default_factory=list[Run])
    held: str = ""
    stopped: datetime | None = None
    changed: datetime | None = None

    @property
    def by(self) -> Agent:
        """The agent that gave it."""
        return Agent(self.agent, self.agent_name, self.client)

    @property
    def running(self) -> Run | None:
        """The run that goes on."""
        return self.runs[-1] if self.runs and self.runs[-1].ended is None else None

    @property
    def waits(self) -> bool:
        """Whether the agent said something no run has begun with."""
        theirs = [index for index, line in enumerate(self.lines) if line.theirs]
        heard = self.runs[-1].until if self.runs else 0
        return self.stopped is None and self.running is None and bool(theirs) and theirs[-1] >= heard

    @property
    def goes_on(self) -> bool:
        """Whether something of it waits or is being done."""
        return self.stopped is None and (self.waits or self.running is not None)

    @property
    def unfinished(self) -> bool:
        """Whether it is not over: something of it goes on, or it asks the agent something."""
        return self.goes_on or self.state == "asks-you"

    @property
    def kinds(self) -> list[str]:
        """What private things its answers may repeat, all its runs together: a later one has heard the earlier."""
        return self._all("kinds")

    @property
    def cards(self) -> list[str]:
        """The questions it left for the person, answered or not."""
        return self._all("cards")

    @property
    def why(self) -> str:
        """Why its last run failed, or why none can begin."""
        return self.held or (str(_data(self.runs[-1]).get("why") or "") if self.runs else "")

    def _all(self, name: str) -> list[str]:
        found = [str(each) for run in self.runs for each in cast("list[str]", _data(run).get(name) or [])]
        return list(dict.fromkeys(found))

    @property
    def state(self) -> TaskState:
        """How it stands, but for what the person has to decide."""
        if self.stopped is not None:
            return "stopped"
        if self.running is not None:
            return "working"
        if self.waits or not self.runs:
            return "waiting"
        return cast("TaskState", _data(self.runs[-1])["state"])


def _data(run: Run) -> "dict[str, JsonValue]":
    return run.ended.data if run.ended is not None else {}


class OutsideJournal:
    """Reads and writes the tasks; whose they are is asked for here, so that no agent hears of another one's."""

    def __init__(self, crud: "SessionCrud") -> None:
        """Keep the owner's session store."""
        self.crud = crud

    @property
    def store(self) -> "SessionStore":
        """The owner's own store for the tasks."""
        return self.crud.repository.owner_store("outside", _nothing, "outside-v1")

    def _journals(self) -> list[str]:
        now = self.crud.clock()
        this = now.year * 12 + now.month - 1
        return [f"tasks-{month // 12}-{month % 12 + 1:02d}" for month in range(this - _MONTHS + 1, this + 1)]

    def files(self) -> tuple[Path, ...]:
        """The files somebody may write into next: this month's, and the next one's."""
        root, now = self.store.root, self.crud.clock()
        later = now.replace(day=1) + timedelta(days=32)
        return tuple(root / f"tasks-{each.year}-{each.month:02d}" / "session.jsonl" for each in (now, later))

    # What stands ------------------------------------------------------------------------------------------------------

    def all(self) -> dict[str, Known]:
        """Every task of the last months, by its id, oldest first.

        Raises:
            HeinzelError: If the record is damaged.
        """
        known = dict[str, Known]()
        for journal in self._journals():
            try:
                read = self.store.read(journal)
            except FileNotFoundError:
                continue
            if read.problem:
                msg = f"The tasks of outside agents can't be read: their journal {journal} is damaged"
                raise HeinzelError(msg)
            for event in read.events:
                _apply(known, event, journal)
        return known

    def of(self, agent: Agent) -> dict[str, Known]:
        """The tasks of this agent."""
        return {key: each for key, each in self.all().items() if each.agent == agent.key}

    def one(self, agent: Agent, task: str) -> Known:
        """This task, if it is this agent's.

        Raises:
            HeinzelError: If not; another one's is told the same as none.
        """
        if (known := self.of(agent).get(task)) is None:
            msg = "You have no task with this id"
            raise HeinzelError(msg)
        return known

    def words(self, line: Line) -> "dict[str, Any]":
        """What was said; empty when its words are lost."""
        data = line.event.data
        try:
            body = BodyRef.model_validate({name: data.get(name) for name in ("source", "body_id", "body_hash")})
            [said] = self.store.body(line.journal, body.body_id, expected_hash=body.body_hash)
        except (FileNotFoundError, ValidationError, ValueError):
            return {}
        return cast("dict[str, Any]", said) if isinstance(said, dict) else {}

    # What changes -----------------------------------------------------------------------------------------------------

    @contextmanager
    def _writer(self) -> Generator[SessionWriter]:
        """The journal of this month, for one short change.

        Yields:
            Its writer.
        """
        with self.store.writer(self._journals()[-1], wait=True) as writer:
            yield writer

    @contextmanager
    def working(self, heinzel: str) -> Generator[None]:
        """Hold the right to do the tasks of this Heinzel; it ends with the process.

        Raises:
            HeinzelError: If somebody else does them now (`busy`).
        """
        with self.store.writer(f"working-{heinzel}"):
            yield

    def give(self, agent: Agent, key: str, whom: tuple[str, str], words: "dict[str, JsonValue]") -> bool:
        """Keep a new task for `whom`, the Heinzel's session and name; False when this very call was there before.

        Raises:
            HeinzelError: If the id stands for something else, or the agent has too many open.
        """
        same = _digest(json.dumps(words, sort_keys=True))
        with self._writer() as writer:
            mine = self.of(agent)
            if (before := mine.get(key)) is not None:
                _the_same(before.given, same)
                return False
            if sum(each.goes_on for each in mine.values()) >= MOST_OPEN:
                msg = f"You have {MOST_OPEN} open tasks, and that is all at a time; look at them, or stop one"
                raise HeinzelError(msg)
            if sum(each.goes_on for each in self.all().values()) >= ALL_OPEN:
                msg = f"All agents together have {ALL_OPEN} open tasks here, and that is all at a time; try again later"
                raise HeinzelError(msg)
            body = immutable_body(writer, "task", words, control=True).model_dump(mode="json")
            who = {
                "agent": agent.key,
                "agent_name": agent.name,
                "client": agent.client,
                "heinzel": whom[0],
                "name": whom[1],
            }
            writer.append(GIVEN, key=key, data={**who, "digest": same, **body})
            return True

    def say(self, agent: Agent, task: str, text: str, request: str | None, *, since: datetime | None = None) -> bool:
        """Keep one more word about it; False when this very call was there before.

        `since`: when its person last spoke, as far as this task goes; the agent's words are counted from there.

        Raises:
            HeinzelError: If the task is stopped or not this agent's, the id stands for something else, or the agent has
                said all it may before its person speaks.
        """
        words: dict[str, JsonValue] = {"text": text}
        same = _digest(task, text)
        with self._writer() as writer:
            known = self.one(agent, task)
            # The key as it was when the task was given: the same call sent again after an update is still the same.
            who, call = str(known.given.data["agent"]), request if request is not None else f"line {len(known.lines)}"
            key = f"said-{_digest(who, task, call)[:40]}"
            if (before := next((each.event for each in known.lines if each.event.key == key), None)) is not None:
                _the_same(before, same)
                return False
            if known.stopped is not None:
                msg = "This task is stopped; give a new one"
                raise HeinzelError(msg)
            # An agent that waits for each answer and speaks again would else go round in a circle with the Heinzel.
            if sum(each.theirs and (since is None or each.event.ts > since) for each in known.lines) >= MOST_WORDS:
                msg = (
                    f"You have said {MOST_WORDS} things in this task without a word of its person, so this one was not "
                    "taken. Do not go on in a new task: tell the person what you need. This task goes on once they "
                    f"answer a card of it or write to {known.name} in hz"
                )
                raise HeinzelError(msg)
            body = immutable_body(writer, "said", words, control=True).model_dump(mode="json")
            writer.append(SAID, key=key, data={"task": task, "digest": same, **body})
            return True

    def begin(self, task: str, run_id: str, heard: int) -> bool:
        """A run begins with the `heard` lines of the talk; False when that is no longer how the task stands."""
        with self._writer() as writer:
            known = self.all()[task]
            if not known.waits or len(known.lines) != heard:
                return False
            writer.append(BEGAN, key=run_id, data={"task": task, "until": heard})
            return True

    def end(self, task: str, run_id: str, state: TaskState, text: str, *, why: str = "", **private: list[str]) -> None:
        """That run is over; the first end counts.

        `kinds`: what of the person's its answer may repeat; `cards`: the questions it left for them; `lost`: those of
        earlier runs that could not be read any more when it began.
        """
        with self._writer() as writer:
            running = self.all()[task].running
            if running is None or running.run_id != run_id:
                return
            body = immutable_body(writer, "answer", {"text": text}, control=True).model_dump(mode="json")
            lists = {name: cast("JsonValue", private.get(name, [])) for name in ("kinds", "cards", "lost")}
            data = {"task": task, "state": state, "why": why, **lists, **body}
            writer.append(ENDED, key=run_id, data=data)

    def hold(self, task: str, why: str) -> None:
        """It can't begin now; the same reason again is no news."""
        with self._writer() as writer:
            if self.all()[task].held != why:
                writer.append(HELD, data={"task": task, "why": why})

    def stop(self, agent: Agent, task: str) -> Known:
        """The agent wants no more of it; how it stood before.

        Raises:
            HeinzelError: If it is not this agent's.
        """
        with self._writer() as writer:
            known = self.one(agent, task)
            if known.unfinished:
                writer.append(STOPPED, data={"task": task})
            return known

    def stop_if_gone(self, known: Known) -> bool:
        """Whether its Heinzel was deleted for good, which has no record any more (ADR 0148); an open task then ends."""
        if self.crud.repository.deletion_state(known.heinzel) == "live":
            return False
        if known.unfinished:
            self.stop(known.by, known.key)
        return True


def task_id(agent: Agent, request: str | None, chance: str) -> str:
    """The id of a new task: the same for the same `request` of the same agent."""
    said = ("request", agent.key, request) if request is not None else ("chance", agent.key, chance)
    return f"task-{_digest(*said)[:32]}"


def _the_same(before: SessionEvent, digest: str) -> None:
    if before.data.get("digest") != digest:
        msg = "This `request` stands for something else already; take a new one"
        raise HeinzelError(msg)


def _apply(known: dict[str, Known], event: SessionEvent, journal: str) -> None:
    """Let one more record count; one of a later hz is passed over."""
    data, key = cast("Mapping[str, Any]", event.data), event.key or ""
    if event.kind == GIVEN:
        agent, agent_name = as_now(str(data["agent"]), str(data["agent_name"]))
        heinzel, name = str(data["heinzel"]), str(data["name"])
        first = Line(journal, event, theirs=True)
        known[key] = Known(
            key, agent, agent_name, str(data.get("client", "")), heinzel, name, event, [first], changed=event.ts
        )
        return
    if (task := known.get(str(data.get("task", "")))) is None:
        return
    match event.kind:
        case "task.said":
            task.lines.append(Line(journal, event, theirs=True))
        case "task.began":
            task.runs.append(Run(key, event.ts, int(data["until"])))
            task.held = ""
        case "task.ended" if (run := task.running) is not None and run.run_id == key:
            run.ended = event
            task.lines.append(Line(journal, event, theirs=False))
        case "task.held":
            task.held = str(data["why"])
        case "task.stopped":
            task.stopped = event.ts
        case _:
            return
    task.changed = event.ts


LONG_AGO: Final = timedelta(days=30)
"""What did not change for so long is left out of a look at all of them."""

__all__ = ["LONG_AGO", "Known", "Line", "OutsideJournal", "Run", "task_id"]
