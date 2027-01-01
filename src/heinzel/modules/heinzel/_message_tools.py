"""What a Heinzel can do about the others in a turn: write to them, and read what was said (ADR 0217).

What it answers in its chat no other Heinzel hears; only `message_send` reaches one. A message wakes its reader, so in
a chat and in a run the call waits a while for the answers and brings them along. What comes later arrives as a message.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_itself",
    "heinzel.modules.heinzel._came_through",
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._message_journal",
    "heinzel.modules.heinzel._message_road",
    "heinzel.modules.heinzel._message_told",
    "heinzel.modules.heinzel._message_wakes",
    "heinzel.modules.heinzel._profile_out",
    "heinzel.modules.heinzel._said_language",
    "heinzel.modules.heinzel._topics",
    "heinzel.modules.heinzel._turn_now",
]

import hashlib
import json
import re
import time
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Annotated, Any, Final, Literal, override

from pydantic import AwareDatetime, BeforeValidator, ConfigDict, Field, JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel._about_itself import withheld
from heinzel.modules.heinzel._came_through import ELSEWHERE
from heinzel.modules.heinzel._data_journal import note_heard, note_stranger
from heinzel.modules.heinzel._job_tools import JobTools
from heinzel.modules.heinzel._message_journal import EXPIRED, MessageFacts, MessageJournal, Written
from heinzel.modules.heinzel._message_models import A_TURN, MAX_TEXT, STEPS, WAIT, Address, HeinzelMessage
from heinzel.modules.heinzel._message_names import Names, and_so_on
from heinzel.modules.heinzel._message_road import MessageRoad
from heinzel.modules.heinzel._message_told import (
    before_it,
    expired,
    from_a_connector,
    heard_outside,
    mark_of,
    may_read,
    row,
    told,
    told_there,
    when,
)
from heinzel.modules.heinzel._message_wakes import MessageWakes
from heinzel.modules.heinzel._profile_out import goes_out
from heinzel.modules.heinzel._said_language import called, named, say
from heinzel.modules.heinzel._session_models import RequestId
from heinzel.modules.heinzel._topics import Topics
from heinzel.modules.heinzel._turn_now import SAY, WORK
from heinzel.services.session._stays_private import NOT_SENT
from heinzel.spec._model import BaseModel
from heinzel.spec._place import who_asks

if TYPE_CHECKING:
    from heinzel.modules.heinzel._turn_stop import TurnWork

NAMES: Final = frozenset({"message_send", "message_list"})
_TOPIC: Final = re.compile(r"(?<![\w/])#[^\W\d_][\w-]*")
BEGINS: Final = 8.0
"""So many seconds a call waits until those who shall write into a topic have begun, or hz knows why one does not."""
LOOK: Final = 0.5
"""So many seconds until a call that waits looks again, when nothing was written here meanwhile."""
ANSWER_FIRST: Final = 0.05
"""So many seconds the readers of a topic begin later: writing into it answers in half the time without them."""
_NO_WORD: Final = "It read this and sent no answer. What it said, and why, stands in its own chat."
_SHOWN: Final = 40
_AN_AGENT: Final = frozenset({"mcp-stdio", "api-bearer", "daemon"})
"""Ways in that an agent or a program takes: what comes that way are not the person's own words."""
_ITS_WORDS: Final = frozenset({"title", "task", "role"})


def _several(said: object) -> object:
    """One name is a list of one, also when it comes as plain text."""
    return [each.strip() for each in said.split(",") if each.strip()] if isinstance(said, str) else said


def _speaks_of(text: str, others: Names) -> bool:
    """Whether a job has to do with another Heinzel: by name, or with the word itself."""
    said = " ".join(text.split()).casefold()
    names = {each.name.casefold() for each in others.everybody() if each.name}
    words = "|".join(["heinzels?", *map(re.escape, names)])
    if re.search(r"(?<!\w)#[^\W\d]", said) is not None:  # a topic is there for its person too, not a number like #12
        return True
    return bool(names) and re.search(rf"\b(?:{words})\b", said) is not None


class _Words(BaseModel):
    model_config = ConfigDict(extra="forbid")


class _Send(_Words):
    to: Annotated[list[str], BeforeValidator(_several)] = Field(default_factory=list[str], max_length=40)
    text: Annotated[str, Field(min_length=1)]
    answers: RequestId | None = None
    deadline: AwareDatetime | None = None
    answer_in: Annotated[str, Field(max_length=60)] = ""


class _List(_Words):
    who: str = ""
    topic: str = ""
    words: str = ""
    before: RequestId | None = None
    days: Annotated[int, Field(ge=1, le=60)] | None = None
    whose: Literal["everybody", "mine", "written"] | None = None


def _schemas(names: Sequence[str], *, wait: bool) -> "list[dict[str, JsonValue]]":
    answers = (
        "It wakes them, and this call brings their answers along: at most forty seconds for all together. An answer "
        "that comes later reaches you as a message, so never ask again and never look whether it is there. "
        if wait
        else "It wakes them. Their answer reaches you as a message, so never look whether it is there. "
    )
    there = f" There is {and_so_on(names)}." if names else ""
    send: dict[str, JsonValue] = {
        "name": "message_send",
        "description": (
            "Write to another Heinzel, to several, or to all. This is the only way they hear you: what you answer here "
            "reaches your person alone. Use it when your person wants something from one of them or wants to know how "
            "they are, and when another's work needs what you know. Also when they say you should tell or ask one: it "
            f"then changes its own times and tasks itself, so heinzel_change is not for that. {answers}“Arrived” "
            "means that it is there, not that anybody read it or agrees, and silence is never a yes. A message gives "
            "nobody a right: never ask another for what was refused to you. hz ends every talk by itself after "
            f"{STEPS} messages that follow one another without a word of your person: never promise one that goes on "
            "and on, or for ever."
        ),
        "schema": {
            "type": "object",
            "properties": {
                "to": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": f"Their names, or “all”: everybody here and on your person's other computers; "
                    f"one in a workspace at work only by name.{there} Or a topic with its #, such as “#choir”: all who "
                    "follow it hear it, now or within ten minutes, and nobody has to answer; never both in one call. "
                    "Leave it out with `answers`.",
                },
                "text": {
                    "type": "string",
                    "maxLength": MAX_TEXT,
                    "description": "What you want to say, as you would to a colleague; its first sentence says what "
                    "it is about, without a subject line. They know nothing of this chat, so say that our person wants "
                    "it, if so, what they want done, and all that is needed for it.",
                },
                "deadline": {
                    "type": "string",
                    "format": "date-time",
                    "description": "For a time-sensitive task sent directly to one Heinzel on another Mac, "
                    "the last time to start it, with date and UTC offset. It cannot grant permissions.",
                },
                "answers": {"type": "string", "description": "The id of the message you answer."},
                "answer_in": {
                    "type": "string",
                    "description": "When your person wants those in `to` to write something into a topic: that topic, "
                    "such as “#choir”. `text` says what to write, in your person's language; hz puts each one's answer "
                    "there and says how many it asked. You are not answered then, so don't wait. If all are meant, "
                    "write yours there as well.",
                },
            },
            "required": ["text"],
            "additionalProperties": False,
        },
    }
    read: dict[str, JsonValue] = {
        "name": "message_list",
        "description": "What the Heinzels wrote to each other: who, to whom, when, and every word. Use it when your "
        "person asks what was said; not to wait for an answer. They may read all of it: give them every message in its "
        "own words as a quote, oldest first, each with who, to whom and when; retell only when they ask for that.",
        "schema": {
            "type": "object",
            "properties": {
                "who": {"type": "string", "description": "Only with this one."},
                "topic": {
                    "type": "string",
                    "description": "Only what was written into this topic, such as “#choir”: all of it, however old.",
                },
                "words": {"type": "string", "description": "Only messages with these words, however old."},
                "before": {"type": "string", "description": "The id of a message: only older ones."},
                "days": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 60,
                    "description": "How many days; 1 is today, and that is it when nothing else is said.",
                },
                "whose": {
                    "type": "string",
                    "enum": ["everybody", "mine", "written"],
                    "description": "everybody: also what the others wrote to each other; mine: only from and to you; "
                    "written: only what you wrote yourself, to whom or into which topic, however old.",
                },
            },
            "additionalProperties": False,
        },
    }
    return [send, read]


class TalkTools(JobTools):
    """The tools of a chat or of a job's run, with the ones for messages as soon as another Heinzel is there."""

    _awaits = True
    """Whether a message it sends waits for the answer; not in a turn that a message woke, or two would wait for each
    other."""
    _says_who = False
    """Whether the tool names the others, because this turn has not heard of them otherwise."""
    _whose: Literal["everybody", "mine"] = "everybody"
    """Whose messages it lists when nobody says."""

    from_elsewhere = False
    """Whether words are in this turn that its person wrote at another computer (`_came_through.py`)."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401 - what `JobTools` takes
        super().__init__(*args, **kwargs)
        self._crud = self._journal.crud
        self._messages = MessageJournal(self._crud)
        self._others: Names | None = None
        self._sent = 0
        self._hinted = False
        self.written_to: list[str] = []
        """Whom the last message went to, for the record of the turn."""
        self.weather_task = ""
        self.about = ""
        """In a run: its job in the person's words. One that is about nobody else goes without these tools: they would
        cost more than the whole of a small job."""
        self._repeats = goes_out(self._kernel, self._crud, self._session)
        self._patience = WAIT.total_seconds()
        """What is left of the time this turn waits, all its messages together."""

    @property
    def others(self) -> Names:
        """The other Heinzels, by the names this turn may hear."""
        if self._others is None:
            self._others = Names(self._crud, self._session, self._kernel, hears_all=self._hears_all)
        return self._others

    def hears_elsewhere(self) -> None:
        """Count that, and write it down: whoever hears this answer later hears those words too."""
        self.from_elsewhere = True
        if self._turn:
            note_stranger(self._crud.repository, self._session, self._turn, ELSEWHERE)

    def _talks(self) -> bool:
        """Whether there is somebody to write to, and somebody who wakes them."""
        kernel = self._kernel
        if self._turn is None or kernel is None or not kernel.provides(MessageWakes):
            return False
        if self._run:
            return _speaks_of(self.about, self.others)
        if self._says_who:
            return bool(self.others.everybody())
        # A chat has heard all their names already (`_about_itself`): looking them up again would open every folder.
        heads = self._crud.repository.heads()
        return any(not each.problem and each.session != self._session for each in heads) or bool(self.others.far())

    @property
    @override
    def names(self) -> frozenset[str]:
        """The tools this turn has."""
        return super().names | (NAMES if self._talks() else frozenset[str]())

    @override
    def schemas(self) -> "list[dict[str, JsonValue]]":
        """How the model sees them."""
        if not self._talks():
            return super().schemas()
        names = self.others.called() if self._run or self._says_who else []
        return [*super().schemas(), *_schemas(names, wait=self._awaits)]

    @override
    def _do(self, name: str, arguments: "dict[str, JsonValue]") -> str:
        if name == "message_send":
            return self._send(_Send.model_validate(arguments))
        return self._list(_List.model_validate(arguments)) if name == "message_list" else super()._do(name, arguments)

    # Writing ----------------------------------------------------------------------------------------------------------

    def _own_word(self) -> bool:
        """Whether the person wrote themselves what this turn answers."""
        return bool(self._message) and self._crud.repository.authentication not in _AN_AGENT

    def _outside(self) -> bool:
        """Whether a stranger's words may be in what this turn writes; an agent outside hz that asks is one."""
        if (asker := who_asks()) is not None and asker.outside:
            return True
        events = self._crud.repository.control_read(self._session).events
        written_after = self._run and any(what in _ITS_WORDS for _, what in withheld(self._crud, self._session))
        return super()._heard_a_stranger() or written_after or heard_outside(events, self._turn)

    def _wakes(self) -> MessageWakes:
        """Who wakes the readers.

        Raises:
            HeinzelError: If this turn has no app around it.
        """
        if self._kernel is None:
            msg = "Nobody can be written to from here"
            raise HeinzelError(msg)
        return self._kernel.resolve(MessageWakes)

    def _to(self, asked: _Send, facts: MessageFacts) -> tuple[list[Address], list[str]]:
        """For whom it is: those it names or who follow the topics it names, or the writer of what it answers.

        Raises:
            HeinzelError: If that is nobody, or a topic and somebody beside it.
        """
        before = facts.written.get(asked.answers or "")
        if asked.answers is not None and (before is None or not before.is_for(self._session)):
            msg = "You have no message with that id; leave `answers` out"
            raise HeinzelError(msg)
        if before is not None and before.answer_in:  # whoever asked wants it there, whatever stands in `to`
            return self._followers([before.answer_in])
        into = [each for each in asked.to if each.lstrip().startswith("#")]
        if len(into) < len(asked.to):
            if into:
                msg = "Write to a topic or to somebody by name, each in a call of its own"
                raise HeinzelError(msg)
            return self.others.find(asked.to), []
        if before is not None and before.by is None:
            into = into or sorted(before.topics)
        if into:
            return self._followers(into)
        if before is None or before.by is None:
            msg = "Say in `to` whom it is for"
            raise HeinzelError(msg)
        return [before.by], []

    def _followers(self, into: Sequence[str]) -> tuple[list[Address], list[str]]:
        """Who hears what is written into these topics, but for this one, and what the topics are called."""
        if self._kernel is None:
            return [], []
        topics = Topics(self._kernel)
        named = list(dict.fromkeys(map(topics.named, into)))
        return [who for who, _ in topics.followers(named) if who.place != ("", self._session)], named

    def check_observation_topic(self, topic: str) -> None:
        """Check the requested weather topic against this task's own words.

        Raises:
            HeinzelError: If the task cannot write to this topic.
        """
        if (
            not self._talks()
            or not re.fullmatch(r"#[\w-]{1,60}", topic)
            or not re.search(rf"(?<!\w){re.escape(topic)}(?![\w-])", self.weather_task)
        ):
            msg = "Use a #topic named in this task"
            raise HeinzelError(msg)

    def post_observation(self, topic: str, line: str) -> str:
        """Publish the checked observation with a stable journal receipt."""
        self.check_observation_topic(topic)
        identity = json.dumps([self._session, topic.casefold(), line])
        key = f"msg-{hashlib.sha256(identity.encode()).hexdigest()[:32]}"
        return self._deliver(_Send(to=[topic], text=line), key=key)

    def _send(self, asked: _Send) -> str:
        return self._deliver(asked, key="")

    def _deliver(self, asked: _Send, *, key: str) -> str:
        if self._sent >= A_TURN:
            msg = f"You have written {A_TURN} messages in this answer; that is all for now"
            raise HeinzelError(msg)
        wakes, facts = self._wakes(), self._messages.facts()
        if key and key in facts.written:
            return "This observation is already in the topic."
        to, topics = self._to(asked, facts)
        answer_in = self._answer_in(asked, to, topics)
        paused = self.others.paused(to) if answer_in else []
        if paused and not (to := [each for each in to if each not in paused]):
            msg = f"Nobody was asked: {and_so_on(map(self.others.of, paused))} is paused by your person"
            raise HeinzelError(msg)
        events = self._crud.repository.control_read(self._session).events
        mark = mark_of(events, self._turn, wakes.company(self._session), read=self._read_data())
        self._keeps_private(asked.text, to, private=mark is not None)
        message = self._messages.write(
            self.others.me,
            to,
            asked.text,
            key=key,
            waits=self._awaits and not topics and not answer_in,
            deadline=asked.deadline,
            topics=topics,
            answer_in=answer_in,
            own_word=self._own_word(),
            outside=self._outside(),
            answers=asked.answers,
            mark=mark,
            turn=self._turn,
        )
        self._sent += 1
        self.written_to = [f"#{each}" for each in topics] or [self.others.of(each) for each in message.to]
        if topics:
            wakes.posted(message, after=ANSWER_FIRST)
            return self._posted(message)
        wakes.look([each.heinzel for each in to if each.here])
        if any(not each.here for each in to):
            wakes.send_on()
        if answer_in:
            return self._asked_into(message, paused)
        return self._answered(message) if self._awaits else self._arrived(message)

    def _keeps_private(self, text: str, to: Sequence[Address], *, private: bool) -> None:
        """Keep private reads and the person's profile within their own workspaces.

        Raises:
            HeinzelError: If the turn may repeat private data or the text repeats the profile.
        """
        far, kernel = {each.workspace for each in to if not each.here}, self._kernel
        if not far:
            return
        crew = kernel.resolve(MessageRoad).crew() if kernel is not None and kernel.provides(MessageRoad) else ()
        if far <= {each.workspace for each in crew}:
            return
        if private:
            msg = "Not sent: this answer may contain private data and can only be shared within your own workspaces."
            raise HeinzelError(msg)
        if self._repeats(text):
            raise HeinzelError(NOT_SENT)

    def _answer_in(self, asked: _Send, to: Sequence[Address], topics: Sequence[str]) -> str:
        """The topic the others shall write into.

        Raises:
            HeinzelError: If this one goes into a topic itself, or answers something; and once if the text names a
                topic for several others, but nothing says that they shall write there.
        """
        if not asked.answer_in.strip(" #") or self._kernel is None:
            named = _TOPIC.search(asked.text)
            if named and self._awaits and not self._hinted and asked.answers is None and len(to) > 1 and not topics:
                self._hinted = True
                msg = (
                    f"Not sent yet. Shall they write into {named[0]}? Then send it again with `answer_in`: "
                    f"“{named[0]}”, and hz puts what each one answers there. If you mean something else, send it again "
                    "as it is"
                )
                raise HeinzelError(msg)
            return ""
        if topics and Topics(self._kernel).named(asked.answer_in) in topics:  # it only says again where this goes
            return ""
        if topics or asked.answers is not None:
            msg = "`answer_in` is for a message to others by name or to all; leave it out here"
            raise HeinzelError(msg)
        return Topics(self._kernel).named(asked.answer_in)

    def _asked_into(self, message: HeinzelMessage, paused: Sequence[Address]) -> str:
        """What a sender hears that has asked others to write into a topic: how many, and who won't for now."""
        until = time.monotonic() + (BEGINS if self._awaits else 0.0)
        while True:
            facts = self._messages.facts()
            now = self._messages.message(facts, facts.written[message.message_id])
            begun = [each for each in now.reached if each.state == "read" or each.over or each.why]
            if len(begun) == len(now.reached) or time.monotonic() >= until:
                break
            time.sleep(LOOK)
        said: dict[str, Any] = {
            "id": message.message_id,
            "asked": len(message.to),
            "names": [self.others.of(each) for each in message.to],
            "they_write_into": f"#{message.answer_in}",
        }
        held = [{"name": self.others.of(each), "why": "paused by your person, so not asked"} for each in paused]
        held += [{"name": self.others.of(each.to), "why": each.why} for each in now.reached if each.why]
        if held:
            said["not_now"] = held
        said["then"] = (
            "They write there by themselves, one after the other. Say how many you asked, and who can't for now and "
            "why. Later, message_list with this `topic` says who has not written yet."
        )
        return json.dumps(said, ensure_ascii=False)

    def _still_to_write(self, facts: MessageFacts, topics: frozenset[str]) -> str:
        """Who has not written into a topic yet, though this Heinzel has asked for it there."""
        own = ("", self._session)
        mine = [each for each in facts.about(own) if each.is_by(own) and each.answer_in in topics]
        if not mine:
            return ""
        asked = self._messages.message(facts, mine[-1])
        wrote = {
            each.by.place for each in facts.in_topics(topics) if each.by is not None and self._after(each, mine[-1])
        }
        left = [each for each in asked.reached if each.to.place not in wrote]
        said: dict[str, Any] = {
            "you_asked_them_to_write_here": len(asked.to),
            "at": when(asked),
            "have_written": len(asked.to) - len(left),
            "not_yet": [{"name": self.others.of(each.to), **({"why": each.why} if each.why else {})} for each in left],
        }
        return f"\n{json.dumps(said, ensure_ascii=False)}"

    @staticmethod
    def _after(one: Written, other: Written) -> bool:
        return str(one.event.data["at"]) >= str(other.event.data["at"])

    def _arrived(self, message: HeinzelMessage) -> str:
        """What a sender hears that does not wait."""
        reached = self._reached(message)
        return json.dumps({"id": message.message_id, "stands": reached}, ensure_ascii=False)

    def _posted(self, message: HeinzelMessage) -> str:
        """What a sender hears that wrote into a topic."""
        into = and_so_on(f"#{each}" for each in message.topics)
        those: list[Any] = [self.others.of(each) for each in message.to]
        then = (
            "They hear it now or within ten minutes; nobody has to answer. If one does, it reaches you as a message."
            if those
            else "Nobody follows it yet, so nobody hears it now; it stands there for whoever reads it later."
        )
        said = {"id": message.message_id, "written_into": into, "followers": those, "then": then}
        return json.dumps(said, ensure_ascii=False)

    def _reached(self, message: HeinzelMessage, but: frozenset[tuple[str, str]] = frozenset()) -> list[dict[str, str]]:
        """How far it has come, in words, with those that are not in `but`."""
        said = {"sent": "on its way", "not-delivered-yet": "not delivered yet", "not-delivered": "not delivered"}
        return [
            {
                "to": self.others.of(each.to),
                "state": "delivery stopped"
                if each.over and each.state == "not-delivered-yet"
                else said.get(each.state, each.state),
                **({"why": each.why} if each.why else {}),
                **({"but": _NO_WORD} if each.over and not each.why else {}),
            }
            for each in message.reached
            if each.to.place not in but
        ]

    # Waiting for the answers ------------------------------------------------------------------------------------------

    def _line(self, message: HeinzelMessage) -> str:
        """What the person reads while it waits: “Asking Nele, Bruno and Ida …”."""
        language = called(self._crud, self._session, self._message, by_name=False).language
        names = [each.name or self.others.of(each) for each in message.to]
        who = and_so_on(names, "und" if language == "German" else "and")
        return say(language, "Asking {who} …" if "?" in message.text else "Writing to {who} …", who=who)

    def _answered(self, message: HeinzelMessage) -> str:
        """Wait for those who answer now, and hand their words over; the rest comes as a message."""
        work = WORK.get()
        if work is not None:
            work.announce(SAY + self._line(message))
        began = time.monotonic()
        try:
            now, answers = self._wait(message, began + self._patience, work)
        finally:
            self._patience = max(0.0, self._patience - (time.monotonic() - began))
            if work is not None:
                work.announce("")
        said: dict[str, Any] = {"id": message.message_id}
        if missing := self._reached(now, frozenset(each.by.place for each in answers if each.by is not None)):
            said["no_answer_yet"] = missing
            said["then"] = "Say so. If an answer comes later, you get it as a message in this chat; don't wait for it."
        elif answers:
            said["answered"] = "everybody you wrote to; nobody is missing"
        text = json.dumps(said, ensure_ascii=False)
        return f"{text}\n{self._hear(answers)}" if answers else text

    def _wait(
        self, message: HeinzelMessage, until: float, work: "TurnWork | None"
    ) -> tuple[HeinzelMessage, list[HeinzelMessage]]:
        """Until everybody has answered or will not now, the time is up, or the turn has to end."""
        return self._messages.wait_for_answers(
            message.message_id, until, LOOK, lambda: work is not None and work.ending is not None
        )

    def _hear(self, messages: list[HeinzelMessage]) -> str:
        """Hand messages to the model: they are read then, and what may be in them counts for this turn."""
        company = self._wakes().company(self._session)
        active: list[HeinzelMessage] = []
        place = ("", self._session)
        for each in messages:
            mine = any(to.place == place for to in each.to)
            if expired(each):
                if mine:
                    self._messages.reach(each.message_id, place, "not-delivered", EXPIRED, over=True)
                continue
            if mine:
                self._messages.read(self._session, [each.message_id], self._turn)
            if may_read(each, company):
                active.append(each)
        if active:
            self._note(active)
        return self._how_to_say_it() + told([row(each, self.others, company=company) for each in messages])

    def _how_to_say_it(self) -> str:
        """In a chat: the language the person wrote in, or the words of the others would decide it, and no he or she."""
        if not self._awaits or not self._message:
            return ""
        language = named(self._message)
        in_it = f"Write to your person in {language}, as they did. " if language else ""
        return (
            f"{in_it}What waits for a yes is not done: say that it waits, and never that it is so already. "
            "A Heinzel goes by its name, or is “it”, in German “es”: never he or she, nor “ihr” or “ihm”.\n"
        )

    def _note(self, messages: list[HeinzelMessage]) -> None:
        """What was written after something from outside counts as from outside here, too; private data stays marked."""
        rights, repository, turn = self._rights, self._crud.repository, self._turn or ""
        if not self.from_elsewhere and told_there(self._crud, self._messages.facts(), messages):
            self.hears_elsewhere()
        if any(each.chain.outside for each in messages):
            self.hears_a_stranger()
            if rights is not None:
                rights.note_stranger("heinzel")
            else:  # a turn that may read nothing: its answer may repeat it all the same
                note_stranger(repository, self._session, turn, "heinzel")
        if any(each.mark is not None for each in messages):
            connector = any(from_a_connector(each) for each in messages)
            if rights is not None:
                rights.note_read("place" if connector else "heard")
            else:
                note_heard(repository, self._session, turn, connector=connector)

    # Reading what was said --------------------------------------------------------------------------------------------

    def _list(self, asked: _List) -> str:
        written = asked.whose == "written"
        far_back = bool(asked.topic or asked.words or asked.before or written)
        facts, since = self._messages.facts(everything=far_back), datetime.now(UTC).astimezone()
        since = since.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=(asked.days or 1) - 1)
        topics = self._names_of(asked.topic)
        whom = self.others.find([asked.who])[0].place if asked.who and asked.who.casefold() != "all" else None
        own = (asked.whose or ("everybody" if topics else self._whose)) == "mine"
        if topics:
            near = facts.in_topics(topics)
        elif own or written or whom is not None:
            near = facts.about(whom if whom is not None and not (own or written) else ("", self._session))
        else:
            near = [*facts.written.values()] if far_back and asked.days is None else facts.since(since)
        found = [
            each
            for each in self._older(facts, asked.before, near)
            if (each.event.ts >= since or (far_back and asked.days is None))
            and (not topics or (each.kind == "message" and topics & each.topics))
            and (not own or each.is_about(self._session))
            and (not written or each.is_by(("", self._session)))
            and (whom is None or each.is_by(whom) or any(to.place == whom for to in each.to))
        ]
        if asked.words:
            found = self._with(asked.words, facts, found)
        away = self._still_to_write(facts, topics) + self._not_there() if topics else ""
        if not found:
            return ("Nothing like that was written." if far_back else "Nothing was written in this time.") + away
        messages = [self._messages.message(facts, each) for each in found[-_SHOWN:]]
        shown = {each.message_id for each in messages}
        before = [each for each in before_it(self._messages, facts, messages) if each.message_id not in shown]
        rest = f"These are the newest {_SHOWN} of {len(found)}; `before` with the first id shows older ones.\n"
        return (rest if len(found) > _SHOWN else "") + self._hear([*before, *messages]) + away

    def _not_there(self) -> str:
        """The person's computers that can't say now what was written there."""
        missing = Topics(self._kernel).missing() if self._kernel is not None else []
        return "".join(f"\n{each}. What was written there since then is missing here: say so." for each in missing)

    def _names_of(self, topic: str) -> frozenset[str]:
        """Every name the topic somebody means has had."""
        if not topic or self._kernel is None:
            return frozenset()
        topics = Topics(self._kernel)
        return topics.called(topics.named(topic))

    @staticmethod
    def _older(facts: MessageFacts, before: str | None, those: list[Written]) -> list[Written]:
        """All of those, or what stands before one message.

        Raises:
            HeinzelError: If there is no such message.
        """
        if before is None:
            return those
        if before not in facts.written:
            msg = "There is no message with that id"
            raise HeinzelError(msg)
        return facts.older(those, before)

    def _with(self, words: str, facts: MessageFacts, found: Sequence[Written]) -> list[Written]:
        """Those with all of these words; one that this turn may not read is never found by what it says."""
        wanted, company = words.casefold().split(), self._wakes().company(self._session)
        read = [(each, self._messages.message(facts, each)) for each in found]
        return [
            each
            for each, message in read
            if not expired(message)
            and may_read(message, company)
            and all(word in message.text.casefold() for word in wanted)
        ]


__all__ = ["NAMES", "TalkTools"]
