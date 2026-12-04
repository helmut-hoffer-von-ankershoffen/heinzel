"""Holding plugins at their installed files: skipped once, or kept until undone."""

__lazy_modules__ = [
    "heinzel.modules.system.updater._repack",
    "heinzel.modules.system.updater._unreadable",
]

from collections.abc import Collection, Generator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import replace
from pathlib import Path

from packaging.utils import canonicalize_name

from heinzel import HeinzelError
from heinzel.kernel import CorePin
from heinzel.kernel._install_source import KEPT_FOLDER
from heinzel.modules.system._models import PluginUpdate
from heinzel.modules.system.updater._announced import allows_core, installed_distribution, plugin_commit
from heinzel.modules.system.updater._repack import repack
from heinzel.modules.system.updater._unreadable import KEEP_COMMAND, Held, KeptPlugins, refusal, unreadable
from heinzel.modules.system.updater._update_report import NOT_REMOVED, UpdateReport

SKIP: ContextVar[frozenset[str]] = ContextVar("heinzel_update_skip", default=frozenset())
"""The plugins this one `update` call was told to skip."""


class UpdateSkip(UpdateReport):
    """Holds skipped and kept plugins at their installed files while the rest changes."""

    def git_environment(self) -> dict[str, str]:
        """What git, run by uv, needs to read a repository; the installing class adds the person's credentials."""
        return {}

    def plugin_name(self, pin: CorePin) -> str:
        """The canonical distribution name of a plugin's requirement."""
        return str(canonicalize_name(pin.name.partition("[")[0]))

    def kept_plugins(self) -> KeptPlugins:
        """The records of the installation's held plugins, in its state folder."""
        return KeptPlugins(None if self._state is None else self._state.folder)

    def held_names(self, plugins: Sequence[CorePin]) -> frozenset[str]:
        """The plugins installed from their kept wheels: never moved, never taken out."""
        return frozenset(self.kept_plugins().active(list(plugins)))

    def require_known(self, names: Collection[str]) -> frozenset[str]:
        """The canonical names of `names`, each an installed plugin from git.

        Raises:
            HeinzelError: If one is no such plugin.
        """
        pins = self.kept_plugins().original(self._installation.plugin_pins())
        known = {self.plugin_name(pin) for pin in pins if pin.git is not None}
        wanted = frozenset(str(canonicalize_name(name)) for name in names)
        if unknown := sorted(wanted - known):
            msg = f"Can't skip {', '.join(unknown)}: no installed plugin from a git repository has that name."
            raise HeinzelError(msg)
        return wanted

    def require_readable(self, plugins: Sequence[CorePin]) -> None:
        """Stop before anything is reinstalled when a plugin that must be read can't be.

        Kept repositories are never asked, nor are the ones this call skips.

        Raises:
            HeinzelError: Naming each such plugin, why, and how to skip it.
        """
        asked = self.kept_plugins().original(list(plugins))
        kept = self.kept_plugins().names(list(plugins))
        if found := unreadable(asked, self._probe, SKIP.get() | kept):
            raise HeinzelError(refusal(found))

    @contextmanager
    def _changing(self) -> Generator[None]:
        """One small change of the tool folder, recorded as the installation's state when it started verified.

        Yields:
            Nothing; the change happens inside.
        """
        with self._mutation() as scope, self._installation.tool_transaction():
            matched = self._installation.startup_state_matches()
            yield
            generation = self._installation.startup_fingerprint()
            if matched:
                self._installation.record_startup_state(expected=generation)
            if scope is not None:
                scope.verified_complete(generation)
                scope.finish_without_handover()

    def hold(self, name: str, *, keep: bool) -> None:
        """Install the plugin from a wheel of its installed files and name that wheel in the receipt.

        Nothing is read but what is installed. The source is written down first.

        Raises:
            HeinzelError: If it is no plugin from git, an installed file changed, or uv fails.
            OSError: If the wheel or the record can't be written.
        """
        store = self.kept_plugins()
        if store.folder is None:
            msg = "There is no state folder to remember the choice in."
            raise HeinzelError(msg)
        pins = self._installation.plugin_pins()
        pin = next((p for p in pins if self.plugin_name(p) == name), None)
        held = store.active(pins).get(name)
        if pin is None or (held is None and pin.git is None):
            msg = f"Can't keep {name}: no installed plugin from a git repository has that name."
            raise HeinzelError(msg)
        records = store.active(pins)
        if held is not None and Path(held.wheel).is_file():
            records[name] = replace(held, keep=keep or held.keep)
            store.write(records)
            return
        entry = self._installation.receipt_entry(name)
        if entry is None:
            msg = f"Can't keep {name}: the uv receipt doesn't name it."
            raise HeinzelError(msg)
        wheel = repack(self._installation.prefix.resolve(strict=True), name, store.folder / KEPT_FOLDER).resolve()
        records[name] = (
            replace(held, wheel=str(wheel), keep=keep or held.keep)
            if held is not None
            else Held(str(wheel), keep, entry, pin)
        )
        store.write(records)  # first: whatever happens next, the source is known
        extras = {"extras": entry["extras"]} if "extras" in entry else {}
        with self._changing():
            self._installation.reinstall_package(f"{pin.name} @ {wheel.as_uri()}")
            self._installation.replace_receipt_requirement(
                expected=self._installation.startup_fingerprint(),
                entry={"name": entry["name"], **extras, "path": str(wheel)},
            )

    def let_go(self, name: str) -> bool:
        """Take a held plugin from its source again, at the commit installed; False if it isn't held.

        Raises:
            HeinzelError: If its repository can't be read (it stays held), or uv fails.
            OSError: If the receipt or the record can't be written.
        """
        store = self.kept_plugins()
        pins = self._installation.plugin_pins()
        records = store.active(pins)
        if (held := records.get(name)) is None:
            return False
        if held.pin.git is not None and self._probe is not None and (reason := self._probe(held.pin.git)) is not None:
            msg = f"{name} stays as installed: its repository can't be read ({reason})."
            raise HeinzelError(msg)
        commit = plugin_commit(self._installation.prefix.resolve(strict=True), name)
        spec = held.pin.at(commit) if commit is not None and held.pin.git is not None else held.pin.requirement
        with self._changing():
            self._installation.reinstall_package(spec, self.git_environment())
            self._installation.replace_receipt_requirement(
                expected=self._installation.startup_fingerprint(), entry=held.entry
            )
        del records[name]
        store.write(records)
        store.settle(self._installation.plugin_pins())
        return True

    def prepare(self, skip: Collection[str]) -> None:
        """Before an update by hand: hold what it skips, and take what was skipped once from its source again.

        One whose repository still can't be read stays held here; `require_readable` stops an install that was not told
        to skip it again.

        Raises:
            HeinzelError: As `hold` and `let_go`.
            OSError: As they do.
        """
        wanted = self.require_known(skip) if skip else frozenset[str]()
        store = self.kept_plugins()
        store.settle(self._installation.plugin_pins())
        for name, held in store.active(self._installation.plugin_pins()).items():
            git = held.pin.git
            if (
                not held.keep
                and name not in wanted
                and (self._probe is None or git is None or self._probe(git) is None)
            ):
                self.let_go(name)
        for name in sorted(wanted - set(store.active(self._installation.plugin_pins()))):
            self.hold(name, keep=False)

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
