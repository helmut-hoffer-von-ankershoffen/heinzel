"""What the records of the messages say: who wrote what, how far it has come, and who was woken for it (ADR 0217).

`MessageFacts` counts them. What is asked for with every message, such as what one Heinzel has not read or what a turn
wrote, is kept beside them: looking through all that was ever said would cost more with every message.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._turn_activity"]

from collections.abc import Iterable
from dataclasses import dataclass, field, fields, replace
from datetime import UTC, date, datetime, timedelta
from itertools import takewhile
from typing import Any, Final, cast

from heinzel import SessionEvent
from heinzel.modules.heinzel._message_memory import Growing
from heinzel.modules.heinzel._message_models import TOGETHER, Address, Kind, Mark, MessageChain, Reached, State
from heinzel.modules.heinzel._turn_activity import interactive_turn_id

FAR: Final[dict[State, int]] = {"sent": 0, "not-delivered-yet": 0, "arrived": 1, "read": 2, "not-delivered": 3}
READ: Final = FAR["read"]
type Place = tuple[str, str]
"""A workspace, empty for this one, and a Heinzel in it."""


@dataclass(frozen=True, slots=True)
class Written:
    """One message as its record has it, before its words are read."""

    event: SessionEvent
    journal: str
    by: Address | None
    to: tuple[Address, ...]
    chain: MessageChain
    mark: Mark | None
    number: int = 0
    """The how manieth record of a message it is: what stands before another has a smaller one."""

    @property
    def key(self) -> str:
        """Its id."""
        return self.event.key or ""

    @property
    def answers(self) -> str | None:
        """The message it answers."""
        return cast("str | None", self.event.data.get("answers"))

    @property
    def answer_in(self) -> str:
        """The topic its answers belong in; empty: they go to its writer."""
        return str(self.event.data.get("answer_in") or "")

    @property
    def kind(self) -> Kind:
        """A message, or news of a note."""
        return cast("Kind", self.event.data.get("kind", "message"))

    @property
    def written_in(self) -> str:
        """The workspace it was written in; empty: this one. Its writer may have moved since."""
        by = cast("dict[str, Any] | None", self.event.data.get("by"))
        return str(self.event.data.get("written_in") or (by or {}).get("workspace") or "")

    @property
    def topics(self) -> frozenset[str]:
        """The topics it was written into, or the tags its news is about."""
        return frozenset(cast("list[str]", self.event.data.get("topics") or []))

    def collected(self, at_once: frozenset[str]) -> bool:
        """Whether it may wait for more: what came by a topic does, unless its reader wants that one `at_once`."""
        return (self.kind == "update" or bool(self.topics)) and not self.topics & at_once

    def is_by(self, place: Place) -> bool:
        """Whether this Heinzel wrote it."""
        return self.by is not None and self.by.place == place

    def is_for(self, heinzel: str) -> bool:
        """Whether this Heinzel of this workspace should read it."""
        return any(each.here and each.heinzel == heinzel for each in self.to)

    def is_about(self, heinzel: str) -> bool:
        """Whether this Heinzel of this workspace wrote it or should read it."""
        return self.is_by(("", heinzel)) or self.is_for(heinzel)


@dataclass(frozen=True, slots=True)
class Woken:
    """One time a Heinzel was woken."""

    run_id: str
    heinzel: str
    at: datetime
    messages: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Held:
    """Why a Heinzel is not woken for now."""

    why: str
    until: datetime


@dataclass(slots=True)
class MessageFacts:
    """What the records say, before any body is read."""

    written: dict[str, Written] = field(default_factory=dict[str, Written])
    """Every message, by its id, oldest first."""
    reached: dict[str, dict[Place, Reached]] = field(default_factory=dict[str, dict[Place, Reached]])
    woken: dict[str, Woken] = field(default_factory=dict[str, Woken])
    slept: set[str] = field(default_factory=set[str])
    held: dict[str, Held] = field(default_factory=dict[str, Held])
    told_back: set[tuple[str, Place, State, bool]] = field(default_factory=set[tuple[str, Place, State, bool]])
    carried: set[tuple[str, str]] = field(default_factory=set[tuple[str, str]])
    """Each message in a topic with a workspace that has it."""
    heard_by: dict[str, tuple[str, ...]] = field(default_factory=dict[str, tuple[str, ...]])
    """The messages each turn has read."""
    # What would otherwise be looked for among all messages ever written. Every value is replaced, never changed: what
    # `as_now` handed out stays as it was.
    unread: dict[str, tuple[str, ...]] = field(default_factory=dict[str, tuple[str, ...]])
    """What each Heinzel of this workspace has not read yet, oldest first."""
    awake: dict[str, Woken] = field(default_factory=dict[str, Woken])
    """The turns that began and have no end."""
    days: dict[tuple[str, date], tuple[Woken, ...]] = field(default_factory=dict[tuple[str, date], tuple[Woken, ...]])
    """How often each was woken, by the day in UTC."""
    linked: dict[tuple[str, str], Growing] = field(default_factory=dict[tuple[str, str], Growing])
    """The messages that answer one, of one talk, of one turn, in one topic, and by or for one Heinzel."""

    leaving: dict[str, None] = field(default_factory=dict[str, None])
    """What was written here and is still to go to a reader in another workspace, oldest first."""
    said_here: dict[str, None] = field(default_factory=dict[str, None])
    """What was written into a topic here."""
    to_bring: dict[str, dict[str, None]] = field(default_factory=dict[str, dict[str, None]])
    """What of that each workspace doesn't have yet that has any of it."""
    untold: dict[str, dict[tuple[str, Place], None]] = field(default_factory=dict[str, dict[tuple[str, Place], None]])
    """By the workspace they came from: the messages of which it doesn't know how far they have come here."""
    count: int = 0
    """How many records of messages there were."""

    def as_now(self) -> "MessageFacts":
        """What stands now; it stays so while more records count here."""
        now = MessageFacts()
        for each in fields(self):
            kept = getattr(self, each.name)
            setattr(now, each.name, kept if isinstance(kept, int) else kept.copy())
        now.to_bring = {place: those.copy() for place, those in self.to_bring.items()}
        now.untold = {place: those.copy() for place, those in self.untold.items()}
        return now

    def _those(self, what: str, which: str | None) -> list[Written]:
        """The messages linked with one thing, oldest first."""
        found = self.linked.get((what, which or ""))
        return [self.written[key] for key in found.those()] if found is not None else []

    def in_topics(self, names: Iterable[str]) -> list[Written]:
        """The messages that were written into a topic by one of these names, oldest first."""
        found = {each.key: each for name in names for each in self._those("topic", name)}
        return sorted(found.values(), key=lambda each: each.number)

    def about(self, place: Place) -> list[Written]:
        """What this Heinzel wrote or should read, oldest first."""
        return self._those("about", "/".join(place))

    def since(self, when: datetime) -> list[Written]:
        """What was written down from then on, oldest first."""
        much = when - timedelta(days=1)  # whoever set the clock back meanwhile still finds everything
        newest = takewhile(lambda each: each.event.ts >= much, reversed(self.written.values()))
        return [each for each in newest if each.event.ts >= when][::-1]

    def older(self, those: Iterable[Written], than: str) -> list[Written]:
        """What stands before one message."""
        return [each for each in those if each.number < self.written[than].number]

    def in_talk(self, chain: str) -> list[Written]:
        """All that follows from one first message."""
        return self._those("talk", chain)

    def topics(self) -> list[str]:
        """The names of the topics somebody wrote into."""
        return [which for what, which in self.linked if what == "topic"]

    def news(self, heinzel: str) -> list[Written]:
        """What this Heinzel of this workspace has not read yet, oldest first."""
        return [self.written[key] for key in self.unread.get(heinzel, ())]

    def wakes(self, heinzel: str, now: datetime, at_once: frozenset[str] = frozenset()) -> bool:
        """Whether something waits worth a turn of its own now: a message is, what came by a topic after a while.

        `at_once`: the topics this Heinzel wants to hear of right away.
        """
        return any(not each.collected(at_once) or now - each.event.ts >= TOGETHER for each in self.news(heinzel))

    def chain_of(self, turn: str | None, *, own_word: bool = False) -> MessageChain | None:
        """What a turn goes on with: the longest chain it has heard of; None when it begins one.

        Whatever it writes then may repeat all it has heard, so one message from outside marks everything after it.
        `own_word`: the person has just written to it. That begins anew, but for the answers to what it wrote itself.
        """
        heard = [self.written[key].chain for key in self.heard_by.get(turn or "", []) if key in self.written]
        if own_word:
            begun = {each.key for each in self._those("turn", turn)}
            heard = [each for each in heard if each.chain_id in begun]
        if not heard:
            return None
        longest = max(heard, key=lambda each: each.step)
        return longest.model_copy(
            update={
                "own_word": all(each.own_word for each in heard),
                "outside": any(each.outside for each in heard),
            }
        )

    def answers_to(self, key: str, place: Place) -> list[Written]:
        """What one of its readers has answered to a message."""
        return [each for each in self._those("answers", key) if each.is_by(place)]

    def waking_now(self, heinzel: str) -> list[Woken]:
        """The turns of this Heinzel that began and have no end."""
        return [each for each in self.awake.values() if each.heinzel == heinzel]

    def by_the_person(self, keys: Iterable[str]) -> bool:
        """Whether one of these is what the person has just asked for: the first step from their own words in a chat.

        What a job writes is not, nor what may hold a stranger's words, nor any later step.
        """
        those = [self.written[key] for key in keys if key in self.written]
        return any(each.kind == "message" and each.chain.step == 1 and each.chain.clean for each in those)

    def woken_today(self, heinzel: str, now: datetime) -> int:
        """How often it was woken on this day of the workspace's clock, but for what the person asked for."""
        today, day = now.astimezone().date(), timedelta(days=1)
        about = [each for by in (-1, 0, 1) for each in self.days.get((heinzel, today + by * day), ())]
        return sum(each.at.astimezone().date() == today and not self.by_the_person(each.messages) for each in about)

    def holds(self, heinzel: str, now: datetime) -> Held | None:
        """Why it is not woken now; None when nothing stands against it."""
        held = self.held.get(heinzel)
        return held if held is not None and held.until > now else None

    # Records, one after the other -------------------------------------------------------------------------------------

    def apply(self, event: SessionEvent, journal: str) -> None:
        """Let one more record count; one of a later hz is passed over."""
        data, key = cast("dict[str, Any]", event.data), event.key or ""
        match event.kind:
            case "message.written":
                self._write(event, journal, data)
            case "message.reached":
                self._reach(str(data["message"]), (str(data["workspace"]), str(data["heinzel"])), event, data)
            case "message.woke":
                woken = Woken(key, str(data["heinzel"]), event.ts, tuple(cast("list[str]", data["messages"])))
                self.woken[key] = self.awake[key] = woken
                day = woken.heinzel, woken.at.astimezone(UTC).date()
                self.days[day] = (*self.days.get(day, ()), woken)
                self.held.pop(woken.heinzel, None)
                self._hears(interactive_turn_id(key), woken.messages)
                for message in woken.messages:
                    self._reach(message, ("", woken.heinzel), event, {"state": "read"})
            case "message.slept" if key in self.woken:
                self.slept.add(key)
                self.awake.pop(key, None)
                woken = self.woken[key]
                for message in woken.messages:
                    said = {"state": "read", "over": True, "why": data.get("why", "")}
                    self._reach(message, ("", woken.heinzel), event, said)
            case "message.held":
                self.held[str(data["heinzel"])] = Held(str(data["why"]), datetime.fromisoformat(str(data["until"])))
            case _:
                self._elsewhere(event.kind, data)

    def _elsewhere(self, kind: str, data: dict[str, Any]) -> None:
        """The same for what is about another workspace."""
        match kind:
            case "message.told-back":
                place = str(data["workspace"]), str(data["heinzel"])
                state, over = cast("State", data["state"]), data.get("over") is True
                self.told_back.add((message := str(data["message"]), place, state, over))
                self._tells(message, place)
            case "message.moved":
                self._move((str(data["was"]), str(data["heinzel"])), str(data["now"]), str(data.get("name", "")))
            case "message.carried":
                message, where = str(data["message"]), str(data["workspace"])
                self.carried.add((message, where))
                self.to_bring.setdefault(where, self.said_here.copy()).pop(message, None)
            case _:
                return

    def _hears(self, turn: str, messages: Iterable[str]) -> None:
        self.heard_by[turn] = tuple(dict.fromkeys([*self.heard_by.get(turn, ()), *messages]))

    def _links(self, what: str, which: str | None, key: str) -> None:
        if which:
            self.linked[what, which] = (self.linked.get((what, which)) or Growing()).with_(key)

    def _write(self, event: SessionEvent, journal: str, data: dict[str, Any]) -> None:
        to = tuple(Address.model_validate(each) for each in data["to"])
        mark = Mark.model_validate(data["mark"]) if data.get("mark") is not None else None
        by = Address.model_validate(data["by"]) if data.get("by") is not None else None
        key, chain = event.key or "", MessageChain.model_validate(data["chain"])
        again = self.written.pop(key, None) is not None
        written = Written(event, journal, by, to, chain, mark, self.count + 1)
        self.count, self.written[key] = written.number, written
        self.reached[written.key] = {
            each.place: Reached(to=each, state="arrived" if each.here else "sent", at=event.ts) for each in to
        }
        for came in map(Reached.model_validate, data.get("reached") or []):  # it came along with who wrote or read it
            self.reached[key][came.to.place] = came
            self.told_back.add((key, came.to.place, came.state, came.over))
        for each in to:
            if self.reached[key][each.place].state != "arrived":
                continue
            if each.here and written.key not in (waits := self.unread.get(each.heinzel, ())):
                self.unread[each.heinzel] = (*waits, written.key)
        if not written.written_in:
            self._leaves(written.key)
            if written.kind == "message" and written.topics:
                self.said_here[written.key] = None
                for where, those in self.to_bring.items():
                    if (written.key, where) not in self.carried:
                        those[written.key] = None
        for place in self.reached[written.key]:
            self._tells(written.key, place)
        self._link(written, again=again)

    def _link(self, written: Written, *, again: bool) -> None:
        """Let it be found by what it belongs to."""
        if again:  # it stands in two months: once is enough
            return
        self._links("answers", written.answers, written.key)
        self._links("talk", written.chain.chain_id, written.key)
        self._links("turn", written.event.turn, written.key)
        for place in {each.place for each in [*written.to, *([written.by] if written.by is not None else [])]}:
            self._links("about", "/".join(place), written.key)
        for topic in written.topics if written.kind == "message" else ():
            self._links("topic", topic, written.key)

    def _leaves(self, key: str) -> None:
        """Whether it still has to go to a reader elsewhere."""
        if any(not each.to.here and not each.over and FAR[each.state] == 0 for each in self.reached[key].values()):
            self.leaving[key] = None
        else:
            self.leaving.pop(key, None)

    def _tells(self, key: str, place: Place) -> None:
        """Whether the workspace it came from still has to hear how far it has come with this reader."""
        written, now = self.written.get(key), self.reached.get(key, {}).get(place)
        if written is None or now is None or not written.written_in or not now.to.here:
            return
        waits = self.untold.setdefault(written.written_in, {})
        if (key, place, now.state, now.over) in self.told_back:
            waits.pop((key, place), None)
        else:
            waits[key, place] = None

    def _move(self, place: Place, to: str, name: str) -> None:
        """Let all that is by or for this Heinzel lead to where it lives now."""

        def there(each: Address) -> Address:
            return each.model_copy(update={"workspace": to, "workspace_name": name}) if each.place == place else each

        goes = to, place[1]
        those = [each.key for each in self.about(place)]
        for key in those:
            each = self.written[key]
            by = there(each.by) if each.by is not None else None
            self.written[key] = replace(each, by=by, to=tuple(map(there, each.to)))
            self.reached[key] = {
                there(one.to).place: one.model_copy(update={"to": there(one.to)}) for one in self.reached[key].values()
            }
            if each.written_in:
                self.untold.get(each.written_in, {}).pop((key, place), None)
                self._tells(key, goes)
            else:
                self._leaves(key)
        both = {*those, *(each.key for each in self.about(goes))}
        ordered = sorted(both, key=lambda key: self.written[key].number)
        self.linked.pop(("about", "/".join(place)), None)
        self.linked["about", "/".join(goes)] = Growing(ordered, len(ordered))
        for workspace, heinzel in (place, goes):
            if not workspace:
                mine = [key for key in ordered if self.written[key].is_for(heinzel)]
                self.unread[heinzel] = tuple(key for key in mine if self.reached[key]["", heinzel].state == "arrived")

    def _reach(self, message: str, place: Place, event: SessionEvent, data: dict[str, Any]) -> None:
        readers = self.reached.get(message, {})
        before = readers.get(place)
        if before is None or FAR[state := cast("State", data["state"])] < FAR[before.state]:
            return
        if event.turn is not None and state == "read":
            self._hears(event.turn, [message])
        # Stopping retries does not end a turn on another Mac. Its receipt supersedes that local status.
        over = (before.over and FAR[before.state] > 0) or data.get("over") is True
        now = Reached(to=before.to, state=state, at=event.ts, why=str(data.get("why", "")), over=over)
        self.reached[message] = {**readers, place: now}
        if before.to.here and state != "arrived":
            self.unread[place[1]] = tuple(each for each in self.unread.get(place[1], ()) if each != message)
        if self.written[message].written_in:
            self._tells(message, place)
        else:
            self._leaves(message)


__all__ = ["FAR", "READ", "Held", "MessageFacts", "Place", "Woken", "Written"]
