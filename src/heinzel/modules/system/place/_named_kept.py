"""The file with the places a person named, and what their devices told of them (ADR 0264).

It lies in hz's state folder, readable by nobody else. Each place is there once, as it is now, with whether the person
is inside. There is no list of where they were: a crossing goes as soon as every rule has seen it, after a week at the
latest. A place that was changed or forgotten stays for one day, for Undo.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import os
import secrets
from collections.abc import Collection, Generator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Final, Literal

from pydantic import AwareDatetime, ConfigDict, Field

from heinzel.services.core._durable_state import load, lock_exclusive
from heinzel.spec._model import BaseModel
from heinzel.spec._named_places import Crossed, NamedPlace
from heinzel.spec._place import CURRENT, Fix

_WHAT: Final = "The list of your places"
UNDO_FOR: Final = timedelta(hours=24)
_FIX_LASTS: Final = timedelta(hours=24)
"""After that nothing is worked out of where a device was (`NOTHING_MORE`)."""
_CROSSING_LASTS: Final = timedelta(days=7)
_DEVICE_LASTS: Final = timedelta(days=30)
_MOST_IDS: Final = 100
_MOST_CROSSINGS: Final = 500

May = Literal["always", "open", "no", "not-precise", "not-asked"]


class _Kept(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Side(_Kept):
    """On which side of one line a device is."""

    inside: bool | None = None
    learned: AwareDatetime | None = None
    """When hz last learned it without a crossing: then nobody came or went, hz only knows it now."""
    since: AwareDatetime | None = None
    """When it crossed the line; none when it only said how it stands."""
    at: AwareDatetime | None = None
    """For when it was told last."""

    def turn(self, *, inside: bool, at: datetime, now: datetime, crossed: bool) -> None:
        """Take one more word of it."""
        if self.inside is not inside:
            self.since = at if crossed else None
            self.learned = self.learned if crossed else now
            self.inside = inside
        self.at = at


class Teller(_Kept):
    """What the app on one device told."""

    screen: str
    credential: str = ""
    """A mark of the pairing it came with, to forget it when that ends; never the credential."""
    zone: str = ""
    may: May = "not-asked"
    portable: bool = False
    heard: AwareDatetime
    touched: AwareDatetime | None = None
    knows: int = 0
    """The last revision of the list that it acted on."""
    fix: Fix | None = None
    """Its newest rounded point: for a day at most, without any named place half an hour."""
    sides: dict[str, Side] = Field(default_factory=dict[str, Side])
    """By the id of the circle."""
    near: dict[str, Side] = Field(default_factory=dict[str, Side])
    """Whether it is at a place, by the id of that: in at the inner circle, out at the outer one."""
    cannot: list[str] = Field(default_factory=list[str])
    holds: list[str] = Field(default_factory=list[str])
    """The points of which it keeps the exact middle, by their ids."""
    ids: list[str] = Field(default_factory=list[str])
    """The crossings it told last, so that none counts twice."""

    def knows_crossing(self, told: str) -> bool:
        """Whether this crossing was told before; from now on it was."""
        if told in self.ids:
            return True
        self.ids = [*self.ids, told][-_MOST_IDS:]
        return False


class KeptPlace(_Kept):
    """One place as it is now, or was until a day ago."""

    place: NamedPlace
    asked: AwareDatetime | None = None
    """When the person said “here”; none for a town, whose exact middle no device may take."""
    known: AwareDatetime | None = None
    """When it was set to where it is; another name or distance changes nothing about it."""
    gone: AwareDatetime | None = None
    """When it was changed or forgotten."""


class Heard(_Kept):
    """A crossing that rules still wait for."""

    place: str
    crossed: Crossed
    heard: AwareDatetime
    device: str = ""
    """Which device told it, by its key: it goes with what else that told."""


class Everything(_Kept):
    """The whole file."""

    places: list[KeptPlace] = Field(default_factory=list[KeptPlace])
    before: list[KeptPlace] = Field(default_factory=list[KeptPlace])
    """What was changed or forgotten in the last day, the newest last."""
    lines: dict[str, list[float]] = Field(default_factory=dict[str, list[float]])
    """The lines that rules need around each place, in kilometres."""
    tasks: dict[str, list[str]] = Field(default_factory=dict[str, list[str]])
    """What the tasks are called that need a place."""
    revision: int = 0
    tellers: dict[str, Teller] = Field(default_factory=dict[str, Teller])
    leads: str = ""
    leads_since: AwareDatetime | None = None
    crossings: list[Heard] = Field(default_factory=list[Heard])
    asked_for: int = 0
    """The revision for which hz last had the devices woken, so that they hear of it."""
    woken: AwareDatetime | None = None
    """When hz last had the devices woken because the one that leads was silent."""

    def one(self, place: str) -> KeptPlace | None:
        """The place with this id."""
        return next((each for each in self.places if each.place.id == place), None)

    def drop_crossings_of(self, devices: Collection[str]) -> None:
        """Forget which lines these devices crossed."""
        self.crossings = [each for each in self.crossings if each.device not in devices]

    def without_old(self, now: datetime) -> "Everything":
        """The same without what is too old to keep."""
        self.before = [each for each in self.before if each.gone is not None and now - each.gone < UNDO_FOR]
        self.crossings = [each for each in self.crossings if now - each.heard < _CROSSING_LASTS][-_MOST_CROSSINGS:]
        self.tellers = {key: each for key, each in self.tellers.items() if now - each.heard < _DEVICE_LASTS}
        for each in self.tellers.values():
            if each.fix is not None and now - each.fix.at > (_FIX_LASTS if self.places else CURRENT):
                each.fix = None
        return self


class NamedFile:
    """The file, written by one process at a time."""

    def __init__(self, state: Path) -> None:
        """Keep it under the state folder `state`."""
        self._path = state / "place" / "places.json"

    def read(self, now: datetime) -> Everything:
        """What stands there. Of a damaged file hz keeps a copy.

        Raises:
            StateUnreadableError: If it is there and can't be read: nothing is written over it then.
        """
        return load(self._path, _WHAT, Everything.model_validate_json, Everything).without_old(now)

    @contextlib.contextmanager
    def held(self, now: datetime) -> Generator[Everything]:
        """What stands there, for one process alone; it is written when it is another one at the end.

        Yields:
            All of it, to be changed in place.

        Raises:
            HeinzelError: If it can't be read, or another process holds it for long.
        """
        self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock = os.open(self._path.with_suffix(".lock"), os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            lock_exclusive(lock, _WHAT)
            before = load(self._path, _WHAT, Everything.model_validate_json, Everything).model_dump_json()
            kept = Everything.model_validate_json(before).without_old(now)
            yield kept
            if (text := kept.model_dump_json()) != before:
                self._write(text)
        finally:
            os.close(lock)

    def _write(self, text: str) -> None:
        new = self._path.with_name(f".{self._path.name}-{secrets.token_hex(4)}.tmp")
        opened = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            with os.fdopen(opened, "w", encoding="utf-8") as file:
                file.write(text)
            new.replace(self._path)
        finally:
            new.unlink(missing_ok=True)

    def is_there(self) -> bool:
        """Whether anything was ever kept."""
        return self._path.exists()


__all__ = ["UNDO_FOR", "Everything", "Heard", "KeptPlace", "May", "NamedFile", "Side", "Teller"]
