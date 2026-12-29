"""What hz keeps of places: the newest one per device, in one private file, and the switches in another (ADR 0251).

The places lie in the cache folder, which no backup, sync or report of hz takes along. The switches lie in the state
folder: a cleaned cache must never switch on what was off. Both are always written over, so no earlier place is left.
"""

import contextlib
import fcntl
import logging
import os
import secrets
from collections.abc import Generator
from datetime import datetime, timedelta
from pathlib import Path
from typing import Final

from pydantic import AwareDatetime, ConfigDict, Field, ValidationError

from heinzel import HeinzelError
from heinzel.modules.system.place._answer import Answer
from heinzel.services.core._durable_state import StateUnreadableError, keep_damaged, read_text, refused_once
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event
from heinzel.spec._model import BaseModel
from heinzel.spec._place import Fix

logger = logging.getLogger(__name__)

_WHAT: Final = "The switches of your places"
_PLACE_LASTS: Final = timedelta(days=7)
_DEVICE_LASTS: Final = timedelta(days=30)
WORKSPACE: Final = "workspace"
"""What stands for the workspace where the others are devices."""
_NOT_SAVED: Final = "The switch could not be saved, so nothing was changed"
_STILL_THERE: Final = (
    "hz could not take the place out of its file, so it may still lie there. It is not used any more; forget it again"
)


class Measured(Fix):
    """A place as a device measured it, with what the map online said of it. No device can say that part itself."""

    answer: Answer | None = None


class Device(BaseModel):
    """What is known of one device."""

    model_config = ConfigDict(extra="ignore")

    screen: str = ""
    zone: str = ""
    credential: str = ""
    """A mark of the pairing it came with, to forget it when that ends; never the credential."""
    seen: AwareDatetime
    used: AwareDatetime | None = None
    """When the person last touched it or wrote on it; a Mac left open at home also measures."""
    guest: bool = False
    """Its person said that this workspace is another one's: jobs and alerts don't use it unless they switch it on."""
    word: str = ""
    """Why it gives no place, as it said itself."""
    fix: Measured | None = None


class Known(BaseModel):
    """The file with the places."""

    model_config = ConfigDict(extra="ignore")

    devices: dict[str, Device] = Field(default_factory=dict[str, Device])
    workspace: Measured | None = None
    workspace_from: str = ""
    """The device whose app says where the workspace is: that person's switch counts for this place too."""

    def measured(self, fix: Fix) -> Measured:
        """The place to keep, with an answer hz has for it already: the newest place of another device may lie there."""
        places = [self.workspace, *(device.fix for device in self.devices.values())]
        answers = (place.answer for place in places if place is not None and place.answer is not None)
        answer = next((each for each in answers if each.holds_at(fix.point)), None)
        return Measured.model_validate(fix.model_dump(exclude={"answer"}) | {"answer": answer})

    def answered(self, answer: Answer) -> None:
        """Keep an answer with each place it is about. It goes when they go; a place that has gone gets none."""
        about = {"answer": answer}
        if self.workspace is not None and answer.holds_at(self.workspace.point):
            self.workspace = self.workspace.model_copy(update=about)
        for device in self.devices.values():
            if device.fix is not None and answer.holds_at(device.fix.point):
                device.fix = device.fix.model_copy(update=about)


class Switches(BaseModel):
    """The file with the switches; what isn't in it is as it was at first."""

    model_config = ConfigDict(extra="ignore")

    know: dict[str, bool] = Field(default_factory=dict[str, bool])
    jobs: dict[str, bool] = Field(default_factory=dict[str, bool])
    forgotten: dict[str, bool] = Field(default_factory=dict[str, bool])
    """What the person had forgotten: it stays away until they press “Use where I am” again."""
    guests: set[str] = Field(default_factory=set[str])
    """The devices whose person said that this workspace is another one's, also once the cache is cleaned."""
    workspace_from: str = ""
    """The device whose app said where the workspace is when that was forgotten: a press there brings it back."""
    tell_others: bool = True
    lost: bool = False
    """The file was there and could not be read: nobody knows what was off, so all counts as off until it is set."""

    def knows(self, key: str) -> bool:
        """Whether hz may know where this device is."""
        return self.know.get(key, not self.lost)

    def waits(self, key: str) -> bool:
        """Whether it was forgotten, and nobody has pressed “Use where I am” since."""
        return self.forgotten.get(key, self.lost and key == WORKSPACE)

    def wants(self, key: str) -> bool:
        """Whether hz takes and tells the place of this device."""
        return self.knows(key) and not self.waits(key)

    def wants_workspace(self, said_by: str) -> bool:
        """Whether hz takes and tells where the workspace is, as the app on the device `said_by` says it."""
        return self.wants(said_by) and not self.waits(WORKSPACE)

    def works(self, key: str, *, at_first: bool) -> bool:
        """Whether jobs and alerts use this device."""
        return self.jobs.get(key, at_first and not self.lost)


class PlaceFiles:
    """Both files. Places that can't be read or written are lost and end no answer; a switch is never lost quietly."""

    def __init__(self, cache: Path, state: Path) -> None:
        """Keep the places under `cache` and the switches under `state`."""
        self._places, self._switches = cache / "place" / "now.json", state / "place" / "switches.json"

    def known(self, now: datetime) -> Known:
        """The places, without what is too old to keep."""
        try:
            known = Known.model_validate_json(self._places.read_bytes())
        except (OSError, ValidationError):
            return Known()  # none yet, or damaged: each device says it again
        for key, device in list(known.devices.items()):
            if now - max(device.seen, device.used or device.seen) >= _DEVICE_LASTS:
                del known.devices[key]
            elif device.fix is not None and now - device.fix.at >= _PLACE_LASTS:
                device.fix = None
        return known

    def switches(self) -> Switches:
        """The switches as they are now; all of them off while their file can't be read."""
        try:
            return self._read_switches()
        except StateUnreadableError as exc:
            refused_once(exc, self._switches)
            return _all_off()

    def _read_switches(self) -> Switches:
        text = read_text(self._switches, _WHAT)
        if text is None:
            return Switches()
        try:
            return Switches.model_validate_json(text)
        except ValidationError:
            keep_damaged(self._switches, _WHAT)
            return _all_off()

    @contextlib.contextmanager
    def change(self, now: datetime, *, forgets: bool = False) -> Generator[Known]:
        """Change the places while nobody else does.

        `forgets`: the person had something forgotten, so they must hear when it is not.

        Yields:
            The places; what they are at the end is kept.

        Raises:
            HeinzelError: If a place that `forgets` should take away may still be in the file.
        """
        with alone(self._places, _STILL_THERE if forgets else ""):
            known = self.known(now)
            yield known
            try:
                write(self._places, known)
            except OSError as exc:  # a full or closed disk loses the place and no more
                log_event(logger, "place.keep", level=logging.WARNING, outcome="error", error=broke(exc))
                if forgets:
                    raise HeinzelError(_STILL_THERE) from exc

    @contextlib.contextmanager
    def switch(self) -> Generator[Switches]:
        """Change the switches while nobody else does.

        Yields:
            The switches; what they are at the end is kept.

        Raises:
            HeinzelError: If they can't be read or saved: a switch that only seems off would tell a place.
        """
        with alone(self._switches, _NOT_SAVED):
            switches = self._read_switches()
            yield switches
            try:
                write(self._switches, switches)
            except OSError as exc:
                raise HeinzelError(_NOT_SAVED) from exc


@contextlib.contextmanager
def alone(file: Path, needed: str = "") -> Generator[None]:
    """Hold the file's lock. `needed`: what the person hears when there is none; empty where it goes on without.

    Raises:
        HeinzelError: With the words `needed`, if there is no lock.
    """
    descriptor = None
    try:
        file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor = os.open(file.with_suffix(".lock"), os.O_RDWR | os.O_CREAT, 0o600)
        fcntl.flock(descriptor, fcntl.LOCK_EX)  # held for one small write
    except OSError as exc:
        if needed:  # a switch written without the lock could take another one back
            raise HeinzelError(needed) from exc
        log_event(logger, "place.lock", level=logging.WARNING, outcome="error", error=broke(exc))
    try:
        yield
    finally:
        if descriptor is not None:
            os.close(descriptor)


def _all_off() -> Switches:
    return Switches(tell_others=False, lost=True)


def write(file: Path, said: BaseModel) -> None:
    temporary = file.with_name(f".{file.name}-{secrets.token_hex(4)}.tmp")
    descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as target:
            target.write(said.model_dump_json(exclude_defaults=True))
        temporary.replace(file)
    finally:
        temporary.unlink(missing_ok=True)
