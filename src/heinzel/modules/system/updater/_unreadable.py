"""Plugins whose GitHub repository can't be read, and the ones installed from their own files instead.

A repository that was public when a plugin was added can later be private, renamed or deleted. Whether it can be read
is asked by the plugin module's probe (`plugin._probe`). A plugin that is skipped or kept is repacked from its installed
files (`_repack`) and the receipt names that wheel, so nothing that installs the tool needs its repository: not an
update, not adding or removing another plugin. `kept-plugins.json` in the state folder remembers the source it came
from; it is written before anything changes, so an interruption at any point loses nothing.
"""

import json
from collections.abc import Callable
from contextlib import suppress
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, cast

from packaging.utils import canonicalize_name

from heinzel.kernel import CorePin, private_write
from heinzel.kernel._install_source import KEPT_FOLDER

KEPT_FILE = "kept-plugins.json"
KEEP_COMMAND = "hz system keep"

type Probe = Callable[[str], str | None]
"""Why the repository at a git URL can't be read, in plain words; None when it can, or when it isn't asked."""


def unreadable(pins: list[CorePin], probe: Probe | None, skip: frozenset[str] = frozenset()) -> dict[str, str]:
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
    """Whether a reason is the network's, which passes by itself; never a ground to keep a plugin for good."""
    return reason.endswith("(network error)")


def refusal(found: dict[str, str]) -> str:
    """Why an update that was not told to skip these plugins stops, and how to tell it."""
    lines = [f"Can't read the repository of {name}: {reason}." for name, reason in sorted(found.items())]
    skip = " ".join(f"--skip {name}" for name in sorted(found))
    lines += [
        "Nothing was updated.",
        f"To update everything else and keep the installed version, this once: hz system update {skip}",
    ]
    if lasting := sorted(name for name, reason in found.items() if not transient(reason)):
        keep = " && ".join(f"{KEEP_COMMAND} {name}" for name in lasting)
        lines.append(f"To keep it for every update, automatic ones too, and before adding or removing plugins: {keep}")
    else:
        lines.append("Or try again once the network is back.")
    return "\n".join([*lines, "In the app: Updates, Review update details, then Skip."])


@dataclass(frozen=True)
class Held:
    """A plugin installed from the wheel of its own files, and the source it came from."""

    wheel: str
    keep: bool
    """Until undone; false for one update's `--skip`, which the next one takes from its source again."""
    entry: dict[str, object]
    """Its requirement as the receipt had it, put back when it is let go."""
    pin: CorePin


@dataclass(frozen=True)
class KeptPlugins:
    """The plugins installed from their kept wheels. A record counts only while the receipt names its wheel."""

    folder: Path | None
    """The state folder; none keeps nothing."""

    def read(self) -> dict[str, Held]:
        """Every record by name; empty when there are none or the file can't be read."""
        if self.folder is None:
            return {}
        try:
            data = cast("dict[str, Any]", json.loads((self.folder / KEPT_FILE).read_text(encoding="utf-8")))
            return {
                name: Held(str(r["wheel"]), bool(r["keep"]), dict(r["entry"]), CorePin(**r["pin"]))
                for name, r in data.items()
            }
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return {}

    def active(self, pins: list[CorePin]) -> dict[str, Held]:
        """The records of the plugins the receipt installs from their kept wheels now."""
        records = self.read()
        found: dict[str, Held] = {}
        for pin in pins:
            name = str(canonicalize_name(pin.name.partition("[")[0]))
            held = records.get(name)
            if held is not None and pin.kind == "local" and pin.ref == str(Path(held.wheel).resolve()):
                found[name] = held
        return found

    def names(self, pins: list[CorePin]) -> frozenset[str]:
        """The installed plugins kept by choice."""
        return frozenset(name for name, held in self.active(pins).items() if held.keep)

    def original(self, pins: list[CorePin]) -> list[CorePin]:
        """`pins` with each held plugin named by the source it came from."""
        held = self.active(pins)
        return [
            held[name].pin if (name := str(canonicalize_name(pin.name.partition("[")[0]))) in held else pin
            for pin in pins
        ]

    def write(self, records: dict[str, Held]) -> None:
        """Save the records, atomically.

        Raises:
            OSError: If the state folder can't be written.
        """
        if self.folder is not None:
            data = {name: asdict(held) for name, held in records.items()}
            private_write(self.folder / KEPT_FILE, json.dumps(data, indent=2, sort_keys=True) + "\n")

    def settle(self, pins: list[CorePin]) -> None:
        """Forget what the receipt no longer names, and remove the wheels nothing uses.

        Raises:
            OSError: If the state folder can't be written.
        """
        if self.folder is None:
            return
        records, active = self.read(), self.active(pins)
        if records.keys() != active.keys():
            self.write(active)
        used = {Path(held.wheel).resolve() for held in active.values()}
        used |= {Path(pin.ref).resolve() for pin in pins if pin.kind == "local" and pin.ref}
        for wheel in (self.folder / KEPT_FOLDER).glob("*/*/*"):
            if wheel.resolve() not in used:
                wheel.unlink(missing_ok=True)
                with suppress(OSError):
                    wheel.parent.rmdir()
