"""Who of the Heinzels talks with whom, and in which topics, counted from the messages (ADR 0231).

It counts what stands in the journal of this workspace: what was written here or came here. What two Heinzels of another
one write to each other by name never comes, so it is not in the picture; topics are known whole (ADR 0231).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._between",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._other_heinzels",
    "heinzel.modules.heinzel._topics",
]

from collections import Counter
from collections.abc import Collection
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final

from pydantic import AwareDatetime, Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._between import Between
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_times import zone_name
from heinzel.modules.heinzel._message_journal import MessageFacts, MessageJournal, Place, Written
from heinzel.modules.heinzel._message_models import Address, HeinzelMessages
from heinzel.modules.heinzel._other_heinzels import Others
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import HeinzelAppearance, RequestId
from heinzel.modules.heinzel._topic_models import Follower
from heinzel.modules.heinzel._topics import Topics
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel import Kernel

type Ends = tuple[Place, Place | str]
"""The two ends of a line: a Heinzel, and another one or a topic."""
type Known = dict[Place, tuple[Address, HeinzelAppearance | None]]
MOST_LINES: Final = 300
_AT_HAND: Final = 58
"""So many days back the records of the last three months surely go."""


class CrewOne(Address):
    """A Heinzel in the picture."""

    gone: bool = Field(description="Whether it is retired, or nobody knows it any more.")
    look: HeinzelAppearance | None = Field(description="How it looks; null when hz here does not know that.")


class CrewTopic(BaseModel):
    """A topic in the picture."""

    topic: str = Field(description="The tag, without #.")
    messages: int = Field(ge=0, description="How many messages were written into it in this time, yours included.")


class CrewLine(BaseModel):
    """What goes on between two Heinzels, or between one and a topic."""

    one: Address = Field(description="A Heinzel.")
    other: Address | None = Field(description="The other one; null for a line to a topic.")
    topic: str = Field(description="The topic, without #; empty for a line between two Heinzels.")
    messages: int = Field(ge=0, description="How many messages in this time; between two, both ways together.")
    last: AwareDatetime | None = Field(description="When the newest of them was written; null when there is none.")
    follows: bool = Field(description="Whether this Heinzel follows the topic; never for a line between two.")


class CrewNet(BaseModel):
    """The picture of the crew."""

    heinzels: list[CrewOne] = Field(description="The Heinzels.")
    topics: list[CrewTopic] = Field(description="The topics they write to or follow.")
    lines: list[CrewLine] = Field(description="Who has to do with whom, the busiest first.")
    left_out: int = Field(ge=0, description="How many lines are not here, because there are too many.")
    missing: list[str] = Field(
        description="Your other computers that are not there now, one sentence each: what was written there since is "
        "not counted here yet."
    )


class TopicPiece(BaseModel):
    """The newest message somewhere."""

    message_id: RequestId = Field(description="The message.")
    by: Address | None = Field(description="Who wrote it; null: you.")
    at: AwareDatetime = Field(description="When it was written.")
    text: str = Field(description="What it says.")


class FollowedTopic(BaseModel):
    """A topic a Heinzel follows."""

    topic: str = Field(description="The tag, without #.")
    since: AwareDatetime | None = Field(description="Since when; null when it began before hz wrote that down.")
    at_once: bool = Field(description="Whether each message there wakes it at once.")
    alert: bool = Field(
        default=False, description="It does not hear of it itself: hz alerts the person to each message, in its name."
    )
    last: TopicPiece | None = Field(description="The newest message there; null when nothing was written yet.")


class WrittenTopic(BaseModel):
    """A topic a Heinzel writes to."""

    topic: str = Field(description="The tag, without #.")
    times: int = Field(ge=1, description="How many messages it has written there.")
    last: TopicPiece = Field(description="Its newest one.")
    followers: list[Follower] = Field(description="Who follows the topic.")


class TopicsOf(BaseModel):
    """The topics one Heinzel has to do with."""

    follows: list[FollowedTopic] = Field(description="Those it follows.")
    writes: list[WrittenTopic] = Field(description="Those it has written to, the one with its newest message first.")


class CrewBook:
    """Counts and reads for one person."""

    def __init__(self, kernel: "Kernel", crud: SessionCrud) -> None:
        """Nothing is read before somebody asks."""
        self._kernel, self._journal, self._topics = kernel, MessageJournal(crud), Topics(kernel)
        self._crud, self._names = crud, dict[str, str]()

    def _facts(self, days: int | None) -> tuple[MessageFacts, list[Written]]:
        """The records, and of them the messages of these days, today included; of all time without `days`."""
        facts = self._journal.facts(everything=days is None or days > _AT_HAND)
        since = datetime.now(UTC).astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
        since -= timedelta(days=(days or 1) - 1)
        found = [each for each in facts.written.values() if each.kind == "message"]
        return facts, [each for each in found if days is None or _at(each) >= since]

    def _now(self, topics: Collection[str]) -> frozenset[str]:
        """What these topics are called today."""
        for each in topics:
            if each not in self._names:
                self._names[each] = self._topics.now(each)
        return frozenset(self._names[each] for each in topics)

    # The picture ------------------------------------------------------------------------------------------------------

    def net(self, days: int | None, session: str | None) -> CrewNet:
        """Everybody, or one Heinzel with all it has to do with."""
        _, found = self._facts(days)
        known = self._everybody()
        names = {place: one for place, (one, _) in known.items()}
        times, last, said = Counter[Ends](), dict[Ends, datetime](), Counter[str]()
        for each in found:
            topics = self._now(each.topics)
            said.update(topics)
            if (by := each.by) is None:
                continue
            to = () if each.topics else [one for one in each.to if one.place != by.place]
            for one in (by, *to):
                names.setdefault(one.place, one)
            ends: list[Ends] = [(by.place, topic) for topic in topics]
            ends += [(min(by.place, one.place), max(by.place, one.place)) for one in to]
            for line in ends:
                times[line] += 1
                last[line] = max(_at(each), last.get(line, _at(each)))
        follows = self._followed(names)
        every = [
            self._line(ends, names, times[ends], last.get(ends), follows)
            for ends in {*times, *follows}
            if session is None or ("", session) in ends
        ]
        every.sort(key=lambda each: (-each.messages, each.one.name, each.topic, each.other.name if each.other else ""))
        lines = every[:MOST_LINES]
        those = {end.place for each in lines for end in (each.one, each.other) if end is not None}
        those |= {place for place in known if session is None or place == ("", session)}
        return CrewNet(
            heinzels=[self._one(names[place], known) for place in sorted(those)],
            topics=[CrewTopic(topic=each, messages=said[each]) for each in sorted({one.topic for one in lines} - {""})],
            lines=lines,
            left_out=len(every) - len(lines),
            missing=self._topics.missing(),
        )

    @staticmethod
    def _line(
        ends: Ends, names: dict[Place, Address], messages: int, last: datetime | None, follows: set[Ends]
    ) -> CrewLine:
        one, other = ends
        return CrewLine(
            one=names[one],
            other=None if isinstance(other, str) else names[other],
            topic=other if isinstance(other, str) else "",
            messages=messages,
            last=last,
            follows=ends in follows,
        )

    def _followed(self, names: dict[Place, Address]) -> set[Ends]:
        """Each Heinzel with each topic it follows."""
        found = set[Ends]()
        for who, topics in self._topics.followers(self._now(self._topics.known())):
            names.setdefault(who.place, who)
            found |= {(who.place, topic) for topic in topics}
        return found

    def _everybody(self) -> Known:
        """Every living Heinzel here and in the other workspaces, by where it lives."""
        known: Known = {
            ("", each.session): (Address(heinzel=each.session, name=each.name), each.profile.appearance)
            for each in Others(JobJournal(self._crud), "").living()
        }
        kernel = self._kernel
        far = kernel.resolve(Between).neighbours() if kernel.provides(Between) else []
        for each in far:
            who = Address(heinzel=each.id, name=each.name, workspace=each.connection, workspace_name=each.workspace)
            known[who.place] = (who, each.look)
        return known

    @staticmethod
    def _one(who: Address, known: Known) -> CrewOne:
        _, look = known.get(who.place, (who, None))
        return CrewOne(**who.model_dump(), gone=who.place not in known, look=look)

    # The words behind a line ------------------------------------------------------------------------------------------

    def talk(  # noqa: PLR0913 - the line, and which part of it
        self, one: Place, other: Place | None, topic: str, *, days: int | None, before: str | None, limit: int
    ) -> HeinzelMessages:
        """What two wrote to each other, or what one wrote into a topic, word for word.

        Raises:
            HeinzelError: If there is no message `before`.
        """
        facts, found = self._facts(days)
        if before is not None:
            keys = [each.key for each in found]
            if before not in keys:
                msg = "There is no message with that id in this time"
                raise HeinzelError(msg)
            found = found[: keys.index(before)]
        if topic:
            wanted = self._topics.now(self._topics.named(topic))
            found = [each for each in found if each.is_by(one) and wanted in self._now(each.topics)]
        else:
            found = [each for each in found if other is not None and _between(each, one, other)]
        messages = [self._journal.message(facts, each) for each in found[-limit:]]
        return HeinzelMessages(messages=messages, more=len(found) > limit, zone=zone_name())

    # The topics of one ------------------------------------------------------------------------------------------------

    def topics_of(self, session: str) -> TopicsOf:
        """What this Heinzel follows and where it writes."""
        facts, found = self._facts(None)
        newest, own, times = dict[str, Written](), dict[str, Written](), Counter[str]()
        for each in found:
            for topic in self._now(each.topics):
                newest[topic] = each
                if each.is_by(("", session)):
                    own[topic] = each
                    times[topic] += 1

        def piece(written: Written) -> TopicPiece:
            message = self._journal.message(facts, written)
            return TopicPiece(message_id=message.message_id, by=message.by, at=message.at, text=message.text)

        at_once, since = self._topics.at_once(session), self._topics.since(session)
        alerts = self._topics.alerts.of(session)
        writes = sorted(own, key=lambda topic: _at(own[topic]), reverse=True)
        return TopicsOf(
            follows=[
                FollowedTopic(
                    topic=topic,
                    since=since.get(topic),
                    at_once=topic in at_once,
                    alert=topic in alerts,
                    last=piece(newest[topic]) if topic in newest else None,
                )
                for topic in dict.fromkeys([*self._topics.follows(session), *alerts])
            ],
            writes=[
                WrittenTopic(
                    topic=topic,
                    times=times[topic],
                    last=piece(own[topic]),
                    followers=self._topics.who_follows(topic),
                )
                for topic in writes
            ],
        )


def _at(written: Written) -> datetime:
    """When it was written; one from another computer may have come later."""
    return datetime.fromisoformat(str(written.event.data["at"]))


def _between(message: Written, one: Place, other: Place) -> bool:
    """Whether one of the two wrote it to the other by name."""
    to = {each.place for each in message.to} if not message.topics else set[Place]()
    return (message.is_by(one) and other in to) or (message.is_by(other) and one in to)


__all__ = ["CrewBook", "CrewNet", "TopicsOf"]
