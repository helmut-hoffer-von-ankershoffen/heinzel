"""Holding plugins at their installed files: skipped until readable, or kept until undone."""

__lazy_modules__ = [
    "heinzel.modules.system.updater._announced",
    "heinzel.modules.system.updater._busy",
    "heinzel.modules.system.updater._left_copy",
    "heinzel.modules.system.updater._repack",
    "heinzel.modules.system.updater._unreadable",
    "heinzel.modules.system.updater._update_rules",
]

import logging
from collections.abc import Collection, Sequence
from contextlib import AbstractContextManager, suppress
from contextvars import ContextVar
from dataclasses import asdict
from pathlib import Path

from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name

from heinzel import HeinzelError
from heinzel.kernel import CorePin, private_directory, private_write
from heinzel.kernel._install_source import KEPT_FOLDER, PLUGIN_CHANGE, missing_kept_copies
from heinzel.kernel._logging import get_logger, log_event
from heinzel.modules.system._models import PluginUpdate
from heinzel.modules.system.updater._announced import (
    allows_core,
    installed_distribution,
    plugin_commit,
    sync_directory,
)
from heinzel.modules.system.updater._busy import InstallationBusyError
from heinzel.modules.system.updater._left_copy import settle_left_copy
from heinzel.modules.system.updater._repack import repack
from heinzel.modules.system.updater._schedule_plugins import ScheduledPlugins
from heinzel.modules.system.updater._unreadable import (
    KEEP_COMMAND,
    KeptPlugins,
    once_marker,
    refusal,
    tidy,
    unreadable,
)
from heinzel.modules.system.updater._update_report import NOT_REMOVED, UpdateReport
from heinzel.modules.system.updater._update_rules import AGREED, Installed, Mode
from heinzel.services.install._stale_pins import replacing_pins

log = get_logger("update")

SKIP: ContextVar[frozenset[str]] = ContextVar("heinzel_update_skip", default=frozenset())
"""The plugins this one `update` call was told to skip."""


class UpdateSkip(UpdateReport, ScheduledPlugins):
    """Holds skipped and kept plugins at their installed files while the rest changes."""

    def git_environment(self) -> dict[str, str]:
        """What git, run by uv, needs to read a repository; the installing class adds the person's credentials."""
        return {}

    def kept_plugins(self) -> KeptPlugins:
        """The held plugins of the installation."""
        return KeptPlugins(self._installation)

    def held_names(self, plugins: Sequence[CorePin]) -> frozenset[str]:
        """The plugins installed from their kept wheels: never moved, never taken out."""
        return frozenset(self.kept_plugins().active(list(plugins)))

    def _spec(self, plugin: CorePin, mode: Mode, _core: str, installed: Installed | None) -> str:
        """Select the plugin's agreed, fallback or original requirement for uv."""
        if mode != "keep" and (moved := AGREED.get().moves.get(self.plugin_name(plugin))) is not None:
            return moved
        if mode == "keep" and installed is not None:
            if plugin.kind == "index":
                requirement = Requirement(plugin.requirement)
                requirement.specifier = SpecifierSet(f"=={installed.version}")
                return str(requirement)
            if installed.revision and plugin.git:
                fragment = f"#subdirectory={plugin.subdirectory}" if plugin.subdirectory else ""
                return f"{plugin.name} @ git+{plugin.git}@{installed.revision}{fragment}"
        return plugin.requirement

    def replacing_pins(self, plugins: Sequence[CorePin]) -> AbstractContextManager[None]:
        """The update replaces an exact pin an earlier change left in the receipt (n3qo4), but not of a held plugin.

        uv would refuse the plugin's new release against `name==old`, which read as "it does not allow the new hz".
        """
        return replacing_pins(self._installation, [self.plugin_name(pin) for pin in plugins], self.held_names(plugins))

    def kept_names(self, plugins: Sequence[CorePin]) -> frozenset[str]:
        """The held plugins kept by choice."""
        return self.kept_plugins().names(list(plugins))

    def original_pins(self, plugins: Sequence[CorePin]) -> list[CorePin]:
        """`plugins` with each held one named by the source it came from."""
        return self.kept_plugins().original(list(plugins))

    def require_known(self, names: Collection[str]) -> frozenset[str]:
        """The canonical names of `names`, each an installed plugin from git.

        Raises:
            HeinzelError: If one is no such plugin.
        """
        pins = self._installation.plugin_pins()
        known = {self.plugin_name(pin) for pin in pins if pin.git is not None} | self.held_names(pins)
        wanted = frozenset(str(canonicalize_name(name)) for name in names)
        if unknown := sorted(wanted - known):
            msg = f"Can't skip {', '.join(unknown)}: no installed plugin from a git repository has that name."
            raise HeinzelError(msg)
        return wanted

    def require_readable(self, plugins: Sequence[CorePin]) -> None:
        """Stop before anything is reinstalled when a plugin that must be read can't be.

        Held plugins are installed from their own files, so their repositories aren't asked.

        Raises:
            HeinzelError: Naming each such plugin, why, and how to skip it; or each kept copy that is gone.
        """
        if gone := missing_kept_copies(plugins):
            raise HeinzelError(gone)
        if found := unreadable(list(plugins), self._probe, SKIP.get()):
            raise HeinzelError(refusal(found))

    def _installed(self, name: str) -> bool:
        return installed_distribution(self._installation.prefix.resolve(strict=True), name) is not None

    def recover_change(self) -> None:
        """Put back what an interrupted change of the tool folder left, before anything else is changed.

        A keep, skip or undo that died also left its daemon mutation pending, even when nothing is left to put back:
        taking and giving up a mutation lets the daemon recover that one.

        Raises:
            HeinzelError: If it can't be verified as put back, or the daemon can't recover.
            OSError: If it can't be put back.
        """
        if self._state is None:
            return
        folder = self._state.folder / "auto-update"
        self._settle_left(folder)
        if (folder / PLUGIN_CHANGE).is_file():
            with self._mutation() as scope:
                if scope is not None:
                    scope.capture()
                    scope.abort_unchanged()
            self._forget_change()

    def _settle_left(self, folder: Path) -> bool:
        """`settle_left_copy` for this installation, under the update lock; whether the copy went back.

        Raises:
            InstallationBusyError: If uv of the update that left it is still at work: then nothing is touched, for the
                copy may be needed yet.
        """
        working = getattr(self._lifecycle, "working", None)
        if working is not None and working():
            msg = (
                "An update was stopped while uv was at work, and uv is not done yet, so nothing was changed. "
                "Try again in a few minutes."
            )
            raise InstallationBusyError(msg)
        return settle_left_copy(self._installation, folder, self._data or folder.parent)

    def cut_short(self) -> bool:
        """Whether a keep, skip or undo died: its note outlives it."""
        return self._state is not None and (self._state.folder / "auto-update" / PLUGIN_CHANGE).is_file()

    def _note_change(self) -> None:
        """Say that a change of plugins has begun, and whether the startup record matches (`PLUGIN_CHANGE`).

        Raises:
            OSError: If it can't be written; nothing is changed then.
        """
        if self._state is None:
            return
        folder = self._state.folder / "auto-update"
        private_directory(folder)
        recorded = "recorded" if self._installation.startup_state_matches() else "unrecorded"
        private_write(folder / PLUGIN_CHANGE, f"{recorded}\n")
        sync_directory(folder)

    def _forget_change(self) -> None:
        """The change is over and nothing waits for it: its note goes (a kill leaves it for the recovery)."""
        if self._state is not None:
            with suppress(OSError):
                (self._state.folder / "auto-update" / PLUGIN_CHANGE).unlink(missing_ok=True)

    def _changing(self) -> AbstractContextManager[None]:
        """One change of the tool folder that happens completely or not at all; the installing class does it."""
        raise NotImplementedError

    def hold(self, name: str, *, keep: bool) -> None:
        """Install the plugin from a wheel of its installed files and name that wheel in the receipt.

        Nothing is read but what is installed. A plugin already held only changes between skipped and kept, and gets
        its wheel again if that is gone.

        Raises:
            HeinzelError: If it is no plugin from git, an installed file changed, or uv fails.
            OSError: If a file can't be written.
        """
        if self._state is None:
            msg = "There is no state folder to keep the plugin's files in."
            raise HeinzelError(msg)
        self.recover_change()
        pins = self._installation.plugin_pins()
        pin = next((p for p in pins if self.plugin_name(p) == name), None)
        held = self.kept_plugins().active(pins).get(name)
        if pin is None or (held is None and pin.git is None):
            msg = f"Can't keep {name}: no installed plugin from a git repository has that name."
            raise HeinzelError(msg)
        keep = keep or (held is not None and held.keep)
        entry = self._installation.receipt_entry(name)
        if entry is None:
            msg = f"Can't keep {name}: the uv receipt doesn't name it."
            raise HeinzelError(msg)
        installed = self._installed(name)
        folder = self._state.folder / KEPT_FOLDER
        if held is not None and installed and Path(held.wheel).is_file():
            self._mark(Path(held.wheel), keep=keep)
            return
        if installed:
            requirement = None if held is not None else {"entry": entry, "pin": asdict(pin)}
            wheel = repack(self._installation.prefix.resolve(strict=True), name, folder, requirement).resolve()
        elif copies := sorted(folder.glob(f"{name}/*/*.whl"), key=lambda path: path.stat().st_mtime):
            wheel = copies[-1].resolve()  # a change that was cut short left only this copy
        else:
            msg = f"{name} isn't installed and no copy of it is left: remove it, then add it again."
            raise HeinzelError(msg)
        self._mark(wheel, keep=keep)
        extras = {"extras": entry["extras"]} if "extras" in entry else {}
        with self._changing():
            self._installation.reinstall_package(f"{pin.name} @ {wheel.as_uri()}")
            self._installation.replace_receipt_requirement(
                expected=self._installation.startup_fingerprint(),
                entry={"name": entry["name"], **extras, "path": str(wheel)},
            )
        tidy(self._state.folder, self._installation.plugin_pins(), self._installed)

    @staticmethod
    def _mark(wheel: Path, *, keep: bool) -> None:
        if keep:
            once_marker(wheel).unlink(missing_ok=True)
        else:
            once_marker(wheel).touch(mode=0o600)

    def let_go(self, name: str) -> bool:
        """Take a held plugin from its source again, at the commit installed; False if it isn't held.

        Raises:
            HeinzelError: If its source is unknown or can't be read, or uv fails; it stays held, as it was.
            OSError: If a file can't be written.
        """
        self.recover_change()
        pins = self._installation.plugin_pins()
        if (held := self.kept_plugins().active(pins).get(name)) is None:
            return False
        if held.pin is None or held.entry is None:
            msg = f"{name} stays as installed: where it came from can't be read. Remove it, then add it again."
            raise HeinzelError(msg)
        if held.pin.git is not None and self._probe is not None and (reason := self._probe(held.pin.git)) is not None:
            msg = f"{name} stays as installed: its repository can't be read ({reason})."
            raise HeinzelError(msg)
        commit = plugin_commit(self._installation.prefix.resolve(strict=True), name)
        spec = held.pin.at(commit) if commit is not None and held.pin.git is not None else held.pin.requirement
        try:
            with self._changing():
                self._installation.reinstall_package(spec, self.git_environment())
                self._installation.replace_receipt_requirement(
                    expected=self._installation.startup_fingerprint(), entry=held.entry
                )
        except HeinzelError as exc:
            msg = (
                f"{name} stays as installed: it couldn't be taken from its repository again ({exc}). Skip it again "
                f"(`hz system update --skip {name}`), keep it for good (`{KEEP_COMMAND} {name}`), or remove it "
                f"(`hz system plugin remove {name}`) and add it again."
            )
            raise HeinzelError(msg) from exc
        if self._state is not None:
            tidy(self._state.folder, self._installation.plugin_pins(), self._installed)
        return True

    def release_skipped(self) -> list[str]:
        """Take each skipped (not kept) plugin from its source again once it can be read; the names released.

        One that can't be released stays as installed and listed; the log says why.
        """
        released: list[str] = []
        for name, held in self.kept_plugins().active(self._installation.plugin_pins()).items():
            git = held.pin.git if held.pin is not None else None
            if held.keep or git is None or self._probe is None or self._probe(git) is not None:
                continue
            try:
                if self.let_go(name):
                    released.append(name)
            except (HeinzelError, OSError) as exc:
                log_event(
                    log, "update.skip.release", level=logging.WARNING, outcome="error", plugin=name, error=str(exc)
                )
        return released

    def prepare(self, skip: Collection[str]) -> None:
        """Before an update by hand: hold what it skips, and take what was skipped from its source again if it can.

        Nothing is changed when another plugin that isn't skipped can't be read.

        Raises:
            HeinzelError: As `require_readable`, `hold` and `let_go`.
            OSError: As they do.
        """
        self.recover_change()
        wanted = self.require_known(skip) if skip else frozenset[str]()
        pins = self._installation.plugin_pins()
        if wanted and (found := unreadable(pins, self._probe, wanted)):
            raise HeinzelError(refusal(found, skipping=wanted))
        for name, held in self.kept_plugins().active(pins).items():
            git = held.pin.git if held.pin is not None else None
            if held.keep or name in wanted or git is None or (self._probe is not None and self._probe(git)):
                continue
            self.let_go(name)
        for name in sorted(wanted):
            self.hold(name, keep=False)

    def skip_reason(self, name: str, version: str | None) -> str:
        """Why an update left a held plugin as it was."""
        stays = version or "its version"
        if name in self.kept_plugins().names(self._installation.plugin_pins()):
            return f"Skipped: kept at {stays}; its repository was not read."
        return f"Skipped: stays at {stays} until its repository can be read again."

    def _said_incompatible(self, updates: list[PluginUpdate], latest: str | None) -> list[PluginUpdate]:
        """Each held plugin that doesn't allow the newest hz says so: that is why hz went no further."""
        if latest is None:
            return updates
        prefix = self._installation.prefix.resolve(strict=True)
        return [
            update.model_copy(update={"reason": f"{update.reason} It does not allow hz {latest}, the newest release."})
            if update.status == "skipped" and not allows_core(prefix, update.distribution, latest)
            else update
            for update in updates
        ]

    def held_back(self, names: Sequence[str], version: str | None) -> str:
        """Why hz stays: these skipped or kept plugins don't work with it, and neither is ever taken out."""
        prefix = self._installation.prefix.resolve(strict=True)
        core = f"hz {version}" if version else "this hz"
        lines: list[str] = []
        for name in names:
            found = installed_distribution(prefix, name)
            plugin = f"{name} {found.version}" if found is not None else name
            lines.append(
                f"{plugin} stays as installed (skipped or kept) and doesn't allow {core}, so hz isn't updated."
            )
            lines.append(
                f"Either let it update again (`{KEEP_COMMAND} {name} --undo`), or remove it yourself "
                f"(`hz system plugin remove {name}`)."
            )
        return "\n".join([*lines, NOT_REMOVED])
