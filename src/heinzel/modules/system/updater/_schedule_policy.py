"""When a server may update itself at all: source checkouts, development runs, pins and switched-off checks."""

__lazy_modules__ = [
    "heinzel.modules.system.updater._schedule_plan",
]

import importlib.metadata
import json
import os
import re
import sys
from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal, cast

from packaging.version import Version

from heinzel.kernel import CorePin, PluginRelease, PluginReleases, Settings
from heinzel.modules.system.updater._schedule_plan import TIMEOUT, Plan, PluginHold
from heinzel.services.install._channels import shown_version

SOURCE_CHECKOUT = "Updates are managed by your source checkout."
"""What both switches say when hz runs from a source checkout or an editable install."""
DEVELOPMENT = "Automatic updates are off while hz runs for development or tests."
"""What both switches say when another development fact holds: tests, CI, a dev server or make, a test state folder."""
PINNED = "This installation is pinned or isn't a uv tool, so it can't update itself."
CHECKS_OFF = "Update checks are off, so hz neither looks for updates nor installs them by itself."
"""What both switches say while `update_check` is off: no automatic update without a check."""
TEST_OVERRIDE = "HEINZEL_AUTO_UPDATE_TEST"
"""Set to 1 by a test that drives the real automatic-update flow: none of the development facts below count then."""
DEVELOPMENT_VARIABLES = (
    "HZ_DEV",
    "HZ_TEST",
    "CI",
    "PYTEST_CURRENT_TEST",
    "PYTEST_XDIST_WORKER",
    "TEST_WORKER_INDEX",  # the Playwright test runner
    "PLAYWRIGHT_TEST_BASE_URL",
    "MAKELEVEL",  # started by a make target
    "npm_lifecycle_event",  # started by an npm script, such as the Vite dev server
)
"""Environment variables that mean this process runs for development, a test or CI, whatever their value."""


def _distribution_is_editable() -> bool:
    """Whether the installed `heinzel` distribution is an editable install, as its `direct_url.json` records it."""
    try:
        text = importlib.metadata.distribution("heinzel").read_text("direct_url.json")
        data: object = json.loads(text) if text else None
    except (importlib.metadata.PackageNotFoundError, ValueError, OSError):
        return False
    if not isinstance(data, dict):
        return False
    info: object = cast("dict[str, object]", data).get("dir_info")
    return isinstance(info, dict) and cast("dict[str, object]", info).get("editable") is True


def _default_state_dir() -> Path:
    factory = Settings.model_fields["state_dir"].default_factory
    return cast("Callable[[], Path]", factory)()


def _is_checkout(folder: Path) -> bool:
    return (folder / ".git").exists() or (folder / "pyproject.toml").is_file()


def development_reason(
    state_dir: Path,
    *,
    environ: Mapping[str, str] | None = None,
    package: Path | None = None,
    prefix: Path | None = None,
    editable: Callable[[], bool] = _distribution_is_editable,
) -> str | None:
    """Why this process runs for development, judged by facts; None for an installed hz with the user's state folder.

    Automatic updates never run then: an update would replace code someone is working on, or race a test (ADR 0116).
    The facts: the code is imported from a source tree or an editable install, or its environment sits in a checkout
    (a `.venv` next to `.git`); a development, test or CI variable is set; make or npm started it; or the state folder
    isn't the user's default. `HEINZEL_AUTO_UPDATE_TEST=1` turns them all off, for the test of the real flow.
    """
    env = os.environ if environ is None else environ
    if env.get(TEST_OVERRIDE) == "1":
        return None
    package = package or Path(__file__).resolve().parents[2]  # the `heinzel` package folder
    prefix = prefix or Path(sys.prefix)
    if "site-packages" not in package.parts or editable() or _is_checkout(prefix.parent):
        return SOURCE_CHECKOUT
    if any(name in env for name in DEVELOPMENT_VARIABLES):
        return DEVELOPMENT
    try:
        default = _default_state_dir().resolve()
        if state_dir.expanduser().resolve() != default:
            return DEVELOPMENT
    except OSError:
        return DEVELOPMENT
    return None


def update_summary(plan: Plan) -> str:
    """What a plan installs, in plain words, for the log."""
    parts = [shown_version(f"hz {plan.core}")] if plan.core else []
    return ", ".join([*parts, *(f"{name} {version}" for name, version in plan.plugins.items())])


def canonical_name(name: str) -> str:
    """A distribution's canonical name, without extras: `Heinzel_CRM[x]` is `heinzel-crm`."""
    return re.sub(r"[-_.]+", "-", name.split("[", 1)[0]).lower()


def source_plugins(pins: list[CorePin], followed: set[str], bare: Collection[str] = ()) -> list[str]:
    """Installed plugins automatic updates skip that a person can update.

    One pinned to a commit is left out when it is `followed` (it updates by itself), and when its repository was
    read and tags nothing (`bare`): then there is nothing to update.
    """
    return sorted(
        pin.name
        for pin in pins
        if pin.kind != "index" and not (pin.kind == "commit" and canonical_name(pin.name) in {*followed, *bare})
    )


def _source_hold(pin: CorePin, bare: Collection[str], unread: Mapping[str, str]) -> PluginHold:
    """The line about a plugin from git, a folder or a URL; only a repository that was read says it has nothing."""
    name, key = pin.name, canonical_name(pin.name)
    if pin.kind == "commit" and key in bare:
        return PluginHold(name=name, why="source", how="commit")
    if pin.kind == "commit" and key in unread:
        return PluginHold(name=name, why="source", how="unread", reason=unread[key])
    how: Literal["git", "folder", "link"] = (
        "git" if pin.git is not None else "folder" if pin.kind == "local" else "link"
    )
    return PluginHold(name=name, why="source", how=how)


def plugin_holds(
    pins: list[CorePin],
    followed: set[str],
    kept: Collection[str] = (),
    bare: Collection[str] = (),
    unread: Mapping[str, str] | None = None,
) -> list[PluginHold]:
    """Describe installed plugins automatic updates leave alone."""
    # A commit pin whose repository tags its releases updates by itself (ADR 0137), as in `by_hand`.
    holds: list[PluginHold] = []
    for pin in pins:
        name = pin.name
        if canonical_name(name) in kept:
            holds.append(PluginHold(name=name, why="kept"))
            continue
        if pin.kind == "commit" and canonical_name(name) in followed:
            continue
        if pin.kind == "index":
            exact = (pin.ref or "").strip()
            if exact.startswith("==") and "," not in exact and "*" not in exact:
                holds.append(PluginHold(name=name, why="pinned", version=exact[2:].strip()))
        else:
            holds.append(_source_hold(pin, bare, unread or {}))
    return sorted(holds, key=lambda hold: hold.name)


def error_reason(exc: BaseException) -> str:
    """A failure's reason in one short line: its words, else its kind."""
    words = " ".join(str(exc).split())
    return (words or type(exc).__name__)[:300]


def old_enough(published: datetime | None, hours: int, now: datetime) -> bool:
    """Whether a release published at `published` is at least `hours` old; an unknown time counts as too new."""
    if hours <= 0:
        return True
    return published is not None and now - published >= timedelta(hours=hours)


CORE_FALLBACKS = 3
"""At most this many hz releases old enough to install are asked for acceptance at one check, newest first."""


def core_candidates(index: PluginReleases, latest: Version, running: Version) -> Iterator[PluginRelease]:
    """The hz releases an automatic update may install, newest first, each with its last upload to PyPI.

    PyPI's whole list is asked only when the newest one is passed over, so a train of releases a few hours apart never
    keeps every installation where it is.

    Yields:
        The newest release, then each older one newer than `running`. One missing or yanked on PyPI has no upload
        time and so counts as too new.
    """
    uploaded = index.release("heinzel", str(latest), TIMEOUT)
    yield PluginRelease(str(latest), uploaded.uploaded_at if uploaded else None)
    for release in index.releases("heinzel", TIMEOUT):
        if running < Version(release.version) < latest:
            yield release


def core_withdrawn(index: PluginReleases, running: Version) -> bool:
    """Whether the `running` hz was withdrawn from PyPI: yanked or deleted, while other releases are there."""
    if running.is_prerelease or running.local is not None:
        return False  # it never was a release of Stable
    try:
        published = {Version(release.version) for release in index.releases("heinzel", TIMEOUT)}
    except (OSError, ValueError):  # not known: the update only waits for its time
        return False
    return bool(published) and running not in published


@dataclass(frozen=True, slots=True)
class AgeGate:
    """The minimum age automatic updates wait for before they install a plugin release (`old_enough` of one check).

    It is the `old_enough` callable `PluginReleases.announceable` takes. An implementation that also asks `waiting`
    lists each release that is still too new, with when automatic updates accept it. On Dev (`dev`), a
    release of a plugin pinned to a commit of one of the maintainer's repositories or a first-party release from PyPI
    installs at once (ADR 0137, amended 18 Dec); every other release, and every release on stable, waits `hours`.
    """

    hours: int
    now: datetime
    dev: bool = False
    """Whether this installation follows Dev: `announceable` installs followed and first-party releases at once."""
    core: str | None = None
    """The hz the plugins install beside: the release announced with them, or the one that runs. None: not judged."""
    ask_withdrawn: bool = False
    """Whether to look if the installed version of a plugin that moves was withdrawn: that one doesn't wait."""

    def __call__(self, release: PluginRelease) -> bool:
        """Whether `release` is old enough to install now."""
        return old_enough(release.uploaded_at, self.hours, self.now)

    def accepted_at(self, release: PluginRelease) -> datetime | None:
        """When `release` becomes old enough; None without a gate or when its upload time is unknown."""
        if self.hours <= 0 or release.uploaded_at is None:
            return None
        return release.uploaded_at + timedelta(hours=self.hours)

    def waiting(self, name: str, release: PluginRelease) -> str | None:
        """One line for a release of plugin `name` the gate still holds back, naming when; None if it doesn't."""
        accepted = self.accepted_at(release)
        if accepted is None or self(release):
            return None
        return (
            f"{name} {release.version} waits: it is under {self.hours} hours old; it installs itself from "
            f"{accepted.astimezone():%Y-%m-%d %H:%M %Z}."
        )
