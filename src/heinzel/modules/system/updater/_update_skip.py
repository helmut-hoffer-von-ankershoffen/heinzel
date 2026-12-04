"""An update around plugins it must not read: the ones skipped this once or kept by the user's choice."""

__lazy_modules__ = [
    "heinzel.modules.system.updater._repack",
    "heinzel.modules.system.updater._unreadable",
]

import tempfile
from collections.abc import Collection, Generator, Mapping, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

from packaging.utils import canonicalize_name

from heinzel import HeinzelError
from heinzel.kernel import CorePin
from heinzel.modules.system.updater._announced import allows_core, installed_distribution
from heinzel.modules.system.updater._repack import Repacked, repack, restore_all
from heinzel.modules.system.updater._unreadable import KEEP_COMMAND, KeptPlugins, refusal, unreadable
from heinzel.modules.system.updater._update_report import NOT_REMOVED, UpdateReport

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

    def require_allowed(self, names: Collection[str], version: str | None) -> None:
        """Stop before anything changes when a skipped or kept plugin doesn't allow hz `version`.

        Raises:
            HeinzelError: Naming each such plugin and the two ways out.
        """
        if version is None or not names:
            return
        prefix = self._installation.prefix.resolve(strict=True)
        if blocked := sorted(name for name in names if not allows_core(prefix, name, version)):
            raise HeinzelError(self.held_back(blocked, version))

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
                f"Either let it update again (`{KEEP_COMMAND} {name} --undo`, or update without `--skip {name}`), or "
                f"remove it yourself (`hz system plugin remove {name}`)."
            )
        return "\n".join([*lines, NOT_REMOVED])

    def unkeep(self, wheels: Mapping[str, Repacked], original: bytes) -> None:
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
