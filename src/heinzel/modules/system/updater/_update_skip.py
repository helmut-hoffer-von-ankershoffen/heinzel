"""An update around plugins it must not read: the ones skipped this once or kept by the user's choice."""

__lazy_modules__ = [
    "heinzel.modules.system.updater._repack",
    "heinzel.modules.system.updater._unreadable",
]

import tempfile
from collections.abc import Collection, Generator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from packaging.utils import canonicalize_name

from heinzel import HeinzelError
from heinzel.kernel import CorePin
from heinzel.modules.system._models import PluginUpdate
from heinzel.modules.system.updater._announced import allows_core
from heinzel.modules.system.updater._repack import Repacked, repack, restore_all
from heinzel.modules.system.updater._unreadable import KeptPlugins, refusal, unreadable
from heinzel.modules.system.updater._update_report import UpdateReport

SKIP: ContextVar[frozenset[str]] = ContextVar("heinzel_update_skip", default=frozenset())
"""The plugins this one `update` call was told to skip."""


class UpdateSkip(UpdateReport):
    """Holds skipped plugins at their installed files while the rest updates."""

    def plugin_name(self, pin: CorePin) -> str:
        """The canonical distribution name of a plugin's requirement."""
        return str(canonicalize_name(pin.name.partition("[")[0]))

    def kept_plugins(self) -> KeptPlugins:
        """The user's remembered choices, in the installation's state folder."""
        return KeptPlugins(None if self._state is None else self._state.folder)

    def skipped(self, plugins: Sequence[CorePin], once: Collection[str] = ()) -> frozenset[str]:
        """The plugins an update leaves alone: told this once, or kept by choice.

        Raises:
            HeinzelError: If a name told this once is no installed plugin from git.
        """
        names = frozenset(str(canonicalize_name(name)) for name in once)
        known = {self.plugin_name(pin) for pin in plugins if pin.git is not None}
        if unknown := sorted(names - known):
            msg = f"Can't skip {', '.join(unknown)}: no installed plugin from a git repository has that name."
            raise HeinzelError(msg)
        return names | SKIP.get() | self.kept_plugins().names(list(plugins))

    def require_readable(self, plugins: Sequence[CorePin]) -> None:
        """Stop before anything changes when a plugin that was not told to be skipped can't be read.

        Raises:
            HeinzelError: Naming each such plugin, why, and how to skip it.
        """
        if found := unreadable(list(plugins), self._probe, self.skipped(plugins)):
            raise HeinzelError(refusal(found))

    @contextmanager
    def keeping(self, plugins: Sequence[CorePin], names: Collection[str]) -> Generator[dict[str, Repacked]]:
        """The wheels of the installed plugins in `names`, which the install uses instead of their sources.

        They stay in the state folder, so a receipt that still names one after a crash keeps resolving.

        Yields:
            Each kept plugin's wheel and records, by name.

        Raises:
            HeinzelError: If an installed file differs from what was installed; nothing was changed.
        """
        chosen = [self.plugin_name(pin) for pin in plugins if self.plugin_name(pin) in names]
        if not chosen:
            yield {}
            return
        if self._state is None:
            with tempfile.TemporaryDirectory(prefix="heinzel-kept-") as scratch:
                yield self._repacked(chosen, Path(scratch))
        else:
            yield self._repacked(chosen, self._state_folder() / "kept-wheels")

    def _repacked(self, names: Sequence[str], folder: Path) -> dict[str, Repacked]:
        prefix = self._installation.prefix.resolve(strict=True)
        return {name: repack(prefix, name, folder / name) for name in names}

    def _said_incompatible(self, updates: list[PluginUpdate], latest: str | None) -> list[PluginUpdate]:
        """Each skipped plugin that doesn't allow the newest hz says so: that is why hz may have stayed."""
        if latest is None:
            return updates
        prefix = self._installation.prefix.resolve(strict=True)
        return [
            update.model_copy(update={"reason": f"{update.reason} It does not allow hz {latest}, the newest release."})
            if update.status == "skipped" and not allows_core(prefix, update.distribution, latest)
            else update
            for update in updates
        ]

    def unkeep(self, wheels: dict[str, Repacked], original: bytes) -> None:
        """After the install, name each kept plugin's source again, in its records and in the receipt.

        Raises:
            HeinzelError: If the receipt or the installed records can't be put back.
            OSError: If they can't be written.
        """
        if not wheels:
            return
        prefix = self._installation.prefix.resolve(strict=True)
        restore_all(prefix, wheels)
        self._installation.restore_receipt_requirements(
            expected=self._installation.startup_fingerprint(), original=original, names=sorted(wheels)
        )


def wheel_requirement(pin: CorePin, kept: Repacked) -> str:
    """The requirement that installs a kept plugin from its wheel, with the extras the receipt had."""
    return f"{pin.name} @ {kept.wheel.resolve().as_uri()}"
