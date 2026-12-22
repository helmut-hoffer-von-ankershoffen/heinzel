"""What a plugin needs: the bounds, labels and trust rule of required plugins, and the memory of their repairs.

`PluginService` adds and repairs needed plugins with these (`_service`).
"""

__lazy_modules__ = [
    "heinzel.modules.system.plugin._models",
]

import contextlib
import json
from collections.abc import Generator, Sequence
from pathlib import Path
from typing import cast
from urllib.parse import urlsplit

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion, Version

from heinzel import HeinzelError
from heinzel._adapter_system import SYSTEM_CLOCK
from heinzel._phases import Phases
from heinzel.modules.system.plugin._models import PluginBinding, PluginCandidate, PluginNeed

MAX_NEED_DEPTH = 8
"""How deep plugins may require plugins that require plugins: a bound, not a design target."""
NEEDS_FILE = "plugin-needs.json"
"""In the state folder: what each installed plugin version requires, and which the automatic repair already tried."""
READ_AGAIN = 3600.0
"""Seconds until what an installed plugin requires is asked for again when it couldn't be read."""


@contextlib.contextmanager
def step_of(phases: Phases | None, id_: str, label: str) -> Generator[None]:
    """`phases.step`, or nothing when the steps aren't told (a required plugin's own add, inside its one step)."""
    if phases is None:
        yield
        return
    with phases.step(id_, label):
        yield


def satisfies(requirement: Requirement, version: str) -> bool:
    """Whether an installed `version` (empty: not installed) meets `requirement`; an unreadable one meets no range."""
    if not version:
        return False
    if not requirement.specifier:
        return True
    try:
        return requirement.specifier.contains(Version(version), prereleases=True)
    except InvalidVersion:
        return False


def need_name(declared: str) -> str:
    return canonicalize_name(Requirement(declared).name)


def owner(url: str) -> str | None:
    """The GitHub owner of a repository URL, lower-cased; None for anything else."""
    parts = urlsplit(url)
    if (parts.hostname or "").lower() != "github.com":
        return None
    owner = parts.path.strip("/").split("/", 1)[0]
    return owner.lower() or None


def require_trusted_need(requirer: PluginCandidate, found: PluginCandidate, needed_by: str) -> None:
    """A required plugin is installed only from a first-party catalog or the requirer's own GitHub owner.

    Raises:
        HeinzelError: If the catalog entry comes from anyone else.
    """
    if found.first_party or (owner(found.url) is not None and owner(found.url) == owner(requirer.url)):
        return
    msg = (
        f"{needed_by} needs {found.distribution or found.spec}, but the catalog's {found.url or 'entry'} is neither "
        "first-party nor from the same publisher; install it yourself if you trust it. Nothing was installed."
    )
    raise HeinzelError(msg)


def need_label(need: PluginNeed) -> str:
    verb = "Installing" if need.state == "install" else "Updating"
    return f"{verb} {need.distribution}, which {need.needed_by} {'needs' if need.required else 'recommends'}"


def need_step(need: PluginNeed) -> str:
    return f"{'requires' if need.required else 'recommends'}:{need.distribution}"


def bind_detail(bindings: Sequence[PluginBinding], *, decline: bool) -> str:
    """The bind step's detail: `Tracker → atlassian, …; kept code-host (yours)`."""
    if decline:
        return "Not asked to: no binding set"
    if not bindings:
        return "No playbook recommends a connector"
    parts: list[str] = []
    if written := [f"{b.capability} → {b.adapter}" for b in bindings if b.state == "written"]:
        parts.append(", ".join(written))
    if kept := [b.capability for b in bindings if b.state == "kept"]:
        parts.append(f"kept {', '.join(kept)} (yours)")
    if conflicts := [b.capability for b in bindings if b.state == "conflict"]:
        parts.append(f"choose {', '.join(conflicts)}")
    return "; ".join(parts) or "Nothing to set"


class NeedsMemory:
    """What each installed plugin version requires, read once from its catalog, and the automatic repairs tried."""

    def __init__(self, path: Path) -> None:
        """Read the memory at `path`; an unreadable one starts empty."""
        self._path = path
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        table = cast("dict[str, object]", data) if isinstance(data, dict) else {}
        requires, tried = table.get("requires"), table.get("tried")
        self._requires: dict[str, list[str]] = {
            str(k): [str(v) for v in cast("list[object]", vs)]
            for k, vs in (cast("dict[str, object]", requires) if isinstance(requires, dict) else {}).items()
            if isinstance(vs, list)
        }
        self._tried: set[str] = {str(k) for k in cast("list[object]", tried)} if isinstance(tried, list) else set()

    def requires(self, key: str) -> list[str] | None:
        """What the plugin version `key` requires, if read before."""
        return self._requires.get(key)

    def remember(self, key: str, declared: list[str]) -> None:
        """Keep what the plugin version `key` requires."""
        self._requires[key] = declared
        self._save()

    def tried(self, key: str) -> bool:
        """Whether the automatic repair of `key` was tried already."""
        return key in self._tried

    def try_once(self, key: str) -> None:
        """Note that the automatic repair of `key` is tried now."""
        self._tried.add(key)
        self._save()

    def _save(self) -> None:
        """Write the memory, or keep it in this process only when the state folder is unwritable."""
        with contextlib.suppress(OSError):
            self._path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            temporary = self._path.with_suffix(".tmp")
            temporary.write_text(
                json.dumps({"requires": self._requires, "tried": sorted(self._tried)}, indent=2), encoding="utf-8"
            )
            temporary.replace(self._path)


class Unread:
    """What couldn't be read just now, each for `READ_AGAIN` seconds."""

    def __init__(self) -> None:
        """Nothing failed yet."""
        self._failed: dict[str, float] = {}

    def note(self, key: str) -> None:
        """Reading `key` failed now."""
        self._failed[key] = SYSTEM_CLOCK.monotonic()

    def stands(self, key: str) -> bool:
        """Whether that is too short ago to ask again."""
        failed = self._failed.get(key)
        return failed is not None and SYSTEM_CLOCK.monotonic() - failed < READ_AGAIN


def names(items: Sequence[str]) -> str:
    """`a`, `a and b`, `a, b and c`."""
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} and {items[-1]}"


def also(candidate: PluginCandidate, needs: Sequence[PluginNeed]) -> str:
    """The sentence shown before an add starts: which plugins come with it, and which it offers."""
    name = candidate.distribution or candidate.spec
    parts: list[str] = []
    if coming := [n.distribution for n in needs if n.required and n.state in {"install", "update"}]:
        them = "it" if len(coming) == 1 else "them"
        parts.append(f"{name} also needs {names(coming)}; installing {them} too.")
    if recommended := [n.distribution for n in needs if not n.required and n.state == "install"]:
        parts.append(f"It recommends {names(recommended)}; installing {'it' if len(recommended) == 1 else 'them'} too.")
    if offered := [n for n in needs if n.state == "offered"]:
        adds = "; ".join(f"hz system plugin add {n.install}" for n in offered)
        parts.append(f"It recommends {names([n.distribution for n in offered])}, not installed: {adds}.")
    return " ".join(parts)


def repair_message(results: Sequence[PluginNeed]) -> str:
    """What a repair did, for a person: the plugins it installed and for whom, or the first one it couldn't."""
    done = [n for n in results if n.state in {"installed", "updated"}]
    failed = [n for n in results if n.state == "failed"]
    parts: list[str] = []
    if done:
        by = names(sorted({n.needed_by for n in done}))
        parts.append(
            f"Installed {names([n.distribution for n in done])}, which {by} needs; sign in where System health says."
        )
    if failed:
        parts.append(f"Couldn't install {names([n.distribution for n in failed])}: {failed[0].detail}")
    return " ".join(parts) or "Every installed plugin has the plugins it requires."
