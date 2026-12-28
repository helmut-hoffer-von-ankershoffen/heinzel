"""What ran beside a command, or came into the shared folders meanwhile, counts for what it prints (ADR 0224).

What may hold a stranger's words is closed to a clean command, but only what was there when it began. So its mark
goes up as soon as something marked runs at the same time, whichever of the two began first and whosever Heinzels they
are, and when a marked file or note has come since. It never goes down again, and what it printed moves to where the
others with that mark lie.

Each of these is called while nothing else can start (`alone`).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
    "heinzel.modules.heinzel._command_kept",
    "heinzel.modules.heinzel._space_record",
]

import contextlib
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final, NamedTuple

from heinzel import HeinzelError
from heinzel.modules.heinzel import _command_store as store
from heinzel.modules.heinzel._command_kept import printed_in
from heinzel.modules.heinzel._command_models import ABOUT, Command
from heinzel.modules.heinzel._space_record import STRANGER, Whose

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator, Sequence

    from heinzel.modules.heinzel._space_record import Change

_NOTES: Final = "closed-notes.json"
"""The notes that were closed to it when it began."""
_NOTED: Final = "noted.json"
"""That hz has looked what it changed, and the numbers of these changes."""


class Mark(NamedTuple):
    """Whose words a command may hear."""

    outside: int = 0
    """0, `GIVEN` or `STRANGER`."""
    read: bool = False
    """Whether private data its person's yes is about may be in it."""
    private: bool = False
    """Whether anything may be in it that must not go out: then no command with the network runs beside it."""

    def beside(self, other: "Mark") -> "Mark":
        """The mark of one that runs at the same time as `other`."""
        return Mark(max(self.outside, other.outside), self.read or other.read, self.private or other.private)


def whose(about: Command) -> Whose:
    """The command a change came from."""
    return Whose(about.session, about.id, about.name)


def mark_of(about: Command) -> Mark:
    """The mark a command has now."""
    return Mark(about.outside, about.read, about.private)


def beside_all(mark: Mark, going: "Iterable[Command]") -> Mark:
    """The mark of one that runs at the same time as all of these."""
    for each in going:
        mark = mark.beside(mark_of(each))
    return mark


def raised(root: Path, about: Command, other: Mark) -> Command:
    """Give a command also the mark of what it met; as it is written down now."""
    folder = root / about.session
    now = newest(root, about)
    mark = mark_of(now).beside(other)
    if mark == mark_of(now) and not now.lost:
        return now
    new = now.model_copy(update=mark._asdict())
    if not (folder / new.id).is_dir():
        return new  # its chat was deleted meanwhile; nothing of it comes back
    old = printed_in(folder, now)
    place = folder / f"printed-{new.outside}" / old.name
    if old != place and old.exists():
        place.parent.mkdir(mode=0o700, exist_ok=True)
        old.replace(place)  # its keeper writes on in the same file
    if not now.lost:
        store.put(folder / new.id / ABOUT, new.model_dump_json())
    return new


def write_down(place: Path, about: Command) -> None:
    """Write down what a command is before it starts, in its folder; one that can't be read back never starts.

    Raises:
        HeinzelError: If it can't.
    """
    try:
        store.put(place / ABOUT, about.model_dump_json())
        if about_in(place) == about:
            return
        why = "it could not be read back"
    except (HeinzelError, OSError) as exc:
        why = str(exc)
    shutil.rmtree(place, ignore_errors=True)
    msg = f"hz can't write down what this command is, so it was not started: {why}"
    raise HeinzelError(msg)


def about_in(place: Path) -> Command | None:
    """What is written down of the command of this folder; None when nothing is, for then it has not started.

    One that can't be read is not left out: it may run, so it counts as one with the network and a stranger's words
    that has seen private data. Else it would run beside what must never meet it.
    """
    try:
        return Command.model_validate_json(store.get(place / ABOUT))
    except (HeinzelError, OSError, ValueError):
        try:
            began = (place / ABOUT).lstat().st_mtime
        except FileNotFoundError:
            return None
        except OSError:
            began = 0.0
    return Command.model_construct(
        id=place.name,
        session=place.parent.name,
        name="a command hz can't read any more",
        command="",
        folder="",
        started=datetime.fromtimestamp(began, UTC),
        minutes=0,
        network=True,
        outside=STRANGER,
        private=True,
        read=True,
        lost=True,
    )


def newest(root: Path, about: Command) -> Command:
    """What is written down of a command now; what is known already when that is gone."""
    return about_in(root / about.session / about.id) or about


def unnoted(root: Path) -> "Iterator[Command]":
    """All that run, or have ended without hz having looked what they changed.

    Yields:
        What is written down of each. One that isn't written down yet hasn't started.
    """
    for place in root.glob("*/c-*"):
        if not is_noted(place) and (about := about_in(place)) is not None:
            yield about


def keep_closed(place: Path, notes: "Iterable[Path]") -> None:
    """Remember which notes are closed to the command of this folder."""
    store.put(place / _NOTES, json.dumps(sorted(map(str, notes))))


def came_since(place: Path, notes: "Iterable[Path]") -> bool:
    """Whether one of these closed notes was not closed yet when the command began; it may have read it then."""
    try:
        return not {str(each) for each in notes} <= set(json.loads(store.get(place / _NOTES)))
    except (HeinzelError, OSError, ValueError, TypeError):
        return True


def is_noted(place: Path) -> bool:
    """Whether hz has looked already what the command of this folder changed."""
    return (place / _NOTED).exists()


def noted(place: Path) -> set[tuple[int, int]] | None:
    """What it changed, as (which record, number of the change); None when nobody has looked."""
    try:
        return {(int(which), int(number)) for which, number in json.loads(store.get(place / _NOTED))}
    except (HeinzelError, OSError, ValueError, TypeError):
        return None


def note_down(place: Path, changes: "Sequence[Sequence[Change]]") -> None:
    """Remember what it changed, for each record, so that whoever asks later hears the same."""
    said = [(which, each.number) for which, found in enumerate(changes) for each in found]
    with contextlib.suppress(HeinzelError, OSError):  # its chat may be deleted by now
        store.put(place / _NOTED, json.dumps(said))


__all__ = [
    "Mark",
    "about_in",
    "beside_all",
    "came_since",
    "is_noted",
    "keep_closed",
    "mark_of",
    "newest",
    "note_down",
    "noted",
    "raised",
    "unnoted",
    "whose",
    "write_down",
]
