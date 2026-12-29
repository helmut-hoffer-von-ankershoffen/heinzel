"""Who follows which topic, and who hears of what is new there (ADR 0231).

A topic is a tag: one word for notes and for messages. Which ones a Heinzel follows stands on its page, where everybody
sees it, and beside them those that wake it at once. Nobody who writes needs to know who listens. One of another
workspace hears only where the person shares everything; one at work is written to by its name alone.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._between",
    "heinzel.modules.heinzel._message_journal",
    "heinzel.modules.heinzel._message_road",
    "heinzel.modules.heinzel._note_book",
    "heinzel.modules.heinzel._note_profile",
    "heinzel.modules.heinzel._note_tags",
    "heinzel.modules.heinzel._note_text",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._this_workspace",
    "heinzel.modules.heinzel._topic_alert",
    "heinzel.modules.heinzel._two_places",
]

import contextlib
import logging
import sqlite3
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from functools import cached_property
from typing import TYPE_CHECKING, Any, Final
from urllib.parse import quote

from pydantic import JsonValue

from heinzel import HeinzelError, NoticeKind, Notifications
from heinzel.modules.heinzel._between import Between
from heinzel.modules.heinzel._change_models import Author
from heinzel.modules.heinzel._message_journal import MessageJournal
from heinzel.modules.heinzel._message_models import Address, HeinzelMessage
from heinzel.modules.heinzel._message_road import MessageRoad
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_profile import Profiles
from heinzel.modules.heinzel._note_tags import Tags
from heinzel.modules.heinzel._note_text import tags_of
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._this_workspace import workspace_name
from heinzel.modules.heinzel._topic_alert import TopicAlerts
from heinzel.modules.heinzel._topic_models import (
    AT_ONCE,
    FOLLOWS,
    MOST_FOLLOWED,
    SINCE,
    Follower,
    HeinzelTopic,
    HeinzelTopics,
    YourTopics,
)
from heinzel.modules.heinzel._two_places import theirs
from heinzel.services.core._durable_state import load
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event
from heinzel.services.core._private_control import private_write

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._message_journal import MessageFacts
    from heinzel.modules.heinzel._note_models import NoteBy, Written
    from heinzel.modules.heinzel._note_profile import Profile

logger = logging.getLogger(__name__)

_LINE: Final = 1_000
_NOTICE: Final = 300
PRIVATE: Final = "Something new was written. Read it in hz."
"""What a notice says of words that may repeat private data."""
type Retag = Callable[[list[str]], list[str]]


class Topics:
    """The topics of this workspace, for whoever is signed in."""

    def __init__(self, kernel: "Kernel") -> None:
        """Nothing is read before somebody asks."""
        self._kernel = kernel

    @cached_property
    def _book(self) -> NoteBook:
        return NoteBook(self._kernel)

    @cached_property
    def _pages(self) -> Profiles:
        return Profiles(self._kernel)

    # Looked up once: a question about a thousand topics asks for the same pages and lists again and again. What a
    # change here writes is read again (`_changed`).

    @cached_property
    def _notes(self) -> "tuple[dict[str, int], list[Profile]]":
        """How many notes have each tag, and every page: asked together, so the folder is gone through once."""
        with self._book.looking() as look:
            return look.tag_counts(), self._pages.all(look, kept=True)

    @cached_property
    def _counts(self) -> dict[str, int]:
        """The same counts alone, for who asks only what a topic is called: no page can be missing for that."""
        with self._book.looking() as look:
            return look.tag_counts()

    @property
    def _every_page(self) -> "list[Profile]":
        return self._notes[1]

    @cached_property
    def _names_since(self) -> dict[str, str]:
        """What each tag that was made one with another is called now."""
        return {each.old: each.new for each in Tags(self._book).joins() if not each.undone}

    @cached_property
    def _names_before(self) -> dict[str, list[str]]:
        """The other names under which something was written into each topic."""
        found = dict[str, list[str]]()
        for each in self._facts.topics():
            if (now := self.now(each)) != each:
                found.setdefault(now, []).append(each)
        return found

    @cached_property
    def _facts(self) -> "MessageFacts":
        """Every message ever written, by the name its topic had then."""
        return MessageJournal(self._kernel.resolve(SessionCrud)).facts(everything=True)

    @cached_property
    def _everybody(self) -> list[tuple[Address, frozenset[str]]]:
        """The Heinzels here and in the person's other workspaces, each with all it follows."""
        here = [
            (Address(heinzel=page.session, name=page.name), frozenset(followed_by(page.facts)))
            for page in self._living()
        ]
        there = [
            (
                Address(heinzel=each.id, name=each.name, workspace=each.connection, workspace_name=each.workspace),
                frozenset(map(self.now, each.follows)),  # they may still say the word it had before
            )
            for each in self._far
        ]
        return [*here, *there]

    @cached_property
    def _by_topic(self) -> dict[str, list[Address]]:
        """Who follows each topic."""
        found = dict[str, list[Address]]()
        for who, its in self._everybody:
            for topic in its:
                found.setdefault(topic, []).append(who)
        return found

    @cached_property
    def _awake(self) -> dict[str, frozenset[str]]:
        """The topics of which each message wakes a Heinzel at once."""
        return {page.session: frozenset(_words(page.facts, AT_ONCE)) for page in self._living()}

    def _changed(self) -> None:
        for name in ("_notes", "_counts", "_page_names", "_everybody", "_by_topic", "_awake"):
            self.__dict__.pop(name, None)

    # One vocabulary ---------------------------------------------------------------------------------------------------

    @property
    def _noted(self) -> dict[str, int]:
        """How many notes have each tag."""
        return self._notes[0] if "_notes" in self.__dict__ else self._counts

    def named(self, wanted: str) -> str:
        """The topic somebody means: a near word is one that is there, and a tag that was made another is that one.

        Raises:
            HeinzelError: If it is no word a tag can be.
        """
        known = self.known()  # first, for it asks for the tags of the notes with the pages
        [topic] = tags_of([wanted], [*self._noted, *known])
        return self.now(topic)

    def now(self, topic: str) -> str:
        """What a tag is called since it was made one with another; its name when a note has it all the same."""
        joined = self._names_since
        for _ in joined:
            if topic in self._noted or topic not in joined:
                break
            topic = joined[topic]
        return topic

    def called(self, topic: str) -> frozenset[str]:
        """Every name this topic has had, for reading all that was ever said there."""
        return frozenset({topic, *self._names_before.get(topic, ())})

    def known(self) -> list[str]:
        """The tags that are followed or were written to, whether a note has them or not."""
        followed = [tag for page in self._every_page for tag in followed_by(page.facts)]
        seen = [topic for topic, _ in self.alerts.all()]
        far = [tag for each in self._far for tag in each.follows]
        return list(dict.fromkeys([*followed, *far, *seen, *self.yours(), *self._facts.topics()]))

    # Alerts for the person -------------------------------------------------------------------------------------------

    @cached_property
    def alerts(self) -> TopicAlerts:
        """The topics whose new messages the person wants to see at once."""
        return TopicAlerts(self._kernel, self.now)

    def alert(  # noqa: PLR0913 - as the port of alerts
        self,
        session: str,
        topic: str,
        *,
        watched: bool,
        stranger: bool,
        asks_now: bool,
        author: Author,
        with_sound: bool | None = None,
    ) -> None:
        """Let hz alert the person to what is new there, in this Heinzel's name; it is not woken for that itself.

        `watched`: they typed it in the app; `stranger`: the turn holds somebody else's words; `asks_now`: the
        very message asks for it, so it comes at once for some hours also in their quiet hours; `with_sound`: whether
        they want a sound with it.

        Raises:
            HeinzelError: If it is not their own word.
        """
        topic = self.named(topic)
        if not watched or stranger:
            where = workspace_name(self._kernel.settings.state_dir)  # they may read this at another computer of theirs
            msg = (
                "Not begun: only your person can begin an alert, and this turn holds more than what they typed in the "
                f"app on {where}. They can write it there, in a message of its own: “Alert me on #{topic}”"
            )
            raise HeinzelError(msg)
        stood = topic in self.alerts.of(session)
        theirs = {"watched": watched, "stranger": stranger, "asks_now": asks_now}
        self.alerts.begin(session, topic, **theirs, with_sound=with_sound, author=author)
        if topic in self.follows(session):
            self._follow(session, topic, stop=True)
        if author.turn and not stood:
            self._catch_up(topic, author.turn)

    def _catch_up(self, topic: str, turn: str) -> None:
        """Alert to what was written there before the alert began, though the same wish of the person asked for it.

        A Heinzel may ask the others first and begin the alert then; who is quick has written by that time. The alert
        is on, whatever goes wrong here.
        """
        try:
            journal = MessageJournal(self._kernel.resolve(SessionCrud))
            facts = journal.facts()
            asked = {each.key for each in facts.written.values() if each.event.turn == turn}
            for each in facts.in_topics(self.called(topic)):
                if each.key in asked or each.answers in asked:
                    self._bring_up(journal.message(facts, each))
        except Exception as exc:  # noqa: BLE001 - as when the person is told
            log_event(logger, "heinzel.topic.alert.not.caught.up", level=logging.WARNING, error=broke(exc))

    def _bring_up(self, message: HeinzelMessage) -> bool:
        """Show it where the person asked for an alert; never what may hold a stranger's words."""
        return not message.chain.outside and self.alerts.show(message, PRIVATE)

    # Who follows ------------------------------------------------------------------------------------------------------

    def follow(
        self,
        session: str,
        topic: str,
        *,
        stop: bool = False,
        at_once: bool | None = None,
        ends_alert: Author | None = None,
    ) -> list[str]:
        """Let a Heinzel follow a topic for itself, or stop it; those it follows then.

        `at_once`: whether each message wakes it. `ends_alert`: who takes back in the same step that the person is
        alerted there; without it, as when another Heinzel asked for this, their alert stays.

        Raises:
            HeinzelError: If it follows too many.
        """
        if ends_alert is not None:
            self.alerts.end(session, self.named(topic), ends_alert)
        return self._follow(session, topic, stop=stop, at_once=at_once)

    def _follow(self, session: str, topic: str, *, stop: bool = False, at_once: bool | None = None) -> list[str]:
        topic, page = self.named(topic), self._pages.of(session) or self._pages.refresh(session)
        before, awake = followed_by(page.facts), _words(page.facts, AT_ONCE)
        now = [each for each in before if each != topic]
        if not stop:
            if len(now) >= MOST_FOLLOWED:
                msg = f"You follow {MOST_FOLLOWED} tags already; stop one first"
                raise HeinzelError(msg)
            now = before if topic in before else [*now, topic]
        if stop or at_once is not None:
            awake = [each for each in awake if each != topic] + ([topic] if at_once and not stop else [])
        since = {tag: at for tag, at in _since(page.facts).items() if tag in now}
        if topic in now and topic not in before:
            since[topic] = self._kernel.resolve(SessionCrud).clock().isoformat(timespec="seconds")
        facts: dict[str, JsonValue] = {FOLLOWS: [*now], AT_ONCE: [*awake], SINCE: {**since}}
        self._pages.told(session, **facts)
        self._changed()
        return now

    def follows(self, session: str) -> list[str]:
        """The topics a Heinzel that lives here follows."""
        page = self._pages.of(session)
        return followed_by(page.facts) if page is not None else []

    def at_once(self, session: str) -> frozenset[str]:
        """Those of them that wake it at once; none when its page can't be read, for then it hears a little later."""
        try:
            page = self._pages.of(session)
        except (HeinzelError, OSError, sqlite3.Error) as exc:
            log_event(logger, "heinzel.topic.page.unread", level=logging.WARNING, error=broke(exc))
            return frozenset()
        return frozenset(_words(page.facts, AT_ONCE)) if page is not None else frozenset()

    def since(self, session: str) -> dict[str, datetime]:
        """Since when it follows them, for those that began after hz wrote that down."""
        page, found = self._pages.of(session), dict[str, datetime]()
        for tag, said in _since(page.facts).items() if page is not None else ():
            with contextlib.suppress(ValueError):  # the person may write in that file
                found[tag] = datetime.fromisoformat(said).astimezone(UTC)
        return found

    def followers(self, topics: Iterable[str]) -> list[tuple[Address, frozenset[str]]]:
        """Who follows one of these, here and in the person's other workspaces, each with those it follows."""
        wanted = frozenset(topics)
        return [(who, wanted & its) for who, its in self._everybody if wanted & its]

    def who_follows(self, topic: str) -> list[Follower]:
        """Everybody who follows it, and how; also those in whose name hz only alerts the person."""
        return self._how(topic, self.alerts.all())

    def _how(self, topic: str, every_alert: Iterable[tuple[str, str]]) -> list[Follower]:
        alerts, those = [session for its, session in every_alert if its == topic], self._by_topic.get(topic, ())
        both = {who.heinzel for who in those if who.here}
        names = self._page_names
        return [
            Follower(
                **who.model_dump(),
                at_once=topic in self._awake.get(who.heinzel, ()) if who.here else None,
                alert=who.here and who.heinzel in alerts,
            )
            for who in those
        ] + [
            Follower(heinzel=session, name=names.get(session, ""), alert=True)
            for session in alerts
            if session not in both
        ]

    @cached_property
    def _page_names(self) -> dict[str, str]:
        """What each Heinzel here is called; made once, not for each topic."""
        return {page.session: page.name for page in self._every_page if page.mine}

    def _living(self) -> "list[Profile]":
        return [each for each in self._every_page if each.mine and each.facts.get("state") != "retired"]

    @cached_property
    def _far(self) -> list[Any]:
        """The Heinzels of the workspaces that share everything."""
        kernel = self._kernel
        if not kernel.provides(Between) or not kernel.provides(MessageRoad):
            return []
        own = {each.place for each in kernel.resolve(MessageRoad).crew()}
        return [each for each in kernel.resolve(Between).neighbours() if (each.connection, each.id) in own]

    def missing(self) -> list[str]:
        """The person's other computers that are not there now, so what was written there since then is not here."""
        kernel = self._kernel
        away = kernel.resolve(MessageRoad).away() if kernel.provides(MessageRoad) else ()
        return [
            f"{name} is not there now; it was last heard on {theirs(heard):%a %Y-%m-%d at %H:%M}"
            if heard is not None
            else f"{name} is not there now"
            for name, heard in away
        ]

    # Two tags become one ----------------------------------------------------------------------------------------------

    def follow_instead(self, old: str, new: str) -> list[str]:
        """Let whoever follows `old` follow `new` in its place; who they are, for taking it back. The person is “”."""
        those = [page.session for page in self._living() if old in followed_by(page.facts)]
        those += [""] if old in self.yours() else []
        self._rename(those, old, new)
        return those

    def follow_back(self, sessions: Iterable[str], new: str, old: str) -> None:
        """Take that back."""
        self._rename(sessions, new, old)

    def _rename(self, sessions: Iterable[str], old: str, new: str) -> None:
        def how(tags: list[str]) -> list[JsonValue]:
            return [*dict.fromkeys(new if each == old else each for each in tags)]

        for session in sessions:
            if not session:
                self._keep(new if each == old else each for each in self.yours())
            elif (page := self._pages.of(session)) is not None:
                facts = page.facts
                since = _since(facts)
                began: dict[str, JsonValue] = {new if tag == old else tag: since[tag] for tag in reversed([*since])}
                told: dict[str, JsonValue] = {
                    FOLLOWS: how(followed_by(facts)),
                    AT_ONCE: how(_words(facts, AT_ONCE)),
                    SINCE: began,
                }
                self._pages.told(session, **told)
        self._changed()

    # The person -------------------------------------------------------------------------------------------------------

    @property
    def _file(self) -> Any:  # noqa: ANN401 - a path
        return self._book.own / "your-topics.json"

    def yours(self) -> list[str]:
        """The topics the person follows: they get a notice for each message there."""
        return load(self._file, "the list of the topics you follow", YourTopics.model_validate_json, YourTopics).topics

    def you_follow(self, topic: str, *, stop: bool = False) -> list[str]:
        """Let the person follow a topic, or stop it.

        Raises:
            HeinzelError: If they follow too many.
        """
        topic = self.named(topic)
        now = [each for each in self.yours() if each != topic] + ([] if stop else [topic])
        if len(now) > MOST_FOLLOWED:
            msg = f"You follow {MOST_FOLLOWED} topics already; stop one first"
            raise HeinzelError(msg)
        self._keep(now)
        return now

    def _keep(self, topics: Iterable[str]) -> None:
        with self._book.writing():
            private_write(self._file, YourTopics(topics=[*dict.fromkeys(topics)]).model_dump_json())

    def tell_the_person(self, message: HeinzelMessage) -> None:
        """Alert them, or send a notice if they follow this topic and did not write it; it never stops the message.

        What may hold a stranger's words, or came a day late, brings up no screen: it is a notice there, too.
        """
        try:
            if self._bring_up(message):
                return
            wanted = {*self.yours(), *(topic for topic, _ in self.alerts.all())}
            into = [each for each in message.topics if self.now(each) in wanted] if message.by is not None else []
            if not into or message.by is None:
                return
            text = " ".join(message.text.split())
            self._kernel.resolve(Notifications).emit_once(
                NoticeKind.HEINZEL,
                f"#{into[0]}",
                (PRIVATE if message.mark is not None else f"{message.by.name}: {text}")[:_NOTICE],
                route=_page(into[0]),
                command=f"hz heinzel topic {into[0]}",
                key=f"heinzel-topic:{message.message_id}",
            )
        except Exception as exc:  # noqa: BLE001 - the message is written, whoever hears of it
            log_event(logger, "heinzel.topic.person.not.told", level=logging.WARNING, error=broke(exc))

    # All of them ------------------------------------------------------------------------------------------------------

    def all(self) -> HeinzelTopics:
        """Every topic with who follows it and how much was said, the newest first."""
        known = self.known()
        yours, alerts, found = self.yours(), self.alerts.all(), list[HeinzelTopic]()
        for topic in dict.fromkeys(map(self.now, known)):
            said = self._facts.in_topics(self.called(topic))
            found.append(
                HeinzelTopic(
                    topic=topic,
                    followers=self._how(topic, alerts),
                    you_follow=topic in yours,
                    messages=len(said),
                    last=max((each.event.ts for each in said), default=None),
                    notes=self._noted.get(topic, 0),
                )
            )
        newest = sorted(found, key=lambda each: (-(each.last.timestamp() if each.last is not None else 0), each.topic))
        return HeinzelTopics(topics=newest, missing=self.missing())


def _page(topic: str) -> str:
    """Where the app shows a topic."""
    return f"/heinzel/topic/{quote(topic, safe='')}"


def followed_by(facts: Mapping[str, JsonValue]) -> list[str]:
    """The tags a page says its Heinzel follows."""
    return _words(facts, FOLLOWS)


def _since(facts: Mapping[str, JsonValue]) -> dict[str, str]:
    said = facts.get(SINCE)
    return {tag: str(at) for tag, at in said.items()} if isinstance(said, dict) else {}


def _words(facts: Mapping[str, JsonValue], name: str) -> list[str]:
    said = facts.get(name)
    return [str(each) for each in said] if isinstance(said, list) else []


# News of notes --------------------------------------------------------------------------------------------------------


def tell(kernel: "Kernel", wrote: "Written", by: "NoteBy") -> int:
    """Let every Heinzel that follows one of a note's tags know of a change; how many will hear of it.

    It never stops the writing: a follower that can't be told is one line in the log.
    """
    from heinzel.modules.heinzel._message_wakes import MessageWakes  # noqa: PLC0415 - it needs the topics itself

    if not wrote.news or not wrote.tags:  # nobody can follow it, so nobody is looked for
        return 0
    told = 0
    try:
        if not kernel.provides(MessageWakes):
            return 0
        wakes = kernel.resolve(MessageWakes)
        who = Address(heinzel=by.heinzel, name=by.name) if by.heinzel is not None else None
        for reader, tags in Topics(kernel).followers(wrote.tags):
            line = line_of(wrote, tags)
            told += wakes.update(reader, line, who, turn=by.turn or None, outside=wrote.marked, topics=tags)
    except Exception as exc:  # noqa: BLE001 - the note is written, whoever hears of it
        log_event(logger, "heinzel.note.follower.not.told", level=logging.WARNING, error=broke(exc))
    return told


def line_of(wrote: "Written", tags: Iterable[str]) -> str:
    """What a follower hears: which note, what is new, and why it hears of it. Of a marked note only that it changed."""
    if wrote.marked:
        said = "A note with a tag you follow has changed. It may hold words of somebody else; note_read shows it."
    else:
        said = f"The note “{wrote.title}” has changed: {wrote.news}"
    return f"{said[: _LINE - 200]} Tags: {', '.join(sorted(tags))[:150]}."


def topics(kernel: "Kernel") -> list[str]:
    """The tags that are followed or were written to, for whoever gives a note its tags."""
    return Topics(kernel).known()


__all__ = ["PRIVATE", "Topics", "followed_by", "line_of", "tell", "topics"]
