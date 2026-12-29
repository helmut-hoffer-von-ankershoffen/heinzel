"""Whether a paired device still stands, for any process: the web head, the daemon, a command (ADR 0046, 0176).

`heinzel.modules.system.client.Devices` owns the store, `state_dir/web/devices.json`, and is its only writer. What a
paired device registered elsewhere, such as its pushes, has to end with it in whichever process looks, so the question
can be asked here, from the same file and by the same rule.
"""

import os
import stat
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal, Protocol

from pydantic import AwareDatetime, TypeAdapter, ValidationError

from heinzel.spec._errors import HeinzelError
from heinzel.spec._model import BaseModel

FOLDER = "web"
FILENAME = "devices.json"
MAX_STORE_BYTES = 256 * 1024
UNUSED_FOR = timedelta(days=30)
"""A pairing unused this long has ended: its token stops working and what it registered ends with it."""

UNREADABLE = "Heinzel can't read its list of paired devices right now. Nothing was changed; try again in a moment."
"""What every head answers then, with 503: "not paired" would make an app forget a key that still works."""

type StillPaired = Callable[[str, datetime | None], bool]
type Standing = Literal["paired", "unused", "gone"]
"""`unused`: its pairing ended by itself after `UNUSED_FOR` and nobody removed it. `gone`: a person removed it."""


class DevicesUnavailableError(HeinzelError):
    """The list of paired devices can't be read or saved now, so nobody can say who is paired. Never taken as a no."""


class PairedRecord(Protocol):
    """What the rule reads of a paired device."""

    @property
    def id(self) -> str: ...

    @property
    def created(self) -> datetime: ...

    @property
    def last_used(self) -> datetime: ...


class _Record(BaseModel):
    id: str
    created: AwareDatetime
    last_used: AwareDatetime


_RECORDS = TypeAdapter(list[_Record])


def stands(devices: Iterable[PairedRecord], device_id: str, since: datetime | None, now: datetime) -> bool:
    """Whether `device_id` is among `devices`, was paired by `since` and was used within `UNUSED_FOR`."""
    return any(
        d.id == device_id and (since is None or d.created <= since) and now - d.last_used <= UNUSED_FOR for d in devices
    )


def standing(devices: Iterable[PairedRecord], device_id: str, now: datetime) -> Standing:
    """What became of `device_id`. Its record outlives an unused pairing until what hangs on it was told apart."""
    found = next((d for d in devices if d.id == device_id), None)
    if found is None:
        return "gone"
    return "paired" if now - found.last_used <= UNUSED_FOR else "unused"


def paired_in(state_dir: Path, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> StillPaired:
    """The question for the store under `state_dir`; it raises when the store can't be read, never guesses."""

    def still(device_id: str, since: datetime | None = None) -> bool:
        return stands(_read(state_dir / FOLDER / FILENAME), device_id, since, clock())

    return still


def recorded_in(state_dir: Path) -> Callable[[str], bool]:
    """Whether the store under `state_dir` still names a device, also one whose pairing ended unused.

    So a device it does not name was removed by a person: the web head unties what hangs on an unused one first.
    """
    return lambda device_id: any(d.id == device_id for d in _read(state_dir / FOLDER / FILENAME))


def last_used_in(state_dir: Path) -> Callable[[str], datetime | None]:
    """When a device paired in the store under `state_dir` was last used, to the hour; None: it isn't paired."""
    return lambda device_id: next(
        (d.last_used for d in _read(state_dir / FOLDER / FILENAME) if d.id == device_id), None
    )


def _read(path: Path) -> list[_Record]:
    """The paired devices; none when nothing was ever paired.

    Raises:
        DevicesUnavailableError: If the store can't be read, is damaged, too large or not the person's own file.
    """
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
        with os.fdopen(descriptor, "rb") as handle:
            info = os.fstat(handle.fileno())
            data = handle.read(MAX_STORE_BYTES + 1)
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise DevicesUnavailableError(UNREADABLE) from exc
    if stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and len(data) <= MAX_STORE_BYTES:
        try:
            return _RECORDS.validate_json(data)
        except ValidationError:
            pass
    msg = "The paired device store is damaged"
    raise DevicesUnavailableError(msg)


__all__ = [
    "UNREADABLE",
    "UNUSED_FOR",
    "DevicesUnavailableError",
    "PairedRecord",
    "Standing",
    "StillPaired",
    "last_used_in",
    "paired_in",
    "recorded_in",
    "standing",
    "stands",
]
