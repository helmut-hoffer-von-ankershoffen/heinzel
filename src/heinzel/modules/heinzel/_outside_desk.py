"""Where outside agents ask for Heinzels: who is there, a task, how it stands (ADR 0247).

Every call says which agent asks, and each hears of its own tasks only. What an answer may repeat of the person's data
stays here until they allow it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._job_turn",
    "heinzel.modules.heinzel._message_road",
    "heinzel.modules.heinzel._next_in_line",
    "heinzel.modules.heinzel._other_heinzels",
    "heinzel.modules.heinzel._outside_agents",
    "heinzel.modules.heinzel._outside_ask",
    "heinzel.modules.heinzel._outside_places",
    "heinzel.modules.heinzel._outside_room",
    "heinzel.modules.heinzel._outside_runs",
    "heinzel.modules.heinzel._outside_shut",
    "heinzel.modules.heinzel._outside_turn",
    "heinzel.modules.heinzel._own_reach",
    "heinzel.modules.heinzel._rule_sides",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_progress",
]

import contextlib
import re
import secrets
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final

from heinzel import CurrentUser, HeinzelError, Kernel, SessionEvent
from heinzel.modules.heinzel._data_journal import WORDS
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_times import when_in_words
from heinzel.modules.heinzel._job_turn import kinds_of, places_of
from heinzel.modules.heinzel._message_road import MessageRoad
from heinzel.modules.heinzel._next_in_line import of_the_person
from heinzel.modules.heinzel._other_heinzels import Living, Others
from heinzel.modules.heinzel._outside_agents import OutsideAgents
from heinzel.modules.heinzel._outside_ask import ASKED, KIND_OF, is_asked, kept_here, refused
from heinzel.modules.heinzel._outside_journal import LONG_AGO, Known, OutsideJournal, task_id
from heinzel.modules.heinzel._outside_places import LOST, NOT_DONE, not_heard, not_made, placed, pressed_at
from heinzel.modules.heinzel._outside_room import on_no_card, stop
from heinzel.modules.heinzel._outside_runs import OutsideTasks, open_cards, pressed, pressed_words, role_outside
from heinzel.modules.heinzel._outside_shut import shut_out
from heinzel.modules.heinzel._outside_turn import NOT_SUGGESTED, SUGGESTED, question_of, step_words
from heinzel.modules.heinzel._own_reach import service_runs
from heinzel.modules.heinzel._rule_sides import LEFT_OUT, for_others, title_for_others
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_progress import turn_steps
from heinzel.services.session._outside_tasks import (
    OPEN,
    Agent,
    Find,
    Found,
    Give,
    Job,
    Look,
    Result,
    Said,
    Say,
    Step,
    Stop,
    Task,
    Tasks,
    There,
    Waits,
    You,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._user_chat import UserChatService
    from heinzel.spec._run_changes import Card

GLANCE: Final = 0.5
"""So many seconds until a look that waits for a change looks again."""
_CHANGES: Final = OPEN - {"asks-you"}
"""What a look waits for: a task that asks the agent changes by nothing but its answer."""
_STEPS: Final = 30
_ASKED: Final = 200
_WAITS: Final = "The person's yes to a change that the Heinzel suggested"
_GONE: Final = "This Heinzel is not there any more"
_LONG: Final = timedelta(minutes=2)
"""So long after its last change a task that still waits was picked up by the background service, if that runs."""
_NO_SERVICE: Final = (
    "hz's background service does not run, so nothing begins it by itself; its person can switch that on"
)


class OutsideDesk:
    """What the tools of outside agents call."""

    def __init__(self, kernel: Kernel, crud: "SessionCrud", chat: "UserChatService", tasks: OutsideTasks) -> None:
        self._kernel, self._crud, self._chat, self._tasks = kernel, crud, chat, tasks

    @property
    def _journal(self) -> OutsideJournal:
        return self._tasks.journal

    @property
    def _agents(self) -> OutsideAgents:
        return OutsideAgents(self._journal)

    @contextmanager
    def _at_home(self, agent: Agent) -> Generator[None]:
        """Work with the owner's own records, for this call only; the agent's name has no right to them.

        Raises:
            HeinzelError: If the person sent the agent away.

        Yields:
            Nothing.
        """
        with self._kernel.resolve(CurrentUser).local("daemon"):
            self._agents.require_let_in(agent)
            with contextlib.suppress(HeinzelError, OSError):  # when it was here last is only for the list
                self._agents.note(agent, datetime.now(UTC))
            yield

    def after_the_start(self) -> None:
        """Pick up what was left when hz ended."""
        self._tasks.after_the_start()

    # Who is there -----------------------------------------------------------------------------------------------------

    def find(self, agent: Agent, asked: Find) -> Found:
        """Who is there; who fits the words best comes first."""
        with self._at_home(agent):
            known = self._journal.all()
            here = [self.there(each, known) for each in self._living()]
            road = self._kernel.resolve(MessageRoad) if self._kernel.provides(MessageRoad) else None
            far = [
                There(heinzel=each.name, on=each.workspace_name or "another computer", there=False)
                for each in (road.there() if road is not None else ())
            ]
            away = [name for name, _ in road.away()] if road is not None else []
            found = sorted([*here, *far], key=lambda each: -_fits(each, asked.words)) if asked.words else [*here, *far]
            mine = [each for each in known.values() if each.agent == agent.key]
            return Found(heinzels=found, not_there=away, you=You(name=agent.name, open=sum(map(_is_open, mine))))

    def _living(self) -> list[Living]:
        return Others(JobJournal(self._crud), "", hears_all=False).living()

    def there(self, one: Living, known: dict[str, Known]) -> There:
        journal = JobJournal(self._crud)
        others, access = Others(journal, "", hears_all=False), journal.access(one.session)
        reads = [f"reads its person's {WORDS[kind]}" for kind in sorted(kinds_of(access))]
        places = [f"looks things up at {place.name or place.place}" for place in places_of(access)]
        return There(
            heinzel=others.heard_name(one),
            on="here",
            role=role_outside(journal, one),
            can=["looks things up in the web", *reads, *places],
            jobs=[
                Job(title=title_for_others(each.job), when=for_others(each.job.when, when_in_words))
                for each in others.told(one)
            ],
            busy=self._tasks.is_busy(one.session),
            waiting=sum(each.heinzel == one.session and _is_open(each) for each in known.values()),
        )

    def _whom(self, asked: Give) -> tuple[str, str]:
        """The Heinzel that is meant, or the one that fits best and has the least to do.

        Raises:
            HeinzelError: If nobody is called so, or more than one.
        """
        living, others = self._living(), Others(JobJournal(self._crud), "", hears_all=False)
        if not living:
            msg = "There is no Heinzel here yet; the person makes the first one in hz"
            raise HeinzelError(msg)
        if (by_id := next((each for each in living if each.session == asked.to), None)) is not None:
            return by_id.session, others.heard_name(by_id)  # two of them may have the same name
        if wanted := _plain(asked.to):
            named = [each for each in living if _plain(others.heard_name(each)) == wanted]
            if len(named) == 1:
                return named[0].session, others.heard_name(named[0])
            if named:
                msg = f"More than one Heinzel is called “{asked.to}”; the person can give one another name"
                raise HeinzelError(msg)
            road = self._kernel.resolve(MessageRoad) if self._kernel.provides(MessageRoad) else None
            if far := [each for each in (road.there() if road is not None else ()) if _plain(each.name) == wanted]:
                msg = f"{far[0].name} lives on {far[0].workspace_name}; give it the task at the hz there"
                raise HeinzelError(msg)
            there = ", ".join(others.heard_name(each) for each in living)
            msg = f"Nobody here is called “{asked.to}”. There are: {there}"
            raise HeinzelError(msg)
        known = self._journal.all()
        found = [(self.there(each, known), each) for each in living]
        best = max(found, key=lambda each: (_fits(each[0], asked.task), not each[0].busy, -each[0].waiting))
        return best[1].session, best[0].heinzel

    # Tasks ------------------------------------------------------------------------------------------------------------

    def give(self, agent: Agent, asked: Give) -> Task:
        """Keep the task and have the Heinzel begin; the same `request` again gives the same task."""
        with self._at_home(agent):
            mine = self._journal.of(agent)
            key = _given_before(agent, asked.request, mine) or task_id(agent, asked.request, secrets.token_hex(16))
            before = mine.get(key)
            whom = (before.heinzel, before.name) if before is not None else self._whom(asked)
            words = asked.model_dump(mode="json", include={"task", "done_when", "by"}, exclude_defaults=True)
            if asked.to:
                words["to"] = _plain(asked.to)
            if self._journal.give(agent, key, whom, words):
                self._tasks.look([whom[0]])
            return self._told(agent, self._journal.one(agent, key))

    def look(self, agent: Agent, asked: Look, ends: Callable[[], bool] = lambda: False) -> Tasks:
        """How they stand; with `wait` it stays until one stands differently, or the time is over."""
        with self._at_home(agent):
            until, first = time.monotonic() + asked.wait, None
            while True:
                now = datetime.now(UTC)
                known = [self._journal.one(agent, asked.task)] if asked.task else [*self._journal.of(agent).values()]
                told = [self._told(agent, each) for each in known]
                stands = [(each.task, each.state, each.changed_at) for each in told]
                first = first or stands
                since = asked.since.astimezone(UTC) if asked.since is not None else None
                new = [each for each in told if since is None or each.changed_at > since]
                changed = stands != first or (since is not None and bool(new))
                over = time.monotonic() >= until or ends() or not any(each.state in _CHANGES for each in told)
                if changed or over:
                    break
                time.sleep(min(GLANCE, max(until - time.monotonic(), 0)))
            self._agents.require_let_in(agent)  # the person may have sent it away while it waited
            if asked.task is None and since is None:
                new = [each for each in new if now - each.changed_at < LONG_AGO]
            return Tasks(tasks=new, now=now)

    def say(self, agent: Agent, asked: Say) -> Task:
        """Say something more about a task; the Heinzel goes on with it."""
        with self._at_home(agent):
            known = self._journal.one(agent, asked.task)
            spoke = _spoke(
                known,
                self._crud.repository.control_read(known.heinzel).events,
                placed(self._kernel, known.heinzel, known.cards).cards,
            )
            if self._journal.say(agent, asked.task, asked.text, asked.request, since=spoke):
                self._tasks.look([known.heinzel])
            return self._told(agent, self._journal.one(agent, asked.task))

    def stop(self, agent: Agent, asked: Stop) -> Task:
        """Stop a task, and take back what of it waits for the person; what is over already stays as it is."""
        with self._at_home(agent):
            stop(self._kernel, self._journal, agent, asked.task)
            return self._told(agent, self._journal.one(agent, asked.task))

    # What an agent hears ----------------------------------------------------------------------------------------------

    def _told(self, agent: Agent, known: Known) -> Task:
        """One task, without a word that may repeat what the Heinzel read of its person's data."""
        journal, agents = self._journal, self._agents
        if gone := journal.stop_if_gone(known):
            known = journal.one(agent, known.key)
        held = kept_here(known.kinds, agents, agent)
        never = bool(held) and refused(held, agents, agent)
        asks = bool(held) and not gone and is_asked(self._crud, known, agent, held)
        words = [(line, journal.words(line)) for line in known.lines]
        events = [] if gone else self._crud.repository.control_read(known.heinzel).events
        there = placed(self._kernel, known.heinzel, known.cards)
        asked, waits = str(words[0][1].get("task", "")), _waits(known, events, there.cards)
        decided = pressed(events, known.cards) | pressed_at(there.cards)
        # What was said before the last run began, that run has heard.
        new = [yes for yes, at in decided.values() if known.runs and at > known.runs[-1].at]
        ends = not_made(there.cards, known.runs[-1].at) if known.runs else {}
        ended = known.runs[-1].ended if known.runs else None
        full = on_no_card(known)
        state = "done" if full and known.state == "declined" else known.state
        if state == "done" and not waits and (not_heard(known, there.lost) or ends.keys() & NOT_DONE):
            state = "failed"
        elif state == "done" and (waits or asks or never or False in new or "gone" in ends):
            state = "declined" if (never or not asks) and not waits else "needs-the-person"
        state = "declined" if full and state == "done" else state
        doing, did = _steps(known, events)
        report = next((str(said.get("text", "")) for line, said in reversed(words) if not line.theirs), "")
        shows = ended is not None and known.state in {"done", "asks-you", "declined", "stopped"} and bool(report)
        shows = shows and not gone  # what was kept back never goes out after its Heinzel
        return Task(
            task=known.key,
            to=known.name,
            state=state,
            asked=asked if len(asked) <= _ASKED else f"{asked[:_ASKED]}…",
            given_at=known.given.ts,
            changed_at=max(
                [
                    known.changed or known.given.ts,
                    *_decided(known, agents, agent),
                    *(at for _, at in decided.values()),
                    *(card.decided for card in there.cards if card.decided is not None),
                ]
            ),
            doing=doing,
            did=did,
            question=question_of(report) if known.state == "asks-you" and not held and not gone else None,
            waits_for=waits,
            result=Result(text=report, at=ended.ts) if shows and not held and ended is not None else None,
            held_back=_held(held, report, never=never, asks=asks) if held and shows else None,
            why=_GONE
            if gone
            else _why(known)
            or self._behind(known)
            or _ended(full, _after(new), *ends.values(), LOST if there.lost else None),
            talk=[
                Said(
                    by=known.agent_name if line.theirs else known.name, text=str(said.get("text", "")), at=line.event.ts
                )
                for line, said in words[1:]
                if line.theirs or (not held and not gone and said.get("text"))
            ],
        )

    def _behind(self, known: Known) -> str | None:
        """What a task waits for that nothing holds back: what comes before it, or somebody who begins it."""
        if known.state != "waiting":
            return None
        since = known.changed or known.given.ts
        same = [
            each for each in self._journal.all().values() if each.heinzel == known.heinzel and each.key != known.key
        ]
        earlier = [each for each in same if each.waits and (each.changed or each.given.ts) < since]
        before = sum(each.running is not None for each in same) + len(earlier) - len(shut_out(earlier))
        if before:
            return f"It begins after {before} other task{'s' if before > 1 else ''}"
        if self._tasks.is_busy(known.heinzel):
            return "It begins when the Heinzel is free"
        return _NO_SERVICE if datetime.now(UTC) - since > _LONG and service_runs(self._kernel) is False else None


def _waits(known: Known, events: "Sequence[SessionEvent]", there: "Sequence[Card]") -> list[Waits]:
    """What of it the person still has to decide; `there`: its cards about connected places."""
    asked = set(open_cards(events)) & set(known.cards) if known.cards else set[str]()
    return [Waits(what=_WAITS) for _ in range(len(asked) + sum(card.state == "waits" for card in there))]


def _given_before(agent: Agent, request: str | None, mine: dict[str, Known]) -> str | None:
    """The task that this very call gave, also when hz kept the agent's name with quotation marks then."""
    if request is None:
        return None
    names = {str(each.given.data["agent"]) for each in mine.values()}
    return next((key for each in names if (key := task_id(Agent(each, agent.name), request, "")) in mine), None)


def _spoke(known: Known, events: "Sequence[SessionEvent]", there: "Sequence[Card]") -> datetime | None:
    """When the person last pressed on a card of this task, or wrote to its Heinzel themselves; None if never.

    `there`: its cards about connected places.
    """
    hears = {event.key for event in events if event.kind == ASKED and event.key and event.data.get("task") == known.key}
    pressed_ones = pressed(events, hears.union(known.cards)) | pressed_at(there)
    said = [at for _, at in pressed_ones.values()]
    said += [event.ts for event in events if event.kind == "message.accepted" and of_the_person(event)]
    return max(said, default=None)


def _after(answers: "Sequence[bool]") -> str | None:
    """What the person said to its suggestions once its answer was written, which still says that they wait."""
    said = pressed_words(answers)
    return f"Its person {said} that it had suggested; its answer is from before that" if said else None


def _ended(*said: str | None) -> str | None:
    """What became of its changes since then, in one line."""
    return ". ".join(filter(None, said)) or None


def _steps(known: Known, events: "Sequence[SessionEvent]") -> tuple[str | None, list[Step]]:
    """What it does now, and what it did, in fixed words: nothing of what a step was about."""
    doing, did = None, list[Step]()
    # Without what a step was about: an address or the words of a search.
    bare = [_bare(each) for each in events]
    for run in known.runs:
        goes_on = run.ended is None
        for each in turn_steps(bare, interactive_turn_id(run.run_id), step_words, running=goes_on):
            if each.status == "running":
                doing = each.title
                continue
            refused = each.title == SUGGESTED and each.status in {
                "denied",
                "unchanged",
                "impossible",
                "failed",
                "dropped",
            }
            did.append(Step(at=each.at, what=NOT_SUGGESTED if refused else each.title))
    if known.running is not None and known.stopped is None:
        return doing or "Thinks", did[-_STEPS:]
    return None, did[-_STEPS:]


def _decided(known: Known, agents: OutsideAgents, agent: Agent) -> list[datetime]:
    """When the person said what this agent may hear of what its answers use: a look has to notice it."""
    if not known.kinds:
        return []
    kinds = {KIND_OF.get(word) for word in known.kinds}
    return [
        said.at
        for (kind, company), said in agents.of(agent).hears.items()
        if kind in kinds and company == agent.company
    ]


def _held(words: list[str], report: str, *, never: bool, asks: bool) -> str:
    """Why an answer stays here; that the person was asked is said only when a card stands."""
    kinds = " and ".join(words)
    said = "It has an answer" if question_of(report) is None else "It asks something"
    if never:
        return f"{said}, but it read its person's {kinds} for it, and the person said that you may not hear of that"
    if not asks:
        read = "something of its person's" if any(word not in KIND_OF for word in words) else f"its person's {kinds}"
        return f"{said}, but it read {read} for it, so it stays here. Nobody was asked; they can read it in hz"
    return f"{said}, but it read its person's {kinds} for it, so they have to allow that it goes out; hz has asked them"


def _bare(event: SessionEvent) -> SessionEvent:
    if "about" not in event.data:
        return event
    return event.model_copy(update={"data": {name: said for name, said in event.data.items() if name != "about"}})


def _why(known: Known) -> str | None:
    """Why it can't begin or has failed; after a read of private data an error could repeat some of it."""
    if known.state == "waiting":
        return known.held or None  # never why the run before failed: that is over, and may repeat what it read
    if known.state != "failed" or not known.why:
        return None
    return "It failed; its person can read why in hz" if known.kinds else known.why


def _is_open(known: Known) -> bool:
    return known.state in OPEN


def _plain(text: str) -> str:
    return " ".join(text.split()).casefold()


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w{4,}", text.casefold()))


def _fits(one: There, words: str) -> int:
    """How many of the words stand in its name, in what it is there for, in what it can do or in its jobs."""
    text = " ".join([one.heinzel, one.role, *one.can, *(job.title for job in one.jobs if job.title != LEFT_OUT)])
    name = 3 * bool(one.heinzel and re.search(rf"\b{re.escape(_plain(one.heinzel))}\b", _plain(words)))
    return name + len(_words(text) & _words(words))


__all__ = ["GLANCE", "OutsideDesk"]
