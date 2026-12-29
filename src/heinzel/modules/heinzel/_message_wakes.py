"""Wakes the Heinzel a message is for: one turn for all that came, and what became of it (ADR 0217).

A message is collected for a moment, so that two in a row make one turn. A Heinzel that is in the middle of something
gets it right after that. What a turn begins with is written down before anything happens: it counts as read then, also
if hz is closed in the middle, and nobody is woken twice by one message. A job of every minute picks up what nobody woke
for, because hz was closed too early, a limit was reached, or news of notes has been collected long enough.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._at_work",
    "heinzel.modules.heinzel._came_through",
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._job_left",
    "heinzel.modules.heinzel._job_limit",
    "heinzel.modules.heinzel._job_notice",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._message_names",
    "heinzel.modules.heinzel._message_road",
    "heinzel.modules.heinzel._message_told",
    "heinzel.modules.heinzel._message_turn",
    "heinzel.modules.heinzel._said_language",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._taken_up",
    "heinzel.modules.heinzel._topics",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_now",
    "heinzel.modules.heinzel._two_places",
]

import asyncio
import contextlib
import contextvars
import logging
import secrets
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final

from pydantic import JsonValue

import heinzel  # NothingDue: an older hz that updates itself loads this file, and lacks the name
from heinzel import HeinzelError, Notifications
from heinzel.modules.heinzel._at_work import at_work
from heinzel.modules.heinzel._came_through import ELSEWHERE
from heinzel.modules.heinzel._data_journal import note_heard, note_stranger
from heinzel.modules.heinzel._job_left import RunFile, folder_of
from heinzel.modules.heinzel._job_limit import limit_of, tell_if_held
from heinzel.modules.heinzel._job_models import HeinzelJob, JobRun
from heinzel.modules.heinzel._job_notice import RunNotice
from heinzel.modules.heinzel._job_records import STARTED
from heinzel.modules.heinzel._job_runs import BUSY, LONGEST, JobRuns
from heinzel.modules.heinzel._message_journal import MessageJournal, message_store
from heinzel.modules.heinzel._message_models import TOGETHER, WAKINGS, Address, HeinzelMessage, Mark
from heinzel.modules.heinzel._message_names import and_so_on
from heinzel.modules.heinzel._message_road import MessageRoad
from heinzel.modules.heinzel._message_told import before_it, from_a_connector, may_read, row, told_there
from heinzel.modules.heinzel._message_turn import PACE, REQUESTS, WakeTools, WakeTurn, said_to
from heinzel.modules.heinzel._said_language import named, say
from heinzel.modules.heinzel._session_crud import is_retired
from heinzel.modules.heinzel._session_models import MessageRequest, SessionMessage
from heinzel.modules.heinzel._taken_up import TakenUp
from heinzel.modules.heinzel._topics import Topics
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_now import UNSEEN
from heinzel.modules.heinzel._two_places import answering, outside_a_question
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event

if TYPE_CHECKING:
    from heinzel.modules.heinzel._message_journal import MessageFacts

    # A name of its own: a dataclass looks its types up, and that would load the AI library when hz starts.
    from heinzel.modules.heinzel._message_turn import WakeTools as Tools
    from heinzel.modules.heinzel._turn_use import TurnMeter

logger = logging.getLogger(__name__)

WAIT: Final = 1.0
"""So many seconds until a waking that waits for its turn looks again."""
COLLECT: Final = 2.0
"""So many seconds a message that came right behind another one waits for the next before its reader wakes."""
AGAIN: Final = timedelta(minutes=10)
"""After this hz looks again whether a Heinzel that could not be woken can be."""
LEFT: Final = timedelta(seconds=30)
"""A message that has woken nobody for so long has lost the process that wanted to."""
AT_ONCE: Final = 4
"""How many Heinzels one process wakes at the same time."""
GONE: Final = "It was deleted for good"
JOB: Final = "messages"
"""What such a turn is counted as, beside the Heinzel's own jobs."""
_places = threading.BoundedSemaphore(AT_ONCE)


class _HeldError(HeinzelError):
    """This Heinzel is not woken now, and why."""


class _ReadMeanwhileError(HeinzelError):
    """Its messages were read before this turn began."""


@dataclass(slots=True)
class _Waking:
    """One turn, from the moment its messages are chosen."""

    session: str
    run_id: str = field(default_factory=lambda: f"run-msg-{secrets.token_hex(16)}")
    meters: "list[TurnMeter]" = field(default_factory=list["TurnMeter"])
    begun: list[bool] = field(default_factory=list[bool])
    messages: list[HeinzelMessage] = field(default_factory=list[HeinzelMessage])
    tools: "Tools | None" = None
    title: str = ""

    def job(self) -> HeinzelJob:
        """What it looks like among the runs of its jobs."""
        return HeinzelJob(job_id=JOB, title=self.title or "Messages", task="Read what others wrote and answer.")

    def run(self) -> JobRun:
        """The same as a run, which has just begun."""
        came = min((each.at for each in self.messages), default=None)
        return JobRun(run_id=self.run_id, job_id=JOB, meant_for=came, started_at=datetime.now(UTC), outcome="running")


class MessageWakes(JobRuns):
    """Wakes those who have something to read."""

    @property
    def _messages(self) -> MessageJournal:
        return MessageJournal(self._crud)

    def company(self, session: str) -> str | None:
        """Whose AI this Heinzel has; None when none works."""
        try:
            if (plugin := self._chat.plugin_selected(session)) is not None:
                return plugin.source.goes_to or plugin.source.name
            return "Anthropic" if self._chat.claude_level(session) is not None else None
        except HeinzelError:
            return None

    def _at_once(self, session: str) -> frozenset[str]:
        """The topics this Heinzel wants to hear of right away."""
        return Topics(self._kernel).at_once(session)

    def posted(self, message: HeinzelMessage, *, after: float = 0.0) -> None:
        """Something was written into a topic, here or in another workspace: whoever follows it hears of it.

        Who follows it at once wakes now, the others within ten minutes; the person gets a notice if they follow it.
        `after`: see `look`.
        """
        self.look([each.heinzel for each in message.to if each.here], after=after)
        if not message.written_in:  # also when nobody follows it there: a topic is one on all of them
            self.send_on()
        Topics(self._kernel).tell_the_person(message)

    def send_on(self) -> None:
        """Something is for another workspace: whoever carries it there hears of it."""
        if self._kernel.provides(MessageRoad):
            self._kernel.resolve(MessageRoad).nudge()

    def update(  # noqa: PLR0913 - whom, what and who
        self,
        reader: str | Address,
        what: str,
        by: Address | None,
        *,
        turn: str | None = None,
        outside: bool = False,
        mark: Mark | None = None,
        topics: Iterable[str] = (),
    ) -> bool:
        """Tell this Heinzel that something it follows is different: `what`, in a line of plain words.

        What came within ten minutes makes one turn, or comes along with a message; only when it follows one of these
        `topics` at once does it wake now. `by`: who
        changed it, None for the person; `turn`: in which turn; `outside`: a stranger's words may be in it. False when
        it should not hear of it (`MessageJournal.update`).
        """
        hears = self._messages.update(reader, what, by, turn=turn, outside=outside, mark=mark, topics=topics)
        if hears and isinstance(reader, Address) and not reader.here:
            self.send_on()
        elif hears and frozenset(topics) & self._at_once(session := getattr(reader, "heinzel", str(reader))):
            self.look([session])
        return hears

    def ended(  # noqa: PLR0913 - what ended and what its words are
        self, session: str, text: str, *, outside: bool, mark: str, wait: bool = False, private: bool = False
    ) -> bool:
        """Wake this Heinzel at once, because something it started and did not wait for has ended: `text` says what.

        `outside`: a stranger's words may be in it; `private`: it may repeat what was read of the person's data, and the
        turn counts as having read it; `mark`: what it was, so the same end never wakes twice. It counts
        like a message in the twenty wakings of a day. False when it can't be woken now: the text stays and comes along
        with the next turn, and hz looks again by itself. `wait`: until its turn is over, for a caller whose process
        ends with this call, such as a job of the background service: the turn runs in a thread of that process.
        """
        after = Mark(company=self.company(session)) if private else None
        self._messages.ended(session, text, mark, outside=outside, after=after)
        if self._why_not(session, self._messages.facts()):
            return False
        for thread in self.look([session]):
            if wait:
                thread.join()
        return True

    # Beginning --------------------------------------------------------------------------------------------------------

    def look(self, readers: Iterable[str], *, after: float = 0.0) -> list[threading.Thread]:
        """Wake each of these, if something waits for it; this returns at once.

        `after`: so many seconds from now, for a writer that waits for none of them and answers sooner alone.
        """
        ends, threads = self._ends(), list[threading.Thread]()
        for reader in dict.fromkeys(readers):
            context = contextvars.copy_context()
            context.run(UNSEEN.set, True)  # noqa: FBT003 - the value of a variable
            target = context.run
            thread = threading.Thread(
                target=target, args=(self._wake, reader, ends, after), name="hz-message", daemon=True
            )
            thread.start()
            threads.append(thread)
        return threads

    def _wake(self, session: str, ends: Callable[[], bool], after: float) -> None:
        """Turn after turn until nothing waits for it any more; somebody else may do that at the same time."""
        until = time.monotonic() + BUSY.total_seconds()
        if self._comes_in_a_row(session):
            time.sleep(COLLECT)
        elif after:
            time.sleep(after)
        while not ends() and time.monotonic() < until:
            try:
                if not self._messages.facts().wakes(session, datetime.now(UTC), self._at_once(session)):
                    return
                if self._crud.repository.was_deleted(session):  # nothing is left to hold while it works
                    self._holds(session, GONE)
                    return
                # It does not move away before the end of its turn is told.
                with (
                    self._messages.waking(session),
                    _places,
                    at_work(self._crud, session),
                    answering(self._kernel, {}, datetime.now(UTC)),
                ):
                    if not self._once(session, ends):
                        return
            except HeinzelError as exc:
                if not getattr(exc, "busy", False):
                    log_event(logger, "heinzel.message.unread", level=logging.WARNING, error=broke(exc))
                    return
                time.sleep(WAIT)
            except Exception as exc:  # noqa: BLE001 - nobody hears a thread that breaks; the minute job looks again
                log_event(logger, "heinzel.message.broke", level=logging.ERROR, error=broke(exc))
                return

    def _comes_in_a_row(self, session: str) -> bool:
        """Whether more than one message came for it just now: then there may be another, and all make one turn."""
        with contextlib.suppress(HeinzelError):  # whoever wakes it says what is wrong
            just = datetime.now(UTC) - timedelta(seconds=COLLECT)
            return sum(each.is_for(session) for each in self._messages.facts().since(just)) > 1
        return False

    def _why_not(self, session: str, facts: "MessageFacts", *, at_most: bool = False) -> str:
        """Why it can't be woken now, for whoever wrote to it; empty when it can."""
        if session not in self._crud.repository.reserved_session_ids():
            return GONE
        if is_retired(self._crud.repository.control_read(session).events):
            return "It is retired"
        if problem := self._chat.access_problem(session):
            return f"It can't work now: {problem.rstrip('.')}"
        asked = facts.by_the_person(each.key for each in facts.news(session))
        if not asked and facts.woken_today(session, datetime.now(UTC)) >= WAKINGS:
            return (
                f"It was woken {WAKINGS} times today without a word of its person, and that is all for one day; it "
                "reads this after midnight, or sooner when its person has it asked something"
            )
        day = limit_of(self._crud, session, at_most=at_most)
        if day.until is not None:
            tell_if_held(self._crud, session, lambda: self._kernel.resolve(Notifications))
            return "It has used up what its work may use in a day; it reads this later"
        return ""

    # One turn ---------------------------------------------------------------------------------------------------------

    def _once(self, session: str, ends: Callable[[], bool]) -> bool:
        """Wake it once with all that waits; False when it can't be woken now."""
        waking = _Waking(session)
        if why := self._why_not(session, self._messages.facts()):
            return self._holds(session, why)
        began, outcome, why, report = time.monotonic(), "failed", "It was stopped", ""
        try:
            with RunFile(self._kernel.settings.state_dir, session, waking.run_id).held():
                try:
                    said = asyncio.run(self._when_free(session, lambda: self._answer(waking), waking.begun, ends))
                    report = waking.tools.report if waking.tools is not None else ""
                    from heinzel.modules.heinzel._job_runs import _not_done  # noqa: PLC0415 # pyright: ignore[reportPrivateUsage] - ends like a run; an older hz that updates itself lacks the name

                    why = _not_done(said, waking.tools) if waking.tools is not None else ""
                    outcome = "failed" if why else "done"
                except _ReadMeanwhileError:
                    return True
                except HeinzelError as exc:
                    why = str(exc)[:600]
                    if not waking.begun:
                        return self._holds(session, why)
                except Exception as exc:  # noqa: BLE001 - it always ends with a word for those who wait
                    log_event(logger, "heinzel.message.broke", level=logging.ERROR, error=broke(exc))
                    why = "Something in this app broke; its log has more"
                    if not waking.begun:
                        return self._holds(session, why)
                finally:
                    if waking.begun:
                        self._end(waking, outcome, why, report, time.monotonic() - began)
        finally:
            tell_if_held(self._crud, session, lambda: self._kernel.resolve(Notifications))
            TakenUp(self._chat, self._crud, self._chat.current).after_a_run(session)
        return True

    def _holds(self, session: str, why: str) -> bool:
        self._messages.hold(session, why, datetime.now(UTC) + AGAIN)
        return False

    def _end(self, waking: _Waking, outcome: str, why: str, report: str, seconds: float) -> None:
        """Write down how it ended: for those who wait, and among the runs of this Heinzel."""
        self._messages.slept(waking.run_id, f"Its turn did not come to its end: {why.rstrip('.')}" if why else "")
        known = [usd for meter in waking.meters if (usd := meter.known_usd) is not None]
        ended = waking.run().model_copy(
            update={
                "outcome": outcome,
                "reason": why,
                "report": report,
                "seconds": round(seconds, 1),
                "cost_usd": round(sum(known), 6) if known else None,
            }
        )
        self._journal.end_run(waking.session, ended)
        if outcome == "failed" and not report:
            self._say_failure(waking.session, waking.job(), ended)

    async def _answer(self, waking: _Waking) -> SessionMessage:
        """One turn with everything that waits at this moment.

        Raises:
            _ReadMeanwhileError: If nothing does any more.
        """
        session, facts = waking.session, self._messages.facts()
        waking.messages = news = [self._messages.message(facts, each) for each in facts.news(session)]
        if not news:
            msg = "Its messages were read meanwhile"
            raise _ReadMeanwhileError(msg)
        turn = self._turn_for(waking, facts, news)

        def verify() -> None:
            if is_retired(self._crud.repository.control_read(session).events):
                msg = "It is retired"
                raise HeinzelError(msg)

        said = await self._chat.dispatch(
            session,
            waking.run_id,
            verify,
            REQUESTS,
            PACE.seconds,
            user_proposals=False,
            prepare=lambda: self._begin_turn(waking, news),
            pace=PACE,
            job=turn,
        )
        return said.message

    def _turn_for(self, waking: _Waking, facts: "MessageFacts", news: Sequence[HeinzelMessage]) -> WakeTurn:
        session, company = waking.session, self.company(waking.session)
        mine = [each for each in news if may_read(each, company)]
        text = next((each.text for each in mine if each.kind == "message"), mine[0].text if mine else "")
        clean = all(each.chain.clean for each in news)
        tools = waking.tools = WakeTools(
            self._crud,
            session,
            self._kernel,
            turn=interactive_turn_id(waking.run_id),
            stranger=any(each.chain.outside for each in news),
            news=news,
            clean=clean,
        )
        names = tools.others
        who = and_so_on(dict.fromkeys(names.of(each.by) for each in news if each.kind == "message"))
        language = named(text)
        news_of = "Something has ended" if any(each.kind == "ended" for each in news) else "News of notes"
        waking.title = (say(language, "Message from {who}", who=who) if who else say(language, news_of))[:80]
        if into := sorted({topic for each in news if each.kind == "message" for topic in each.topics}):
            waking.title = " ".join(f"#{topic}" for topic in into)[:80]
        tools.to_person = self._notice_for(waking)
        before = [each for each in before_it(self._messages, facts, news) if each not in news]
        rows = [row(each, names, company=company) for each in [*before, *news]]
        said = said_to(self._crud, self._journal, session, names, rows, clean=clean, notes=tools.of_notes())
        return WakeTurn(said, tools, frozenset(), JOB, waking.title, None, waking.run_id, waking.meters)

    def _notice_for(self, waking: _Waking) -> RunNotice:
        private = any(each.mark is not None for each in waking.messages)
        return RunNotice(
            self._crud,
            lambda: self._kernel.resolve(Notifications),
            waking.session,
            waking.run_id,
            waking.job(),
            private=private,
        )

    def _begin_turn(self, waking: _Waking, news: Sequence[HeinzelMessage]) -> None:
        """Write down what it begins with, now that nobody else has this Heinzel.

        Raises:
            _HeldError: If a limit was reached while it waited.
            _ReadMeanwhileError: If one of the messages was read meanwhile; then it looks again.
        """
        session, journal = waking.session, self._messages
        if why := self._why_not(session, journal.facts(), at_most=True):
            raise _HeldError(why)
        if not journal.woke(session, waking.run_id, [each.message_id for each in news]):
            msg = "Its messages were read meanwhile"
            raise _ReadMeanwhileError(msg)
        waking.begun.append(True)
        run, repository = waking.run(), self._crud.repository
        came = run.meant_for or run.started_at
        with repository.control_writer(session) as writer:
            data: dict[str, JsonValue] = {
                "job_id": JOB,
                "title": waking.title,
                "access": None,
                "meant_for": came.isoformat(),
                "started_at": run.started_at.isoformat(),
                "until": (run.started_at + LONGEST).isoformat(),
                "owner": repository.principal_id,
                "origin": repository.authentication,
            }
            writer.append(STARTED, key=waking.run_id, data=data)
        line = f"{waking.title}, {outside_a_question(self._kernel, came):%H:%M}"
        self._crud.accept(session, MessageRequest(request_id=waking.run_id, text=line))
        turn, company = interactive_turn_id(waking.run_id), self.company(session)
        read = [each for each in news if may_read(each, company)]
        if any(each.chain.outside for each in read):
            note_stranger(repository, session, turn, "heinzel")
        if told_there(self._crud, journal.facts(), read):
            note_stranger(repository, session, turn, ELSEWHERE)
        if any(each.mark is not None for each in read):
            note_heard(repository, session, turn, connector=any(from_a_connector(each) for each in read))

    # What nobody woke for ---------------------------------------------------------------------------------------------

    def left(self) -> heinzel.NothingDue | dict[str, JsonValue]:
        """Pick up what waits and wakes nobody; the background service asks every minute, and this waits for its end."""
        journal, now = self._messages, datetime.now(UTC)
        facts, folder = journal.facts(), folder_of(self._kernel.settings.state_dir)
        for woken in facts.awake.values():
            if not (folder / f"{woken.run_id}.json").exists():
                journal.slept(woken.run_id, "This app was closed in the middle of it")
        waiting = {reader: news for reader in facts.unread if (news := facts.news(reader))}
        at_once = {reader: self._at_once(reader) for reader in waiting}
        due = [
            reader
            for reader, news in waiting.items()
            if facts.holds(reader, now) is None
            and facts.wakes(reader, now, at_once[reader])
            and any(now - each.event.ts >= (TOGETHER if each.collected(at_once[reader]) else LEFT) for each in news)
        ]
        if due:
            for thread in self.look(sorted(due)):
                thread.join(LONGEST.total_seconds())
            return {"woken": len(due)}
        root = message_store(self._crud).root
        files = tuple(root / month / "session.jsonl" for month in journal.months_to_watch())
        until = [held.until for reader in waiting if (held := facts.holds(reader, now)) is not None]
        for reader, news in waiting.items():
            if facts.holds(reader, now) is None:
                until += [each.event.ts + (TOGETHER if each.collected(at_once[reader]) else LEFT) for each in news]
        return heinzel.NothingDue(result={"woken": 0}, until=min(until, default=None), unless=files)


__all__ = ["AT_ONCE", "COLLECT", "JOB", "MessageWakes"]
