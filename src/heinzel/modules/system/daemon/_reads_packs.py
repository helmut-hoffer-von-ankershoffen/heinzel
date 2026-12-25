"""Which hz reads packed receipts, and since when one that does runs on this machine (ADR 0020).

A file of its own, so that the start of the background service need not load the packing.
"""

import contextlib
from collections.abc import Mapping
from pathlib import Path
from typing import Final, cast

from heinzel import __version__

SINCE: Final = "reads-packs.json"
"""When that hz first looked for something to pack, beside the index of the runs."""
FIRST: Final = "0.9.99rc75"
"""The first version that reads packs; the ones before take packed receipts for lost ones."""


def version_in(heartbeat: Mapping[str, object]) -> str | None:
    """The version of the background service that wrote this sign of life, however old it is; None if it says none.

    A tick that launchd or systemd started and that ended again has no such service (`_ticked`).
    """
    supervisor = heartbeat.get("supervisor")
    said = cast("dict[str, object]", supervisor).get("version") if isinstance(supervisor, dict) else None
    return said if isinstance(said, str) and said else None


def _ticked(heartbeat: Mapping[str, object]) -> str | None:
    """The version of the tick that wrote this sign of life; None if it says none, as one started by hand."""
    said = heartbeat.get("version")
    return said if isinstance(said, str) and said else None


def reads_packs(version: str) -> bool:
    """Whether an hz of this version reads packed receipts; one whose version says nothing may not."""
    if version == __version__:
        return True
    from packaging.version import InvalidVersion, Version  # noqa: PLC0415 - only after another version ran here

    try:
        return Version(version) >= Version(FIRST)
    except InvalidVersion:
        return False


def after_older_hz(state: Path, heartbeat: Mapping[str, object]) -> bool:
    """Begin the week anew if an hz that reads no packs was here since: whoever went back once may do so again.

    `state` is the background service's folder in hz's state folder, `heartbeat` the last sign of life there, of a
    service that stays or of a tick.

    Raises:
        OSError: If the note can't be removed.
    """
    version = version_in(heartbeat) or _ticked(heartbeat)
    if version is None or reads_packs(version):
        return False
    (state / SINCE).unlink(missing_ok=True)
    return True


def on_start(state: Path, heartbeat: Mapping[str, object]) -> None:
    """`after_older_hz` as a service or a tick starts, before its own sign of life takes the place of the last one."""
    with contextlib.suppress(OSError):  # a note that can't go must not keep the service from its jobs
        after_older_hz(state, heartbeat)
