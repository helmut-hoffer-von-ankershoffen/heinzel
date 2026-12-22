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
from typing import Protocol

from pydantic import AwareDatetime, BaseModel, TypeAdapter, ValidationError

from heinzel.spec._errors import HeinzelError

FOLDER = "web"
FILENAME = "devices.json"
MAX_STORE_BYTES = 256 * 1024
UNUSED_FOR = timedelta(days=30)
"""A pairing unused this long has ended: its token stops working and what it registered ends with it."""

type StillPaired = Callable[[str, datetime | None], bool]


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


def paired_in(state_dir: Path, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> StillPaired:
    """The question for the store under `state_dir`; it raises when the store can't be read, never guesses."""

    def still(device_id: str, since: datetime | None = None) -> bool:
        return stands(_read(state_dir / FOLDER / FILENAME), device_id, since, clock())

    return still


def recorded_in(state_dir: Path) -> Callable[[str], bool]:
    """Whether the store under `state_dir` still names a device, also one whose pairing ended unused.

    The web head removes such a one with everything it holds and says so once; until then nobody else has to.
    """
    return lambda device_id: any(d.id == device_id for d in _read(state_dir / FOLDER / FILENAME))


def _read(path: Path) -> list[_Record]:
    """The paired devices; none when nothing was ever paired.

    Raises:
        HeinzelError: If the store is damaged, too large or not the person's own file.
    """
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return []
    with os.fdopen(descriptor, "rb") as handle:
        info = os.fstat(handle.fileno())
        data = handle.read(MAX_STORE_BYTES + 1)
    if stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and len(data) <= MAX_STORE_BYTES:
        try:
            return _RECORDS.validate_json(data)
        except ValidationError:
            pass
    msg = "The paired device store is damaged"
    raise HeinzelError(msg)


__all__ = ["UNUSED_FOR", "PairedRecord", "StillPaired", "paired_in", "recorded_in", "stands"]
