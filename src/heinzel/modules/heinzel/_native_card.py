"""One card as it goes to a device: each size, how it looks later, until when it is fresh (ADR 0249).

A design of the Heinzel comes first; a size it leaves out, or one that no longer holds with its values, is made by
hz. Nothing here starts an AI or a reading of a service: it takes the values hz has.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._artifact_journal",
    "heinzel.modules.heinzel._native_faces",
    "heinzel.modules.heinzel._native_pictures",
    "heinzel.modules.heinzel._native_room",
    "heinzel.modules.heinzel._native_sources",
    "heinzel.modules.heinzel._native_waiting",
    "heinzel.modules.heinzel._said_language",
    "heinzel.modules.heinzel._session_crud",
]

import hashlib
import hmac
import json
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final, Literal, cast

from pydantic import AwareDatetime, Field, JsonValue

from heinzel.modules.heinzel._artifact_journal import Kept
from heinzel.modules.heinzel._artifact_models import Artifact, Countdown, File, Page, RandomNumber, Report, Waiting
from heinzel.modules.heinzel._native_faces import Faces, countdown, counters, drawn, long_text, waiting_cards
from heinzel.modules.heinzel._native_fill import Filled, Filler, Press, Remembered, Source, pressed
from heinzel.modules.heinzel._native_memory import CardMemory, anew_at, cells_at, remembered
from heinzel.modules.heinzel._native_models import FACES, VERSION, Face, Memory, Native
from heinzel.modules.heinzel._native_pictures import Pictures
from heinzel.modules.heinzel._native_room import readable
from heinzel.modules.heinzel._native_sources import Values, at_that_time, hides, values_of
from heinzel.modules.heinzel._native_tree import Node, TreeError, finished, walk
from heinzel.modules.heinzel._native_waiting import what_waits
from heinzel.modules.heinzel._said_language import SMALL
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.services.session._chat_writes import write_log
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel.kernel import Kernel

DRAWN: Final = "number"
"""The cell in which a random number is kept."""
MAX_CARD: Final = 128 * 1024
_ROOM_BESIDE: Final = 2048
"""What the names and times of a card take beside its faces."""
MAX_LATER: Final = 24
MAX_CARD_PICTURES: Final = 8
_AHEAD: Final = timedelta(hours=48)
_AHEAD_PRIVATE: Final = timedelta(hours=24)
_SOONEST: Final = timedelta(minutes=15)
_LATEST: Final = timedelta(hours=6)
_USUAL: Final = timedelta(minutes=30)
_LETTERS: Final = re.compile(r"[äöüß]", re.IGNORECASE)
_NOW: Final = {False: "Now", True: "Jetzt"}
"""In the list of cards for one whose title may repeat what its Heinzel read."""


class Later(BaseModel):
    """How the card looks from a moment on that hz already knows of."""

    at: AwareDatetime = Field(description="From when on it looks like this.")
    faces: dict[Face, JsonValue] = Field(description="What each size shows from then on.")


class DeviceCard(BaseModel):
    """A card with everything a device needs to draw it, also when it can't reach hz for a while."""

    version: int = Field(default=VERSION, description="The version of the form of a card.")
    id: str = Field(description="Which card it is.")
    title: str = Field(description="What it is called.")
    maker: str = Field(description="The Heinzel that made it.")
    chat: str | None = Field(default=None, description="The chat that `chat` opens.")
    waiting: str | None = Field(
        default=None, description="The chat that `waiting` opens: where a card has waited longest; null: nothing waits."
    )
    revision: str = Field(description="Another one whenever anything of it is another.")
    private: bool = Field(default=False, description="Whether something in it is hidden on a locked device.")
    generated_at: AwareDatetime = Field(description="When it was put together.")
    as_of: AwareDatetime | None = Field(default=None, description="From when its oldest value is.")
    fresh_until: AwareDatetime | None = Field(default=None, description="After it the card is shown with its age.")
    look_again: AwareDatetime = Field(description="When it is worth asking again.")
    language: Literal["en", "de"] = Field(
        default="en", description="The language of its words, also for the app's own."
    )
    opens: str = Field(default="card", description="What a press on it opens.")
    faces: dict[Face, JsonValue] = Field(description="The finished tree of each size it has.")
    later: list[Later] = Field(
        default_factory=list[Later], description="How it looks at later times, without asking hz again."
    )


@dataclass(slots=True)
class Made:
    """A card, and what of it stays in hz."""

    card: DeviceCard
    presses: dict[str, Press] = field(default_factory=dict[str, Press])
    pictures: dict[str, str] = field(default_factory=dict[str, str])
    """The file in Files behind each picture."""
    opens_waiting: bool = False
    """Whether a press on it leads to what waits."""


def is_german(artifact: Artifact) -> bool:
    """Whether hz's own words on this card are German: as was kept with the design, else by its title."""
    if artifact.native is not None:
        return artifact.native.german
    return looks_german(artifact.title)


def looks_german(text: str) -> bool:
    """Whether these few words are German."""
    return bool(_LETTERS.search(text) or SMALL["German"].search(text.casefold()))


class Cards:
    """Puts together the cards of one owner's Heinzels."""

    def __init__(self, kernel: "Kernel", crud: SessionCrud) -> None:
        """Keep the workspace and the store."""
        self._kernel, self._crud = kernel, crud

    @staticmethod
    def memory_of(kept: Kept) -> dict[str, Memory]:
        """What this card can remember, with the bounds of each number."""
        return Composer(kept.artifact, Values(), repeats=kept.repeats).native.memory

    def made(self, session: str, maker: str, kept: Kept, *, memory: CardMemory | None = None) -> Made:
        """The card as it is now."""
        artifact, now = kept.artifact, datetime.now(UTC)
        values = values_of(self._kernel, self._crud, session, kept, german=is_german(artifact))
        if memory is None:
            memory = remembered(self._kernel.settings.state_dir, session, artifact.artifact_id)
        stamp = Pictures(self._kernel).stamp
        made = composed(
            artifact,
            values,
            memory,
            now,
            repeats=kept.repeats,
            hidden=hides(kept),
            maker=maker,
            chat=session,
            stamp=stamp,
            key=write_log(self._kernel).salt(),
        )
        if made.opens_waiting:
            waiting = what_waits(self._kernel, self._crud).chat
            revision = hashlib.sha256(f"{made.card.revision}:{waiting}".encode()).hexdigest()[:32]
            made.card = made.card.model_copy(update={"waiting": waiting, "revision": revision})
        return made


def composed(  # noqa: PLR0913 - what a card is of, and whose it is
    artifact: Artifact,
    values: Values,
    memory: CardMemory,
    now: datetime,
    *,
    repeats: bool,
    hidden: bool,
    maker: str,
    chat: str,
    stamp: Callable[[str], str] = lambda _: "0",
    key: bytes = b"",
) -> Made:
    """The card of these values at this moment. `hidden`: its words may repeat the person's own data.

    `key`: a secret of this installation, so that nobody can guess at the values by the revision.
    """
    one = Composer(artifact, values, repeats=repeats, hidden=hidden, stamp=stamp)
    faces = one.faces(memory, now)
    private = hidden or any(each.private for each in faces.values())
    looks = (  # one after the other: the first without room ends the work
        Later(at=at, faces={size: _plain(each.face) for size, each in one.faces(memory, at).items()})
        for at in one.moments(memory, now, _AHEAD_PRIVATE if private else _AHEAD)
    )
    shown: dict[Face, JsonValue] = {size: _plain(each.face) for size, each in faces.items()}
    later = _within(shown, looks)
    said = json.dumps([artifact.title, shown, [each.model_dump(mode="json") for each in later]], sort_keys=True)
    card = DeviceCard(
        id=artifact.artifact_id,
        title=artifact.title,
        maker=maker,
        chat=chat,
        revision=hmac.digest(key + artifact.artifact_id.encode(), said.encode(), "sha256").hex()[:32],
        private=private,
        generated_at=now,
        as_of=values.as_of,
        fresh_until=values.fresh_until,
        look_again=_look_again(values, later, now),
        language="de" if is_german(artifact) else "en",
        faces=shown,
        later=later,
    )
    presses = {key: press for each in faces.values() for key, press in each.presses.items()}
    return Made(card, presses, one.pictures, opens_waiting=any(_leads_to_waiting(each.face) for each in faces.values()))


def _leads_to_waiting(face: Node) -> bool:
    root = face["root"]
    return face.get("opens") == "waiting" or any(
        each.get("to") == "waiting" for each in (walk(cast("Node", root)) if isinstance(root, dict) else ())
    )


def _look_again(values: Values, later: list[Later], now: datetime) -> datetime:
    wanted = values.again if values.again is not None else now + (_USUAL if values.fresh_until else _LATEST)
    if later:
        wanted = min(wanted, later[-1].at)
    return min(max(wanted, now + _SOONEST), now + _LATEST)


def _within(faces: Mapping[Face, JsonValue], later: Iterable[Later]) -> list[Later]:
    """As many later looks as a card has room for; the late ones go first."""
    room = MAX_CARD - _ROOM_BESIDE - len(json.dumps(faces))
    found = list[Later]()
    for each in later:
        room -= len(each.model_dump_json())
        if room < 0:
            break
        found.append(each)
    return found


def _as_words(text: str) -> str:
    """The same words, which name no value: a title may hold “{$rent}” and means just that."""
    return text.replace("{$", "{\u2009$")


def _plain(face: Node) -> JsonValue:
    plain: JsonValue = json.loads(json.dumps(face, allow_nan=False))
    return plain


class Composer:
    """The faces of one card out of its design and its values."""

    def __init__(
        self,
        artifact: Artifact,
        values: Values,
        *,
        repeats: bool,
        hidden: bool = True,
        stamp: Callable[[str], str] = lambda _: "0",
    ) -> None:
        """Keep both; `repeats`: its words may be somebody else's; `hidden`: they may repeat private data.

        `stamp`: another word whenever a picture in Files is another one; empty when there is none of this name.
        """
        self._artifact, self._values, self._repeats = artifact, values, repeats
        self._hidden = hidden
        self._german, shows = is_german(artifact), artifact.shows
        self._native = artifact.native or Native()
        self.pictures = dict[str, str]()
        self._stamp = stamp
        if isinstance(shows, RandomNumber):
            start = shows.low + int(hashlib.sha256(artifact.artifact_id.encode()).hexdigest(), 16) % (
                shows.high - shows.low + 1
            )
            cell = Memory(start=start, low=shows.low, high=shows.high)
            self._native = self._native.model_copy(update={"memory": {**self._native.memory, DRAWN: cell}})

    @property
    def native(self) -> Native:
        """The design with what hz adds to it."""
        return self._native

    def moments(self, memory: CardMemory, now: datetime, ahead: timedelta) -> list[datetime]:
        """The moments at which it looks different by itself, the next one first."""
        found = [*self._values.ends]
        if isinstance(self._artifact.shows, Countdown):
            found.append(self._artifact.shows.until)
        if (anew := anew_at(memory, self._native.memory, now)) is not None:
            found.append(anew)
        return sorted({each.astimezone(UTC) for each in found if now < each <= now + ahead})[:MAX_LATER]

    def _own(self, sources: Mapping[str, Source], at: datetime) -> dict[Face, object]:
        """The templates hz makes itself."""
        title, shows = _as_words(self._artifact.title), self._artifact.shows
        match shows:
            case Countdown(until=until) if until > at:
                return countdown(
                    title, until.isoformat(timespec="seconds"), self._artifact.made_at.isoformat(timespec="seconds")
                )
            case Countdown():
                sources = {"value": Source([{"value": _NOW[self._german]}], private=False)}
            case RandomNumber():
                return drawn(title, DRAWN, german=self._german)
            case Report() | File():
                return long_text(title, next(iter(sources)))
            case Waiting():
                return waiting_cards(title, german=self._german)
            case Page(data=[]) if self._native.memory:
                return counters(title, self._native.memory, german=self._german)
            case _:
                pass
        return Faces(title, sources, _as_words(self._values.unit), look=self._native).made()

    def faces(self, memory: CardMemory, at: datetime) -> dict[Face, Filled]:
        """Every size it has at this moment."""
        shows = self._artifact.shows
        sources = at_that_time(self._values, at)
        if isinstance(shows, Countdown):
            sources = {"value": Source([{"value": _NOW[self._german]}], private=False)}
        cells = cells_at(memory, self._native.memory, at)
        own, designed, found = self._own(sources, at), self._designed(), dict[Face, Filled]()
        for size in FACES:
            for template in (designed.get(size), own.get(size)):
                if template is None:
                    continue
                try:
                    found[size] = self.one(size, template, sources, cells)
                except TreeError:  # with these values it doesn't hold any more: hz makes this one
                    continue
                break
        for size in ("small", "medium"):
            if size not in found:
                found[size] = self.one(
                    size, {"is": "text", "words": _as_words(self._artifact.title), "role": "body"}, {}, cells
                )
        return {size: found[size] for size in FACES if size in found}

    def _designed(self) -> dict[Face, object]:
        """The design of each size; the largest one serves an even larger screen."""
        faces: dict[Face, object] = dict(self._native.faces)
        if "large" in faces:
            faces.setdefault("extraLarge", faces["large"])
        return faces

    def one(
        self, size: Face, template: object, sources: Mapping[str, Source], cells: Mapping[str, Remembered]
    ) -> Filled:
        """One finished face with what each of its buttons will show.

        Raises:
            TreeError: If it doesn't hold.
        """
        careful = self._repeats or self._values.foreign or self._values.private
        made = Filler(self._native, sources, cells).face(template, size, private=self._hidden, links=not careful)
        self._draw_pictures(made.face["root"], size)
        for each in walk(_root(made)):
            if each.get("is") == "button":
                expected = self._expected(size, template, sources, cells, made, made.presses[str(each["key"])])
                if expected:
                    each["expect"] = expected
        checked = finished(size, made.face)
        private = made.private or any(each.get("is") == "picture" for each in walk(_root(made)))
        return Filled(checked, made.presses, made.shown, private)

    def _expected(  # noqa: PLR0913, PLR0917 - the face as it is, and one button of it
        self,
        size: Face,
        template: object,
        sources: Mapping[str, Source],
        cells: Mapping[str, Remembered],
        now: Filled,
        press: Press,
    ) -> dict[str, object]:
        """What the parts show after this press, so that a device can show it before hz has answered."""
        if press.do in {"look", "roll"}:
            return {}
        held = cells.get(press.to, self._native.memory[press.to].start)
        after = {**cells, press.to: pressed(press, held, lambda low, _: low)}
        then = Filler(self._native, sources, after).face(template, size)
        return {key: value for key, value in then.shown.items() if key in now.shown and now.shown[key] != value}

    def _draw_pictures(self, root: object, size: Face) -> None:
        """A picture is a file in Files; the device hears an id that says nothing.

        Raises:
            TreeError: If it names none, or there are too many.
        """
        for each in walk(cast("Node", root)) if isinstance(root, dict) else ():
            if each.get("is") != "picture":
                continue
            file = each.pop("file", None)
            if not isinstance(file, str) or not file.strip():
                msg = f"{size}: a picture needs file, its path in Files, and words that say what it shows"
                raise TreeError(msg)
            if not (stamp := self._stamp(file.strip())):
                msg = f"{size}: there is no picture {file.strip()[:60]} in Files, as .jpg, .png or .webp"
                raise TreeError(msg)
            each["private"] = True
            name = f"{self._artifact.artifact_id}:{file.strip()}:{stamp}"
            each["id"] = shown = f"pic-{hashlib.sha256(name.encode()).hexdigest()[:24]}"
            self.pictures[shown] = file.strip()
            if len(self.pictures) > MAX_CARD_PICTURES:
                msg = f"{size}: {MAX_CARD_PICTURES} pictures in one card at most"
                raise TreeError(msg)


def _root(made: Filled) -> Node:
    root = made.face["root"]
    return cast("Node", root) if isinstance(root, dict) else {}


def check_design(
    artifact: Artifact, values: Values, *, repeats: bool, stamp: Callable[[str], str] = lambda _: "0"
) -> None:
    """Hold a new design against its values: every size the Heinzel wrote is finished and can be read.

    Raises:
        TreeError: If one doesn't; the text is for the Heinzel.
    """
    one, native = Composer(artifact, values, repeats=repeats, stamp=stamp), artifact.native
    if native is None:
        return
    sources = at_that_time(values, datetime.now(UTC))
    for size in native.faces:
        made = one.one(size, native.faces[size], sources, {})
        readable(size, made.face)
    known = {
        name for source in sources for name in (source, *(f"{source}.{each}" for each in _columns(sources[source])))
    }
    for paint in native.paint:
        if paint.value not in known | set(native.memory):
            msg = f"paint names {paint.value}, but there are only {', '.join(sorted(known | set(native.memory)))}"
            raise TreeError(msg)


def _columns(source: Source) -> list[str]:
    return list(source.rows[-1]) if source.rows else []


__all__ = [
    "Cards",
    "Composer",
    "DeviceCard",
    "Later",
    "Made",
    "check_design",
    "composed",
    "is_german",
    "looks_german",
]
