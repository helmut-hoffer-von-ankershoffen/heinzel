"""The notes in a chat and in a run of a job, beside the tools those have already (ADR 0218).

A chat writes, reads and hears the few notes that fit the message. A run, which nobody watches, only reads. A file of
its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._dream_heard",
    "heinzel.modules.heinzel._message_names",
    "heinzel.modules.heinzel._note_book",
    "heinzel.modules.heinzel._note_profile",
    "heinzel.modules.heinzel._note_told",
    "heinzel.modules.heinzel._okf_tools",
    "heinzel.modules.heinzel._profile_ask",
    "heinzel.modules.heinzel._profile_talk",
    "heinzel.modules.heinzel._said_changes",
    "heinzel.modules.heinzel._said_language",
    "heinzel.modules.heinzel._typed_words",
]

import contextlib
import json
import logging
from collections.abc import Callable, Iterator, Sequence
from functools import cached_property, partial
from typing import TYPE_CHECKING, Any, ClassVar, Final, cast, override

from pydantic import JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel._command_tools import HandTools
from heinzel.modules.heinzel._data_journal import READ, note_heard
from heinzel.modules.heinzel._dream_heard import learned
from heinzel.modules.heinzel._instruction_place import Place
from heinzel.modules.heinzel._job_tools import JobTools
from heinzel.modules.heinzel._message_names import YOU
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_kit import READING, WRITING, NoteKit, Turn, schemas
from heinzel.modules.heinzel._note_models import NoteBy, NoteMark, Whose
from heinzel.modules.heinzel._note_profile import Profiles
from heinzel.modules.heinzel._note_told import told
from heinzel.modules.heinzel._okf_tools import BundleTools
from heinzel.modules.heinzel._pointing import PointedThings
from heinzel.modules.heinzel._profile_ask import ask_for_profile
from heinzel.modules.heinzel._profile_talk import NEWEST, ProfileTalk
from heinzel.modules.heinzel._said_changes import without_repeating
from heinzel.modules.heinzel._said_language import language_of
from heinzel.modules.heinzel._thing_tools import IN_A_CHAT, Things, ThingTools
from heinzel.modules.heinzel._turn_pace import FILES
from heinzel.modules.heinzel._turn_talk import Prompt
from heinzel.modules.heinzel._typed_words import typed_here
from heinzel.modules.heinzel._web_tools import WebTools
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event

if TYPE_CHECKING:
    from datetime import datetime

    from pydantic_ai.models import Model

    from heinzel import SessionEvent
    from heinzel.modules.heinzel._data_rights import TurnDataRights
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._session_models import SessionMessage
    from heinzel.modules.heinzel._session_protocol import SessionRepository

logger = logging.getLogger(__name__)

NOT_IN_A_RUN: Final = "may repeat your person's private data, so no run reads it; do without it"


class ThingsAndNotes(PointedThings):
    """What goes along with a message: its files, and behind them the notes that fit it."""

    def __init__(  # noqa: PLR0913, PLR0917 - as `Things`
        self,
        crud: "SessionCrud",
        session: str,
        message: "SessionMessage",
        events: "Sequence[SessionEvent]",
        model: "Model",
        rights: "TurnDataRights | None",
        room: int = FILES,
        *,
        file_destination: str = "",
    ) -> None:
        """Hold what the chat has and what this message says; nothing is looked up yet."""
        super().__init__(crud, session, message, events, model, rights, room, file_destination=file_destination)
        self.about = message.text
        self.kit: NoteKit | None = None
        """The notes, once this turn has the tools for them."""
        self.todo: dict[str, JsonValue] | None = None
        """What the Heinzel has to do, as every question of this turn hears it."""
        self.heard_in_a_note: Callable[[], None] = lambda: None
        """Told before the model hears a note that may hold somebody else's words."""

    @override
    def hears(self, note: Callable[[str], None], repository: "SessionRepository", turn: str) -> None:
        """Have the turn marked by files as before, and by notes: those are a stranger's words, not private data."""
        super().hears(note, repository, turn)
        self.heard_in_a_note = partial(note, "")

    @override
    def prompt(
        self,
        model: "Model",
        front: Sequence[dict[str, Any]],
        entries: Sequence[dict[str, Any]],
        current: dict[str, Any],
        at: "datetime",
        notes: Sequence[dict[str, str]] = (),
    ) -> Prompt:
        """The conversation as the AI gets it, and behind it, for this question alone, the notes that fit it."""
        fitting = [cast("dict[str, str]", line) for line in (self.todo, *self._lines) if line is not None]
        return super().prompt(model, front, entries, current, at, [*notes, *fitting])

    @cached_property
    def _lines(self) -> list[dict[str, JsonValue]]:
        """The same for each question of this turn: the notes that fit, and what the Heinzel has learned."""
        return lines_of(self.kit) if self.kit is not None else []


def lines_of(kit: NoteKit) -> list[dict[str, JsonValue]]:
    """What a turn hears of the notes without asking."""
    return [line for line in (hear(kit), or_none(lambda: learned(kit.book, kit.turn.session))) if line is not None]


def or_none[T](make: Callable[[], T]) -> T | None:
    """What the notes give a turn; None when they fail, for no answer and no run may ever stop for them."""
    try:
        return make()
    except Exception as exc:  # noqa: BLE001 - the turn goes on without notes, and the log says why
        log_event(logger, "heinzel.notes.not.there", level=logging.WARNING, error=broke(exc))
        return None


def hear(kit: NoteKit) -> dict[str, JsonValue] | None:
    """The line of the notes for a turn, if there is any note."""

    def line() -> dict[str, JsonValue] | None:
        said, seen = told(kit.book, kit.turn.about, kit.turn.session)
        kit.has_seen(seen)
        return said

    return or_none(line)


class NoteTools(ThingTools):
    """The tools of a chat, with the ones for notes."""

    ONLY_LOOK: ClassVar[frozenset[str]] = IN_A_CHAT | {"bundle_look"}

    def __init__(self, things: ThingsAndNotes, *args: Any, **kwargs: Any) -> None:  # noqa: ANN401 - what `ThingTools` takes
        """`things`: what goes along with the message; from now on also the notes that fit it."""
        super().__init__(things, *args, **kwargs)
        self._notes_of = things
        things.kit = self._kit
        self._bundles = BundleTools(self._make.places, lambda: self._kit, self._sees, things.about)

    @cached_property
    def _kit(self) -> NoteKit | None:
        """The notes for this turn; None where nobody can say where they are."""
        if (kernel := self._kernel) is None:
            return None
        if (book := or_none(lambda: NoteBook(kernel))) is None:
            return None
        turn = Turn(
            session=self._session,
            about=self._notes_of.about,
            message=self._message,
            whose=self._writes_as,
            heard_a_stranger=lambda: self._notes_of.heard_in_a_note(),  # noqa: PLW0108 - the turn sets it later
            heard_private=self._heard_private,
            refuses=self._refuses,
            language=lambda: language_of(self._name()),
            says_how=self._how_to_say_it,
            those=self._those,
            steered=self._steered,
            watched=self._typed,
            asks_alert=self._asks_alert,
            stranger=self._maybe_not_theirs,
            profile=or_none(lambda: self._profile_of(book)),
            may_sound=self._may_sound,
        )
        kit = or_none(lambda: NoteKit(book, turn))
        if kit is not None:
            or_none(lambda: Profiles(kernel).refresh(self._session))  # what hz knows of this Heinzel, on its page
        return kit

    def _steered(self) -> bool:
        """Whether this turn has read something that could ask for what its person did not."""
        return not self._may_ask()

    def _profile_of(self, book: NoteBook) -> ProfileTalk:
        """The profile of the person, as far as what they typed here changes it."""
        crud = self._journal.crud
        return ProfileTalk(
            book,
            by=lambda: self._writes_as().by,
            typed=lambda: typed_here(crud, self._session, most=NEWEST, at_home=True),
            just_typed=bool(self._message.strip()),
            elsewhere=self._was_written_elsewhere,
            heard=lambda: self._read() if self._heard_a_stranger() else "",
            ask=lambda wanted: ask_for_profile(
                crud, self._session, wanted, after_reading=self._heard_a_stranger(), turn=self._turn
            ),
            language=lambda: language_of(self._name()),
        )

    def _was_written_elsewhere(self) -> bool:
        """Whether the person wrote it at another computer: a chat with skills knows (`SkillTools`)."""
        return False

    def _typed_here(self) -> str:
        """The message of this turn; empty where it may be the wish of words from another computer (`SkillTools`)."""
        return self._message

    def _typed(self) -> bool:
        """Whether the person wrote in the app what this turn answers; a script or a linked page may send any words."""
        return bool(self._message) and self._crud.repository.authentication in {"web-session", "cli"}

    def _asks_alert(self, topic: str) -> bool:
        """Whether the message the person typed asks for this alert; a link's text and hz's own at a press never do."""
        from heinzel.modules.heinzel._alert_word import asks_alert  # noqa: PLC0415 - only for an alert

        return self._typed() and asks_alert(self._message, topic)

    def _maybe_not_theirs(self, topic: str) -> bool:
        """Whether an alert to this topic may be somebody else's wish; not when the very message asks for it."""
        return self._others_words() and not self._asks_alert(topic)

    def _others_words(self) -> bool:
        return bool(not self._may_ask() or self._outside())

    def _may_sound(self) -> bool:
        """Whether a sound is the person's own wish: nobody else's words are here, or the very message asks for it."""
        from heinzel.modules.heinzel._alert_word import asks_sound  # noqa: PLC0415 - only for an alert

        return self._typed() and (not self._others_words() or asks_sound(self._message))

    def _those(self, names: Sequence[str]) -> list[tuple[str, str]]:
        """The Heinzels of this workspace with these names; none: this one.

        Raises:
            HeinzelError: If one is not there, or lives in another workspace.
        """
        if not names:
            return [(self._session, "")]
        others = self.others
        own = {YOU, others.me.name.casefold()}
        found = [(self._session, "")] if any(each.casefold() in own for each in names) else []
        wanted = [each for each in names if each.casefold() not in own]
        for one in others.find(wanted) if wanted else ():
            if not one.here:
                msg = f"{others.of(one)} lives in another workspace; write to it, and it can follow it there"
                raise HeinzelError(msg)
            found.append((one.heinzel, others.of(one)))
        return found

    @property
    @override
    def names(self) -> frozenset[str]:
        """The tools this turn has."""
        return super().names | self._bundles.names | (READING | WRITING if self._kit is not None else frozenset[str]())

    @override
    def schemas(self) -> list[dict[str, JsonValue]]:
        """How the model sees them."""
        noted = schemas(writes=True) if self._kit is not None else []
        return [*super().schemas(), *noted, *self._bundles.schemas()]

    @override
    def _do(self, name: str, arguments: dict[str, JsonValue]) -> str:
        if self._kit is not None and name in READING | WRITING:
            return self._kit.do(name, arguments)
        return super()._do(name, arguments)

    @override
    def _does(self, name: str, arguments: dict[str, JsonValue]) -> str:
        if name in self._bundles.names:
            return self._things.said.keep(self._bundles.dispatch(name, arguments), arguments)
        return super()._does(name, arguments)

    @override
    def _places_of(self, name: str, arguments: dict[str, JsonValue]) -> Iterator[Place]:
        """Also where a bundle lies, for a folder with one can have instruction files as any other.

        Yields:
            Each such place.
        """
        if name not in self._bundles.names:
            yield from super()._places_of(name, arguments)
            return
        with contextlib.suppress(HeinzelError):
            yield from map(Place, self._bundles.places_of(arguments))

    @override
    def with_changes(self, text: str) -> str:
        """The turn's answer, and before it what was noted."""
        said = self._kit.said() if self._kit is not None else []
        return "\n\n".join(filter(None, [*said, super().with_changes(without_repeating(text) if said else text)]))

    # What the notes need to know of the turn --------------------------------------------------------------------------

    def _writes_as(self) -> Whose:
        """Who writes, and what this turn has read or heard before: the note may repeat it."""
        strangers = self._stranger or (self._rights is not None and self._rights.heard_a_stranger())
        by = NoteBy(heinzel=self._session, name=str(self._name()), turn=self._turn or "")
        return Whose(by, NoteMark(private=self._kinds(), strangers=strangers))

    def _kinds(self) -> list[str]:
        """The kinds of private data in this turn, also those it only heard of in its talk."""
        if not self._read_data():
            return []
        events = self._journal.crud.repository.control_read(self._session).events
        kinds = {str(each.data.get("kind")) for each in events if each.kind == READ and each.turn == self._turn}
        return sorted(kinds) or ["heard"]

    def _heard_private(self, kinds: Sequence[str] = ()) -> None:
        """Mark the turn for what may repeat private data; `kinds`: what whoever wrote it had read, as far as known."""
        connector = "place" in kinds
        if self._rights is not None:
            self._rights.note_read("place" if connector else "heard")
        elif self._turn:
            note_heard(self._journal.crud.repository, self._session, self._turn, connector=connector)

    def _refuses(self, mark: NoteMark) -> str:
        if mark.private and not self._hears_all:
            return (
                "may repeat your person's private data, which this chat goes without; they can read it on the note's "
                "page in the app"
            )
        return ""


class RunNoteTools(HandTools, WebTools):
    """The tools of a run, which may read notes and writes none."""

    def __init__(self, *args: Any, about: str = "", **kwargs: Any) -> None:  # noqa: ANN401 - what `HandTools` takes
        """`about`: what the job is about."""
        super().__init__(*args, **kwargs)
        self._about = about
        self.heard: Callable[[], None] = self.hears_a_stranger
        """Told before the run hears what a stranger may have written."""

    @cached_property
    def _kit(self) -> NoteKit | None:
        return or_none(self._made)

    def _made(self) -> NoteKit | None:
        """The notes for this run; without any it is offered nothing more."""
        if self._kernel is None:
            return None
        turn = Turn(
            session=self._session,
            about=self._about,
            heard_a_stranger=lambda: self.heard(),  # noqa: PLW0108 - the turn sets it later
            refuses=lambda mark: NOT_IN_A_RUN if mark.private else "",
        )
        book = NoteBook(self._kernel)
        with book.looking() as look:
            return NoteKit(book, turn) if look.written else None

    @property
    @override
    def names(self) -> frozenset[str]:
        """The tools this run has."""
        return super().names | (READING if self._kit is not None else frozenset[str]())

    @override
    def schemas(self) -> list[dict[str, JsonValue]]:
        """How the model sees them."""
        return [*super().schemas(), *(schemas(writes=False) if self._kit is not None else [])]

    @override
    def _do(self, name: str, arguments: dict[str, JsonValue]) -> str:
        if self._kit is not None and name in READING:
            return self._kit.do(name, arguments)
        return super()._do(name, arguments)

    def notes_for(self, said: str) -> str:
        """What a run hears, and behind it the notes that fit its job."""
        lines = lines_of(self._kit) if self._kit is not None else []
        return "\n".join([said, *(json.dumps(line, ensure_ascii=False) for line in lines)])


def tell_of_strangers(
    things: Things, tools: JobTools | None, note: Callable[[str], None], repository: "SessionRepository", turn: str
) -> None:
    """Let files and notes tell the turn that they hold somebody else's words."""
    things.hears(note, repository, turn)
    if isinstance(tools, RunNoteTools):
        tools.heard = partial(note, "")


__all__ = ["NoteTools", "RunNoteTools", "ThingsAndNotes", "tell_of_strangers"]
