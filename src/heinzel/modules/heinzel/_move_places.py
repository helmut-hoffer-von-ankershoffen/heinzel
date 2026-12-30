"""The places its triggers use go with a Heinzel to another workspace of its person (ADR 0267).

They are no part of its things and lie in no file on the way. The old home hands them over at a door of their own, once
the new home has said that the Heinzel lives there, and only to an hz that said it takes places. So a move that comes
to nothing leaves no point behind, and an older hz never hears of them. The move is over by then.

What the new home answers says nothing of the places it has: they are its person's, and the door could be asked by
somebody who guesses. So the answer is given once for each move and kept, and what differs is told only over there.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._rule_known",
    "heinzel.modules.heinzel._rule_models",
    "heinzel.modules.heinzel._rules",
]

import contextlib
import os
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import TYPE_CHECKING, Annotated, Final

from pydantic import ConfigDict, Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._between_models import Wire
from heinzel.modules.heinzel._move_models import MoveId
from heinzel.modules.heinzel._rule_known import by_id
from heinzel.modules.heinzel._rule_models import HERE, WORKSPACE
from heinzel.modules.heinzel._rules import ruled
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.services.core import _jobs_changed
from heinzel.services.core._durable_state import load, read_text
from heinzel.services.core._private_control import private_directory
from heinzel.spec._moved_places import MovedPlaces
from heinzel.spec._named_places import MOST_NAME, NamedPlace

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._move_store import Leaves
    from heinzel.modules.heinzel._session_crud import SessionCrud

OFFERS_FOR: Final = 86_400.0
"""How long the sender may offer the places of a move, in seconds."""
TOLD_FOR: Final = 7 * OFFERS_FOR
"""So many seconds the old home names what did not go along: it never hears when that is named there."""
_OPENED: Final[dict[tuple[Path, int], float]] = {}
"""Monotonic start times in the process that saw the move finish. A fork cannot inherit permission."""
DOOR: Final = "places"
POINTS: Final = "points"
"""What a workspace says that takes places with where they are."""
NAMES: Final = "names"
"""What one says whose person has “Places you name” off: it hears only what they are called."""
MOST_MOVED: Final = 10
"""So many places come along by one move. A person can name 50, and one Heinzel must not fill the list there."""
SWITCH: Final = "“Places you name”"
_MOST: Final = 100
"""Places in one request."""
_TOLD: Final = "told"
_WAITS: Final = "waits"
_EXPIRED: Final = "expired"
_OFFERED: Final = "offered"
_RETRY: Final = "retry"
_CAME: Final = "places"
_SAID: Final = "What a move said of your places"
UNKNOWN: Final = "The places its tasks need could not go along: set these tasks anew there"

type PlaceId = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,40}$")]
type PlaceName = Annotated[str, Field(min_length=1, max_length=MOST_NAME)]


class CarriedPlace(Wire):
    """A place as hz keeps it: its point has two decimals. Neither a log nor an error ever shows that."""

    model_config = ConfigDict(hide_input_in_errors=True)

    id: PlaceId
    name: PlaceName
    latitude: Annotated[float, Field(ge=-90, le=90, repr=False)]
    longitude: Annotated[float, Field(ge=-180, le=180, repr=False)]
    km: Annotated[float, Field(ge=0.1, le=100)]
    zone: Annotated[str, Field(max_length=60)] = ""
    where: Annotated[str, Field(max_length=200)] = ""
    rough: bool = False
    point: Annotated[str, Field(max_length=40)] = ""


class PlacesAsk(Wire):
    """Take the places its triggers use. With neither places nor names, only confirm that it is active."""

    model_config = ConfigDict(hide_input_in_errors=True)

    move: MoveId
    heinzel: SessionId
    places: Annotated[list[CarriedPlace], Field(max_length=_MOST)] = Field(default_factory=list[CarriedPlace])
    names: Annotated[dict[PlaceId, PlaceName], Field(max_length=_MOST)] = Field(default_factory=dict[str, str])
    """What those are called that stay behind, by their ids."""

    def without_points(self) -> "PlacesAsk":
        """The same, but only with what the places are called."""
        names = {each.id: each.name for each in self.places}
        return self.model_copy(update={"places": [], "names": self.names | names})


class PlacesWord(Wire):
    """What becomes of them, once for a move. It is the same whatever places are there already."""

    taken: Annotated[list[PlaceId], Field(max_length=_MOST)] = Field(default_factory=list[str])
    """These have come. Whether each could be named there, as the list may be full, only its person hears."""
    points: bool = True
    """Whether “Places you name” was on there, as every greeting says, too."""
    unused: Annotated[list[PlaceId], Field(max_length=_MOST)] = Field(default_factory=list[str])
    """Its triggers there don't ask for these any more, so nothing of them is missing."""
    active: bool | None = None
    """True only on confirmation of an active Heinzel, False while retired. Silence confirms nothing."""
    lives: bool = True
    """Whether the Heinzel still lives there by that move."""
    by_name: bool = False
    """For the others they go by the place of the same name, as soon as there is one."""


class _Came(PlacesWord):
    """The answer as it is kept, with what only the person here may know."""

    elsewhere: list[str] = Field(default_factory=list[str])
    """Those that were here before, at another point."""


class NotNowError(HeinzelError):
    """The other workspace can't take them at this moment, and may be asked again."""


type Hand = Callable[[PlacesAsk], PlacesWord | None]
"""Hands places over; None when the other side takes none."""


def used(crud: "SessionCrud", heinzel: str) -> set[str]:
    """The ids of the places that the triggers of this Heinzel ask for, also of a task that is paused.

    Raises:
        HeinzelError: If its record can't be read.
    """
    now = datetime.now(UTC)
    tasks = [each for each in ruled(crud, heinzel, now) if each.own is None or not each.own.over(now)]
    return {str(one.at) for each in tasks for one in each.rule.comparisons} - {str(None), HERE, WORKSPACE}


def _service(kernel: "Kernel") -> MovedPlaces | None:
    return kernel.resolve(MovedPlaces) if kernel.provides(MovedPlaces) else None


def takes(kernel: "Kernel") -> bool:
    """Whether this workspace takes places, as its person has it set now."""
    return (its := _service(kernel)) is not None and its.can()


@dataclass(frozen=True, slots=True)
class _Needs:
    """What the triggers of one that left ask for, by the ids they know."""

    go: dict[str, NamedPlace]
    """The places that can go with their points."""
    names: dict[str, str]
    """What all of them are called.

    Of an id that came along and means another place here only the name is in this: where that one is, is no business of
    the workspace it goes to.
    """


def _needs(kernel: "Kernel", crud: "SessionCrud", heinzel: str) -> _Needs:
    wanted, service = used(crud, heinzel), _service(kernel)
    noted = service.names(heinzel) if service is not None else {}
    go = {at: each for at, each in by_id(kernel, heinzel).items() if at in wanted and each.id == at}
    names = {at: name for at, name in noted.items() if at in wanted and at not in go}
    return _Needs(go, {at: each.name for at, each in go.items()} | names)


def stayed(kernel: "Kernel", crud: "SessionCrud", one: "Leaves") -> str:
    """What its person should know when none of them goes; empty when it needs none.

    Raises:
        HeinzelError: If the places or the record can't be read now.
    """
    if not (missing := _names(_needs(kernel, crud, one.heinzel).names.values())):
        return ""
    if not takes(kernel):
        return f"{SWITCH} was off here, so {missing} did not go along. {_anew(one.home)}"
    return f"{missing} did not go along. {_anew(one.home)}"


def too_old(kernel: "Kernel", crud: "SessionCrud", one: "Leaves") -> str:
    """The same while its hz can't take them and may still learn it.

    Raises:
        HeinzelError: If the places or the record can't be read now.
    """
    if not (missing := _names(_needs(kernel, crud, one.heinzel).names.values())):
        return ""
    return (
        f"{missing} did not go along yet, for {one.home} needs a newer hz for that. Get it there within a day, "
        "or set its tasks that need this anew"
    )


def hand_over(kernel: "Kernel", crud: "SessionCrud", one: "Leaves", hand: Hand, *, points: bool, back: bool) -> str:  # noqa: PLR0913 - who, how, and what the other side may hear
    """Give its new home the places its triggers use; what its person should know of that, empty when all is well.

    The caller has just made sure that they may go. `points`: it takes them with where they are; `back`: the Heinzel
    goes back to where it came from, so the ids it brought from there need no word.

    Raises:
        NotThereError: If it does not answer; it is asked again.
        NotNowError: If it can't take them now; the same.
        HeinzelError: If the places or the record can't be read now.
    """
    needs = _needs(kernel, crud, one.heinzel)
    if not needs.names:
        return ""
    first = [*needs.go][:MOST_MOVED]
    others = [(at, name[:MOST_NAME]) for at, name in needs.names.items() if at not in first]
    asked = PlacesAsk(
        move=one.move,
        heinzel=one.heinzel,
        places=[_carried(at, needs.go[at]) for at in first],
        names=dict(others[: _MOST - MOST_MOVED]),
    )
    word = hand(asked if points else asked.without_points())
    if word is not None and word.active is False:
        msg = "The Heinzel is retired"
        raise NotNowError(msg)
    if word is not None and not word.lives:
        return ""  # it went on from there
    quiet = {*word.taken, *word.unused} if word is not None else set[str]()
    if back and word is not None and word.by_name:
        quiet |= needs.names.keys() - needs.go.keys()
    if not (missing := _names(name for at, name in needs.names.items() if at not in quiet)):
        return ""
    if word is None or not word.by_name:
        return f"{missing} did not go along. {_anew(one.home)}"
    if not word.points:
        return (
            f"{SWITCH} was off on {one.home}, so {missing} did not go along. Switch it on there first, then name there "
            "what is missing: its tasks go by a place of that name"
        )
    return f"{missing} did not go along. Its tasks go by a place of that name on {one.home}: name there what is missing"


def _anew(there: str) -> str:
    return f"Set its tasks that need this anew on {there}"


def _carried(at: str, place: NamedPlace) -> CarriedPlace:
    return CarriedPlace(
        id=at,
        name=place.name[:MOST_NAME],
        latitude=round(place.latitude, 2),
        longitude=round(place.longitude, 2),
        km=place.km,
        zone=place.zone[:60],
        where=place.where[:200],
        rough=place.rough,
        point=place.point[:40],
    )


def _names(names: Iterable[str]) -> str:
    those = [f"“{name}”" for name in dict.fromkeys(names)]
    return " and ".join(filter(None, (", ".join(those[:-1]), *those[-1:])))


class PlacesCame:
    """The new home: takes the places of a move, once, and says what its person should know of them.

    The answer is kept beside the move and repeated as it is. So nobody finds out by asking again what is here, and a
    place that was forgotten since stays so.
    """

    def __init__(self, kernel: "Kernel", folder: Path) -> None:
        """`folder`: where the moves are kept."""
        self._kernel, self._folder = kernel, folder

    def _kept(self, move: str) -> _Came | None:
        def parse(text: str) -> _Came | None:
            return _Came.model_validate_json(text)

        return load(self._folder / f"{move}.{_CAME}", "What a move brought of your places", parse, lambda: None)

    def take(self, crud: "SessionCrud", asked: PlacesAsk) -> PlacesWord:
        """Name those here that the triggers of this Heinzel use and that are missing.

        The caller has checked that it came by this move and lives here, and lets nobody else do this meanwhile.

        Raises:
            HeinzelError: If they can't be written now.
        """
        if (service := _service(self._kernel)) is None:
            return PlacesWord()
        if (kept := self._kept(asked.move)) is None:
            wanted = used(crud, asked.heinzel)
            those = [each for each in asked.places if each.id in wanted]
            names = {at: name for at, name in asked.names.items() if at in wanted}
            names |= {each.id: each.name for each in those[MOST_MOVED:]}
            coming = [NamedPlace.model_validate(each.model_dump()) for each in those[:MOST_MOVED]]
            came = service.take(asked.heinzel, coming, names, wanted)
            unused = {*asked.names, *(each.id for each in asked.places)} - wanted
            kept = _Came(
                taken=sorted(came.taken),
                points=came.points,
                unused=sorted(unused)[:_MOST],
                by_name=True,
                elsewhere=sorted(came.elsewhere),
            )
            _write(self._folder / f"{asked.move}.{_CAME}", kept.model_dump_json())
            _jobs_changed.tell(self._kernel.settings.state_dir)  # its triggers are looked at, and devices hear of them
        return PlacesWord(taken=kept.taken, points=kept.points, unused=kept.unused, by_name=kept.by_name)

    def says(self, crud: "SessionCrud", heinzel: str, move: str, here: str) -> str:
        """What the person should know now: it ends when it is no longer so.

        `move`: the last one that brought it, when that is not long ago; `here`: what this workspace is called.
        """
        try:
            if (service := _service(self._kernel)) is None or not (names := service.names(heinzel)):
                return ""
            wanted, known = used(crud, heinzel), by_id(self._kernel, heinzel)
            kept = self._kept(move) if move else None
            on, full = service.can(), service.full()
        except (HeinzelError, OSError):
            return ""  # its tasks say what they miss
        said = list[str]()
        if missing := _names(name for at, name in names.items() if at in wanted and at not in known):
            first = f"switch on {SWITCH} in Settings first, then " if not on else ""
            first += "forget another place, for the list is full, and " if full else ""
            said.append(
                f"Its tasks ask for {missing}, which {here} doesn't know: {first}name it here, and they go by it"
            )
        if not on:
            if waits := _names(name for at, name in names.items() if at in wanted and at in known):
                said.append(f"Its tasks ask for {waits}: they wait until you switch on {SWITCH} in Settings")
            return ". ".join(said)
        there = kept.elsewhere if kept is not None else []
        if own := _names(name for at, name in names.items() if at in wanted and at in known and at in there):
            said.append(f"{here} had {own} already, at another point: its tasks go by what {here} has")
        return ". ".join(said)


def _present(path: Path) -> bool:
    """Only confirmed absence lets the sender proceed. Path.exists also hides I/O errors."""
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def _recent(saved: str, window: tuple[float, float] | None) -> bool:
    try:
        return window is not None and window[0] <= float(saved) <= window[1]
    except ValueError:
        return False


class PlacesTold:
    """The old home: what the person should know of the places of a move, and that these were handed over.

    It names places, so only the person hears it. `_move_forget` removes it with all that a move left.
    """

    def __init__(self, folder: Path) -> None:
        """`folder`: where the moves are kept."""
        self._folder = folder
        self._marked = set[str]()
        self._active = set[str]()
        self._first = set[str]()

    def _file(self, move: str) -> Path:
        return self._folder / f"{move}.{_TOLD}"

    def done(self, move: str) -> bool:
        """Whether its places were handed over, or it is settled that they don't go."""
        return _present(self._file(move))

    def departed(self, move: str) -> None:
        """Only the transition to gone gives a move its first attempt, while its lock is still held."""
        _OPENED[self._file(move), os.getpid()] = monotonic()
        try:
            _write(self._folder / f"{move}.{_RETRY}", "first")
        except (HeinzelError, OSError):
            self._first.add(move)  # only this sender knows it just moved

    def retry(self, move: str, steady: float) -> None:
        """A signed 'not now' in the first minute allows one immediate retry in the same process."""
        _write(self._folder / f"{move}.{_RETRY}", str(steady))

    def begin(self, move: str, window: tuple[float, float] | None) -> bool:
        """A file alone cannot prove the offer survived a read-only disk and a clock correction."""
        key = self._file(move), os.getpid()
        started = _OPENED.get(key)
        if started is None or not 0 <= monotonic() - started < OFFERS_FOR:
            _OPENED.pop(key, None)
            return False
        retry = self._folder / f"{move}.{_RETRY}"
        if move in self._active:
            retry.unlink(missing_ok=True)
            return True
        if move not in self._first:
            saved = read_text(retry, _SAID)
            if saved is None:
                return False
            retry.unlink()
            if saved == "first":
                self._first.add(move)
            elif not _recent(saved, window):
                return False
        if move in self._first:
            try:
                (self._folder / f"{move}.{_OFFERED}").touch(mode=0o600, exist_ok=False)
            except FileExistsError:
                return False
            self._first.remove(move)
        self._active.add(move)
        return True

    def expired(self, move: str) -> bool:
        """Only a missing mark leaves the offer open, even when the clock goes back."""
        return move in self._marked or _present(self._folder / f"{move}.{_EXPIRED}")

    def expire(self, move: str) -> None:
        """Close the offer for good. Its answer to the person may still wait for a restoration."""
        _OPENED.pop((self._file(move), os.getpid()), None)
        if move in self._marked:
            return
        retry = self._folder / f"{move}.{_RETRY}"
        expired = self._folder / f"{move}.{_EXPIRED}"
        try:
            retry.unlink(missing_ok=True)
        except OSError:
            # Even a full disk may let us rename the existing file without allocating another.
            with contextlib.suppress(OSError):
                retry.replace(expired)
        with contextlib.suppress(FileExistsError):  # another visit saw the end of the day too
            expired.touch(mode=0o600, exist_ok=False)
        self._marked.add(move)

    def keep(self, move: str, says: str) -> None:
        """They were; `says` is empty when all is well."""
        _OPENED.pop((self._file(move), os.getpid()), None)
        _write(self._file(move), says)
        self._waits(move).unlink(missing_ok=True)

    def _waits(self, move: str) -> Path:
        return self._folder / f"{move}.{_WAITS}"

    def wait(self, move: str, says: str) -> None:
        """They were not, and may still be: `says` is what the person can do until then."""
        if says != (read_text(self._waits(move), _SAID) or ""):
            _write(self._waits(move), says)

    def of(self, move: str) -> str:
        """What was kept; empty when nothing was, or it can't be read now."""
        try:
            file = self._file(move) if self.done(move) else self._waits(move)
            return read_text(file, _SAID) or ""
        except HeinzelError:
            return ""


def _write(path: Path, text: str) -> None:
    """Whole or not at all; the caller lets nobody else write it meanwhile."""
    private_directory(path.parent)
    new = path.with_name(f"{path.name}.new")
    opened = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(opened, "w", encoding="utf-8") as file:
        file.write(text)
    new.replace(path)


def forget(kernel: "Kernel", heinzel: str) -> None:
    """Take away what this Heinzel called the places it brought along; the places stay.

    Raises:
        HeinzelError: If that can't be written now.
    """
    if (service := _service(kernel)) is not None:
        service.left(heinzel)


__all__ = [
    "DOOR",
    "MOST_MOVED",
    "NAMES",
    "OFFERS_FOR",
    "POINTS",
    "TOLD_FOR",
    "UNKNOWN",
    "CarriedPlace",
    "Hand",
    "NotNowError",
    "PlacesAsk",
    "PlacesCame",
    "PlacesTold",
    "PlacesWord",
    "forget",
    "hand_over",
    "stayed",
    "takes",
    "too_old",
    "used",
]
