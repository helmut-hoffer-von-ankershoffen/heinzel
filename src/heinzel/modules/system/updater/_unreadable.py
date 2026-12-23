"""Plugins whose GitHub repository can't be read, and the ones installed from their own files instead.

A repository that was public when a plugin was added can later be private, renamed or deleted. Whether it can be read
is asked by the plugin module's probe (`plugin._probe`). A plugin that is skipped or kept is repacked from its installed
files (`_repack`) and the receipt names that wheel, so nothing that installs the tool needs its repository: not an
update, not adding or removing another plugin. That receipt line is the whole record: the wheel (and the install made
from it) says where the plugin came from. A skip and a keep differ by one marker file only; a skip ends by itself once
the repository can be read.
"""

__lazy_modules__ = ["heinzel.modules.system.updater._announced"]

import json
import zipfile
from collections.abc import Callable, Collection
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from packaging.utils import canonicalize_name

from heinzel.kernel import CorePin, Installation
from heinzel.kernel._install_source import KEPT_FOLDER, KEPT_SOURCE, is_kept_copy
from heinzel.modules.system.updater._announced import installed_distribution

ONCE = "once"
KEEP_COMMAND = "hz system keep"

type Probe = Callable[[str], str | None]
"""Why the repository at a git URL can't be read, in plain words; None when it can, or when it isn't asked."""


def unreadable(pins: list[CorePin], probe: Probe | None, skip: Collection[str] = frozenset()) -> dict[str, str]:
    """Each plugin from git whose repository can't be read, with why; those in `skip` are not asked."""
    found: dict[str, str] = {}
    asked: dict[str, str | None] = {}  # plugins often share one repository
    for pin in pins:
        name = str(canonicalize_name(pin.name.partition("[")[0]))
        if probe is None or pin.git is None or name in skip:
            continue
        if pin.git not in asked:
            asked[pin.git] = probe(pin.git)
        if (reason := asked[pin.git]) is not None:
            found[name] = reason
    return found


def transient(reason: str) -> bool:
    """Whether a reason is the network's or this session's (`plugin._probe`); never a ground to keep a plugin."""
    return reason.endswith(("(network error)", "in a terminal on that Mac"))


def refusal(found: dict[str, str], skipping: Collection[str] = ()) -> str:
    """Why an update that was not told to skip these plugins stops, and how to tell it."""
    lines = [f"Can't read the repository of {name}: {reason}." for name, reason in sorted(found.items())]
    skip = " --skip ".join(sorted({*found, *skipping}))
    lines += [
        "Nothing was updated.",
        f"To update everything else and keep the installed version, this once: hz system update --skip {skip}",
    ]
    if lasting := sorted(name for name, reason in found.items() if not transient(reason)):
        keep = " && ".join(f"{KEEP_COMMAND} {name}" for name in lasting)
        lines.append(f"To keep it for every update, automatic ones too, and before adding or removing plugins: {keep}")
    elif any(reason.endswith("(network error)") for reason in found.values()):
        lines.append("Or try again once the network is back.")
    else:
        return "\n".join(lines)  # nothing is wrong with the plugins: no Skip to offer in the app
    return "\n".join([*lines, "In the app: Updates, Review update details, then Skip."])


@dataclass(frozen=True)
class Held:
    """A plugin installed from the wheel of its own files."""

    wheel: str
    keep: bool
    """Until undone; false for one `--skip`, which ends once its repository can be read."""
    entry: dict[str, object] | None
    """Its requirement as the receipt had it, put back when it is let go; none if no record of it can be read."""
    pin: CorePin | None


def once_marker(wheel: Path) -> Path:
    """The file whose presence beside a plugin's wheels says it is only skipped; without it, it is kept."""
    return wheel.parent.parent / ONCE


@dataclass(frozen=True)
class KeptPlugins:
    """The plugins the receipt installs from kept wheels. Nothing else is remembered about them."""

    installation: Installation
    """The tool folder's installed metadata says where a plugin came from when its wheel is gone."""

    def active(self, pins: list[CorePin]) -> dict[str, Held]:
        """Each held plugin by name."""
        found: dict[str, Held] = {}
        for pin in pins:
            if pin.kind != "local" or pin.ref is None or not is_kept_copy(pin.ref):
                continue
            name = str(canonicalize_name(pin.name.partition("[")[0]))
            entry, source = self._requirement(name, Path(pin.ref))
            found[name] = Held(pin.ref, not once_marker(Path(pin.ref)).exists(), entry, source)
        return found

    def _requirement(self, name: str, wheel: Path) -> tuple[dict[str, object] | None, CorePin | None]:
        """The requirement a held plugin came from, as its wheel or else its installed metadata records it."""
        record: str | None = None
        with suppress(OSError, zipfile.BadZipFile), zipfile.ZipFile(wheel) as archive:
            member = next((m for m in archive.namelist() if m.endswith(f".dist-info/{KEPT_SOURCE}")), None)
            record = None if member is None else archive.read(member).decode()
        if record is None:
            with suppress(OSError):
                distribution = installed_distribution(self.installation.prefix, name)
                record = None if distribution is None else distribution.read_text(KEPT_SOURCE)
        try:
            data = cast("dict[str, Any]", json.loads(record or "null"))
            return dict(data["entry"]), CorePin(**data["pin"])
        except (ValueError, KeyError, TypeError):
            return None, None

    def names(self, pins: list[CorePin]) -> frozenset[str]:
        """The plugins kept by choice."""
        return frozenset(name for name, held in self.active(pins).items() if held.keep)

    def original(self, pins: list[CorePin]) -> list[CorePin]:
        """`pins` with each held plugin named by the source it came from."""
        held = self.active(pins)
        found: list[CorePin] = []
        for pin in pins:
            kept = held.get(str(canonicalize_name(pin.name.partition("[")[0])))
            found.append(pin if kept is None or kept.pin is None else kept.pin)
        return found


def tidy(folder: Path, pins: list[CorePin], installed: Callable[[str], bool]) -> None:
    """Remove the wheels nothing uses. One of a plugin that isn't installed stays: it may be the only copy.

    Raises:
        OSError: If a file can't be removed.
    """
    used = {Path(pin.ref).resolve() for pin in pins if pin.kind == "local" and pin.ref}
    kept = {wheel.parent.parent.name for wheel in used if is_kept_copy(str(wheel))}
    for wheel in (folder / KEPT_FOLDER).glob("*/*/*"):
        if wheel.resolve() not in used and installed(wheel.parent.parent.name):
            wheel.unlink(missing_ok=True)
            with suppress(OSError):
                wheel.parent.rmdir()
    for marker in (folder / KEPT_FOLDER).glob(f"*/{ONCE}"):
        if marker.parent.name not in kept:
            marker.unlink(missing_ok=True)
