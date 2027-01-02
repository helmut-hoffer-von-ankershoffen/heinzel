"""The records of what the Heinzels write to each other: who wrote what to whom, and how far it has come (ADR 0217).

One store for each owner, beside the Heinzels' conversations. A journal for each month keeps it short: what is read is
this month and the two before it. A record holds who and when, the words stand in an immutable body beside it.

A message is text and nothing else: it gives nobody any right. That it wakes its reader is decided in `_message_wakes`.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._message_memory",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._session_crud",
]

import hashlib
import secrets
import time
from collections.abc import Callable, Generator, Iterable, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final

from pydantic import ValidationError

from heinzel import HeinzelError, SessionEvent, SessionWriter
from heinzel.modules.heinzel._message_facts import FAR, READ, Held, MessageFacts, Place, Woken, Written
from heinzel.modules.heinzel._message_memory import BELL, MEMORY
from heinzel.modules.heinzel._message_models import (
    MAX_NEWS,
    MAX_TEXT,
    STEPS,
    Address,
    HeinzelMessage,
    Kind,
    Mark,
    MessageChain,
    Reached,
    State,
)
from heinzel.modules.heinzel._session_bodies import BodyRef, immutable_body
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.spec._place import from_outside
from heinzel.spec._unseen import without_unseen

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.services.session._session_store import SessionStore

WRITTEN: Final = "message.written"
"""A message, by its id. It may have been written in another workspace."""
REACHED: Final = "message.reached"
"""How far a message has come with one of its readers."""
WOKE: Final = "message.woke"
"""A turn of a Heinzel began with these messages, by the run's id. They count as read, also when it is cut off."""
SLEPT: Final = "message.slept"
"""That turn is over."""
HELD: Final = "message.held"
"""A Heinzel is not woken until then, and why."""
TOLD_BACK: Final = "message.told-back"
"""The workspace a message came from knows how far it has come here."""
MOVED: Final = "message.moved"
"""A Heinzel lives in another workspace now: whatever is by it or for it leads there (ADR 0225)."""
CARRIED: Final = "message.carried"
"""A message in a topic went to one of the person's other workspaces, whether anybody follows it there or not."""

_MONTHS: Final = 3


EXPIRED: Final = "The deadline passed before work began"


class DeadlinePassedError(HeinzelError):
    """The first delivery arrived too late."""


def _deadline(written: Written) -> datetime | None:
    value = written.event.data.get("deadline")
    return datetime.fromisoformat(value) if isinstance(value, str) else None


def _check_deadline(until: datetime, now: datetime, to: Sequence[Address], *, direct: bool) -> None:
    if not direct or len(to) != 1 or to[0].here:
        msg = "Send a time-sensitive task directly to one Heinzel on another Mac"
        raise HeinzelError(msg)
    if until.utcoffset() is None or until <= now:
        msg = "Choose a future deadline with its time zone"
        raise HeinzelError(msg)


def _nothing(_before: "dict[str, JsonValue]", _event: SessionEvent) -> "dict[str, JsonValue]":
    return {}


def message_store(crud: SessionCrud) -> "SessionStore":
    """The owner's own store for the messages; no other owner's is ever reached from here."""
    return crud.repository.owner_store("messages", _nothing, "messages-v1")


class MessageJournal:
    """Reads and writes the messages. Who may do so is decided before (`_message_tools`, `_message_operations`)."""

    def __init__(self, crud: SessionCrud) -> None:
        """Keep the owner's session store."""
        self.crud = crud

    # What stands ------------------------------------------------------------------------------------------------------

    @staticmethod
    def _journals(now: datetime, since: datetime | None = None) -> list[str]:
        """The journals that are read, oldest first: the last months, or all from `since` on."""
        this = now.year * 12 + now.month - 1
        first = this - _MONTHS + 1 if since is None else min(this, since.year * 12 + since.month - 1)
        months = range(first, this + 1)
        return [f"messages-{month // 12}-{month % 12 + 1:02d}" for month in months]

    def months_to_watch(self) -> list[str]:
        """The journals somebody may write into next: this month's, and the next one's."""
        now = self.crud.clock()
        return [self._journals(now)[-1], self._journals(now.replace(day=1) + timedelta(days=32))[-1]]

    def _every_journal(self) -> list[str]:
        """All there are, oldest first: nothing that was said is ever left out."""
        return sorted(each.name for each in message_store(self.crud).root.glob("messages-*") if each.is_dir())

    def facts(self, since: datetime | None = None, *, everything: bool = False) -> MessageFacts:
        """Go through the records once: of the last months, of all from `since` on, or `everything` ever written.

        Raises:
            HeinzelError: If a journal of the messages is damaged.
        """
        journals = self._every_journal() if everything else self._journals(self.crud.clock(), since)
        return MEMORY.facts(message_store(self.crud), journals, MessageFacts)

    def message(self, facts: MessageFacts, written: Written) -> HeinzelMessage:
        """One message with its words, or without them when they are lost."""
        data = written.event.data
        try:
            body = BodyRef.model_validate({name: data.get(name) for name in ("source", "body_id", "body_hash")})
            [text] = message_store(self.crud).body(written.journal, body.body_id, expected_hash=body.body_hash)
        except (FileNotFoundError, ValidationError, ValueError):
            text = ""  # the others stand all the same
        reached = [self._as_it_waits(facts, written.key, each) for each in facts.reached[written.key].values()]
        return HeinzelMessage(
            message_id=written.key,
            kind=written.kind,
            by=written.by,
            to=[*written.to],
            topics=sorted(written.topics),
            text=str(text),
            at=datetime.fromisoformat(str(data["at"])),
            answers=written.answers,
            waits=data.get("waits") is True,
            deadline=_deadline(written),
            answer_in=written.answer_in,
            chain=written.chain,
            mark=written.mark,
            written_in=written.written_in,
            turn=written.event.turn,
            reached=reached,
        )

    def wait_for_answers(
        self, message: str, until: float, look: float, ends: Callable[[], bool] = lambda: False
    ) -> tuple[HeinzelMessage, list[HeinzelMessage]]:
        """The message and its answers, once each reader has answered or will not now, or time is up.

        `until`: by `time.monotonic`. It goes on the moment something is written in this process; what another one of
        hz writes, and whether the caller `ends`, it sees after `look` seconds at the latest.
        """
        while True:
            rung, facts = len(BELL), self.facts()
            now = self.message(facts, facts.written[message])
            answers = [each for one in now.to for each in facts.answers_to(message, one.place)]
            done = {each.by.place for each in answers if each.by is not None}
            open_ = [each for each in now.reached if each.to.place not in done and not each.over and not each.why]
            if not open_ or ends() or time.monotonic() >= until:
                return now, [self.message(facts, each) for each in answers]
            BELL.wait(rung, look)

    def _as_it_waits(self, facts: MessageFacts, key: str, reached: Reached) -> Reached:
        """How far it has come, and why its reader is not woken for it."""
        held = facts.holds(reached.to.heinzel, self.crud.clock()) if reached.to.here else None
        waits = key in facts.written and reached.state == "arrived" and held is not None
        return reached.model_copy(update={"why": held.why}) if waits and held is not None else reached

    # What changes -----------------------------------------------------------------------------------------------------

    @contextmanager
    def _writer(self) -> Generator[SessionWriter]:
        """The journal of this month, for one short change.

        Yields:
            Its writer.
        """
        with message_store(self.crud).writer(self._journals(self.crud.clock())[-1], wait=True) as writer:
            yield writer
        BELL.ring()

    @contextmanager
    def waking(self, heinzel: str) -> Generator[None]:
        """Hold the right to wake this Heinzel; it ends with the process, so nothing has to be tidied up.

        Raises:
            HeinzelError: If somebody else wakes it now (`busy`).
        """
        with message_store(self.crud).writer(f"waking-{heinzel}"):
            yield

    def write(  # noqa: PLR0913 - all of a message
        self,
        by: Address | None,
        to: Sequence[Address],
        text: str,
        *,
        kind: Kind = "message",
        waits: bool = False,
        deadline: datetime | None = None,
        own_word: bool = False,
        outside: bool = False,
        answers: str | None = None,
        mark: Mark | None = None,
        turn: str | None = None,
        key: str = "",
        topics: Iterable[str] = (),
        answer_in: str = "",
    ) -> HeinzelMessage:
        """Keep one message; it has then arrived with everybody who lives here. The same `key` again keeps no second.

        `topics` it is written into: then `to` are their followers, and there may be none.

        `turn` wrote it: what that turn has heard says which chain it goes on with. Without any it begins anew, by the
        person's `own_word` or not. `outside`: the turn has heard something from outside. What goes back to an
        agent that is no Heinzel gets that mark here, of any kind. `waits`: it waits for answers.

        Raises:
            HeinzelError: If it says nothing or too much, is for nobody, or its chain has to end here.
        """
        text = str(without_unseen(text)).strip()
        if not text or not (to or topics):
            msg = "A message says something, and to somebody"
            raise HeinzelError(msg)
        if deadline is not None:
            _check_deadline(deadline, self.crud.clock(), to, direct=kind == "message" and not topics and not answer_in)
        if kind == "message" and len(text) > MAX_TEXT:
            msg = f"A message has {MAX_TEXT} characters at most; say it shorter"
            raise HeinzelError(msg)
        with self._writer() as writer:
            facts, key = self.facts(), key or f"msg-{secrets.token_hex(16)}"
            if key in facts.written:
                return self.message(facts, facts.written[key])
            chain = facts.chain_of(turn, own_word=own_word)
            step = chain.step + 1 if chain is not None else 1
            made = MessageChain(
                chain_id=chain.chain_id if chain is not None else key,
                step=step,
                own_word=chain.own_word if chain is not None else own_word,
                outside=outside or from_outside() or (chain is not None and chain.outside),
            )
            if kind == "message":
                self._hold(facts, by, to, text, made, frozenset(topics))
            return self._keep(
                writer,
                HeinzelMessage(
                    message_id=key,
                    kind=kind,
                    by=by,
                    to=[*{each.place: each for each in to}.values()],
                    topics=sorted(topics),
                    text=text,
                    at=self.crud.clock(),
                    answers=answers,
                    waits=waits,
                    deadline=deadline,
                    answer_in=answer_in,
                    chain=made,
                    mark=mark,
                    turn=turn,
                ),
            )

    def _keep(self, writer: SessionWriter, message: HeinzelMessage) -> HeinzelMessage:
        body = immutable_body(writer, "message", message.text, control=True)
        repository = self.crud.repository
        said = message.model_dump(
            mode="json", include={"kind", "by", "to", "at", "answers", "waits", "chain", "mark", "written_in"}
        )
        if message.deadline is not None:
            said["deadline"] = message.deadline.isoformat()
        if message.topics:
            said["topics"] = [*message.topics]
        if message.answer_in:
            said["answer_in"] = message.answer_in
        writer.append(
            WRITTEN,
            key=message.message_id,
            turn=message.turn,
            data={
                **body.model_dump(mode="json"),
                **said,
                "owner": repository.principal_id,
                "origin": repository.authentication,
            },
        )
        facts = self.facts()
        return self.message(facts, facts.written[message.message_id])

    def _hold(  # noqa: PLR0913, PLR0917 - all that says whether it is the same again
        self,
        facts: MessageFacts,
        by: Address | None,
        to: Sequence[Address],
        text: str,
        chain: MessageChain,
        topics: frozenset[str],
    ) -> None:
        """Keep Heinzels from talking for ever.

        Raises:
            HeinzelError: If the chain is at its end, or this one says the same again in it.
        """
        if chain.step > STEPS:
            msg = (
                f"{STEPS} messages followed one another without a word of your person, so this talk ends here. Don't "
                "write again; if something is open, say it in your report"
            )
            raise HeinzelError(msg)
        places = {each.place for each in to}
        own = [  # in this talk alone: asked again another time, the same answer may still be the true one
            each
            for each in facts.in_talk(chain.chain_id)
            if by is not None and each.is_by(by.place)
            # said to one, it may still be said in a topic
            if topics <= each.topics and (topics or places <= {to.place for to in each.to})
        ]
        if any(self.message(facts, each).text == text for each in own):
            msg = "You have written just that to them already in this talk"
            raise HeinzelError(msg)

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
        """Keep the news that something this Heinzel follows is different now; False when it should not hear of it.

        That is so for what it changed itself, for the same line while it waits, and at the end of a chain: two that
        follow each other's notes would change them for ever. One of another workspace is a reader by its address.
        """
        to = reader if isinstance(reader, Address) else Address(heinzel=reader)
        facts, place = self.facts(), to.place
        chain = facts.chain_of(turn)
        waits = [
            self.message(facts, each).text
            for each in (facts.news(to.heinzel) if to.here else facts.written.values())
            if each.kind == "update" and (reached := facts.reached[each.key].get(place)) and FAR[reached.state] < READ
        ]
        what = " ".join(str(without_unseen(what)).split())[:MAX_TEXT]
        if (by is not None and by.place == place) or what in waits or (chain is not None and chain.step >= STEPS):
            return False
        self.write(by, [to], what, kind="update", outside=outside, mark=mark, turn=turn, topics=topics)
        return True

    def ended(self, reader: str, text: str, mark: str, *, outside: bool, after: Mark | None = None) -> None:
        """Keep the news that something this Heinzel started has ended; the same `mark` again is no news."""
        key = f"msg-{hashlib.sha256(f'{reader}\0{mark}'.encode()).hexdigest()[:32]}"
        text = str(without_unseen(text)).strip()[:MAX_NEWS]
        to = Address(heinzel=reader)
        self.write(to, [to], text, kind="ended", outside=outside, mark=after, key=key)

    def reach(  # noqa: PLR0913 - which one, with whom, and how far
        self, message: str, place: Place, state: State, why: str = "", *, over: bool = False, turn: str | None = None
    ) -> None:
        """Remember how far a message has come with one of its readers; it never goes back, and the same is no news.

        `over`: its reader's turn is over; `turn`: the one that reads it now.
        """
        with self._writer() as writer:
            before = self.facts().reached.get(message, {}).get(place)
            if before is None or FAR[state] < FAR[before.state]:
                return
            if before.over and not over and (FAR[before.state] > 0 or FAR[state] == 0):
                return
            if state == "not-delivered" and why == EXPIRED and before.state == "read":
                return
            if (before.state, before.why, before.over) == (state, why, over):
                return
            data: dict[str, JsonValue] = {
                "message": message,
                "workspace": place[0],
                "heinzel": place[1],
                "state": state,
                "why": why,
                "over": over,
            }
            writer.append(REACHED, turn=turn, data=data)

    def read(self, heinzel: str, messages: Iterable[str], turn: str | None = None) -> None:
        """A turn of this Heinzel has these messages now."""
        for message in messages:
            self.reach(message, ("", heinzel), "read", turn=turn)

    # Being woken ------------------------------------------------------------------------------------------------------

    def woke(self, heinzel: str, run_id: str, messages: Sequence[str], *, now: datetime | None = None) -> bool:
        """A turn begins with these messages; False when one of them was read meanwhile, and then nothing is kept."""
        with self._writer() as writer:
            waiting = {each.key: each for each in self.facts().news(heinzel)}
            if not waiting.keys() >= set(messages):
                return False
            at = now or self.crud.clock()
            expired = [key for key in messages if (end := _deadline(waiting[key])) is not None and end <= at]
            if expired:
                for key in expired:
                    writer.append(
                        REACHED,
                        data={
                            "message": key,
                            "workspace": "",
                            "heinzel": heinzel,
                            "state": "not-delivered",
                            "why": EXPIRED,
                            "over": True,
                        },
                    )
                return False
            writer.append(WOKE, key=run_id, data={"heinzel": heinzel, "messages": [*messages]})
            return True

    def slept(self, run_id: str, why: str = "") -> None:
        """That turn is over; `why` it did not get done, if so."""
        with self._writer() as writer:
            facts = self.facts()
            if run_id in facts.woken and run_id not in facts.slept:
                writer.append(SLEPT, key=run_id, data={"why": why})

    def hold(self, heinzel: str, why: str, until: datetime) -> None:
        """Wake this Heinzel no more until then; whoever wrote to it hears why."""
        with self._writer() as writer:
            if self.facts().held.get(heinzel) != Held(why, until):
                data: dict[str, JsonValue] = {
                    "heinzel": heinzel,
                    "why": why,
                    "until": until.astimezone(UTC).isoformat(),
                }
                writer.append(HELD, data=data)

    # Between workspaces, for whoever carries messages there -----------------------------------------------------------

    def outbox(self) -> list[HeinzelMessage]:
        """What was written here and is still to go to another workspace, oldest first; `reached` says for whom."""
        facts = self.facts()
        return [self.message(facts, facts.written[key]) for key in facts.leaving]

    def to_carry(self, workspace: str) -> list[HeinzelMessage]:
        """What was written into a topic here and this workspace of the person doesn't have yet, oldest first.

        A topic is one on all of the person's computers, so it goes there though nobody follows it there now.
        """
        facts = self.facts()
        return [self.message(facts, facts.written[key]) for key in facts.to_bring.get(workspace, facts.said_here)]

    def carried(self, message: str, workspace: str) -> None:
        """That workspace has it now, or never takes it."""
        with self._writer() as writer:
            if (message, workspace) not in self.facts().carried:
                writer.append(CARRIED, data={"message": message, "workspace": workspace})

    def receive(self, message: HeinzelMessage, *, clock: Callable[[], float] | None = None) -> bool:
        """Keep what was written in another workspace, a message or an update; False when it is here already.

        The carrier has checked who sent it, and has written both ends as they are seen from here: `by.workspace` and
        `written_in` name the other one, and those who live here have none. An update by the person has no `by`, so
        there `written_in` alone says where it is from. The caller wakes the readers (`MessageWakes.look`).

        Raises:
            DeadlinePassedError: If the first delivery reaches this workspace too late.
            HeinzelError: If it seems to come from here, is for nobody here and in no topic, or its chain is too long.
        """
        written_in = message.written_in or (message.by.workspace if message.by is not None else "")
        # The person writes to one Heinzel in its chat; only into a topic do they write from anywhere.
        strange = message.kind == "ended" or (message.by is None and message.kind == "message" and not message.topics)
        here = message.by is not None and message.by.here
        for_us = any(each.here for each in message.to) or (message.kind == "message" and bool(message.topics))
        if not written_in or strange or here or not for_us or message.chain.step > STEPS:
            msg = "This is no message from another workspace to somebody here"
            raise HeinzelError(msg)
        with self._writer() as writer:
            # A retry after a lost acknowledgement may be late even when the first copy arrived on time.
            if message.message_id in self.facts().written:
                return False
            if message.deadline is not None:
                now = datetime.fromtimestamp(clock(), UTC) if clock else self.crud.clock()
                if message.deadline <= now:
                    raise DeadlinePassedError(EXPIRED)
            text = str(without_unseen(message.text)).strip()
            self._keep(writer, message.model_copy(update={"text": text, "written_in": written_in, "turn": None}))
            return True

    def moved(self, move: str, heinzel: str, was: str, now: str, name: str) -> None:
        """A Heinzel moved from one workspace to another, each empty for this one; the same move again is no news."""
        with self._writer() as writer:
            data: dict[str, JsonValue] = {"heinzel": heinzel, "was": was, "now": now, "name": name}
            writer.append(MOVED, key=move, data=data)

    def bring_along(self, heinzel: str, messages: Iterable[HeinzelMessage]) -> None:
        """Keep what a Heinzel that moved here wrote and got before, as it stands with each reader.

        The caller has written every address as it is seen from here. What is known here already stays as it is, only
        what this Heinzel has read by now counts as read.
        """
        with self._writer() as writer:
            known, repository = self.facts(), self.crud.repository
            for each in messages:
                if each.message_id not in known.written:
                    body = immutable_body(writer, "message", each.text, control=True)
                    said = each.model_dump(mode="json", exclude={"message_id", "text", "turn"})
                    who = {"owner": repository.principal_id, "origin": repository.authentication}
                    data = {**body.model_dump(mode="json"), **said, **who}
                    writer.append(WRITTEN, key=each.message_id, turn=each.turn, data=data)
                    continue
                now, before = each.reach(("", heinzel)), known.reached[each.message_id].get(("", heinzel))
                if now is not None and before is not None and FAR[now.state] > FAR[before.state]:
                    place: dict[str, JsonValue] = {"workspace": "", "heinzel": heinzel}
                    how: dict[str, JsonValue] = {"state": now.state, "why": now.why, "over": now.over}
                    writer.append(REACHED, data={"message": each.message_id, **place, **how})

    def to_tell_back(self, workspace: str) -> list[tuple[str, Reached]]:
        """How far messages of that workspace have come here, where it doesn't know it yet."""
        facts = self.facts()
        return [(key, facts.reached[key][place]) for key, place in facts.untold.get(workspace, ())]

    def told_back(self, message: str, reached: Reached) -> None:
        """The workspace it came from knows this now."""
        with self._writer() as writer:
            place = reached.to.place
            if (message, place, reached.state, reached.over) not in self.facts().told_back:
                data: dict[str, JsonValue] = {
                    "message": message,
                    "workspace": place[0],
                    "heinzel": place[1],
                    "state": reached.state,
                    "over": reached.over,
                }
                writer.append(TOLD_BACK, data=data)


__all__ = ["Held", "MessageFacts", "MessageJournal", "Place", "Woken", "Written", "message_store"]
