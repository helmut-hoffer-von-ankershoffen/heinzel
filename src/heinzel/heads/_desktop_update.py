"""Explicit owned updates with a release, executable and optional reopen callback.

The installer retains receipt and transaction authority and reports the exact
committed receipt before reopening is considered.
"""

import os
from collections.abc import Callable
from pathlib import Path
from typing import Never

from heinzel.heads import _desktop_messages as say
from heinzel.heads._desktop_closing import ended
from heinzel.heads._desktop_installation import (
    INSTALLATION_JOURNAL as _JOURNAL,
)
from heinzel.heads._desktop_installation import (
    QUIT_SECONDS,
    DesktopInstallationError,
    DesktopInstallStatus,
    is_open,
    quit_app,
)
from heinzel.heads._desktop_installation import (
    InstallationReceipt as _Receipt,
)
from heinzel.heads._desktop_installation import (
    check_installation_platform as _check_platform,
)
from heinzel.heads._desktop_installation import (
    install_release as _install_release,
)
from heinzel.heads._desktop_installation import (
    locate_installation as _locate,
)
from heinzel.heads._desktop_installation import (
    locked_installation_config as _locked_config,
)
from heinzel.heads._desktop_installation import (
    verify_installed_bundle as _verify_bundle,
)
from heinzel.heads._desktop_release import VERSION, DesktopFlavor, platform_flavor
from heinzel.heads._desktop_release import version_parts as _version_parts
from heinzel.heads._desktop_report import SILENT, Reporter


class UpdateRestartDeferredError(DesktopInstallationError):
    """An owned app refused to quit, or did not quit within the restart deadline."""


def _refuse(reason: str) -> DesktopInstallationError:
    return DesktopInstallationError(
        reason, say.Problem(reason, "Run hz app install to install or repair the desktop app.")
    )


def _reject(reason: str, cause: Exception | None = None) -> Never:
    raise _refuse(reason) from cause


def _owned(home: Path, config: Path) -> tuple[Path, _Receipt]:
    # Recovery can move files before ownership is established. Explicit update never invokes it.
    if (config / _JOURNAL).is_symlink() or (config / _JOURNAL).exists():
        _reject("An earlier app installation needs attention.")
    try:
        bundle, record = _locate(home, config)
        if record is None:
            _reject("No managed desktop app is installed.")
        _verify_bundle(bundle, record.release, DesktopFlavor(record.flavor))
    except DesktopInstallationError as exc:
        _reject("The installed app could not be verified as managed by Heinzel.", exc)
    return bundle, record


def update_desktop(  # noqa: PLR0913 - explicit update options and isolated lifecycle callback
    version: str,
    executable: Path,
    *,
    home: Path | None = None,
    flavor: DesktopFlavor | None = None,
    restart: bool = False,
    keep_quarantine: bool = False,
    reporter: Reporter = SILENT,
    reopen: Callable[[Path], None] | None = None,
) -> DesktopInstallStatus:
    """Update an owned desktop to the native app; a newer version is kept, whatever `flavor` names.

    An Electron app is updated like any other; naming the native app also quits and reopens it (`restart`).

    Interrupted installations require explicit install repair. No recovery, migration or adoption is performed.

    Raises:
        DesktopInstallationError: If ownership, binding or the requested release cannot be verified.
        UpdateRestartDeferredError: If the owned app cannot quit before the deadline.
    """
    _check_platform()
    platform_flavor(flavor, "darwin")
    home = (home or Path.home()).resolve(strict=True)
    config = home / ".config" / "heinzel"
    bundle, record = _owned(home, config)

    def verify() -> None:
        if _owned(home, config) != (bundle, record):
            _reject("The installed app changed during the update.")

    with _locked_config(home, reporter):
        verify()
        if _update_is_current(record, executable, version):
            return "current"
        _verify_executable(executable)
        opened = False
        expected = record
        primary: BaseException | None = None

        def committed(candidate: _Receipt) -> None:
            nonlocal expected
            expected = candidate

        try:
            if (restart or (flavor is not None and record.flavor == "electron")) and is_open(bundle):
                verify()
                _quit_for_update(bundle)
                opened = True
            verify()
            return _install_release(
                version,
                executable,
                bundle,
                config,
                record,
                reporter,
                keep_quarantine=keep_quarantine,
                guard=verify,
                committed=committed,
            )
        except BaseException as exc:
            primary = exc
            raise
        finally:
            if opened and reopen is not None:
                try:
                    _reopen_owned(home, config, bundle, expected, reopen)
                except Exception as exc:
                    if primary is None:
                        raise
                    primary.add_note(f"The desktop was not reopened: {exc}")


def _verify_executable(executable: Path) -> None:
    """Reject an unusable bound executable before any quit or release download."""
    if not executable.is_absolute() or not executable.is_file() or not os.access(executable, os.X_OK):
        _reject("The bound Heinzel executable is missing or is not executable.")


def _quit_for_update(bundle: Path) -> None:
    gone = quit_app(bundle)
    if gone is None:
        reason = "The app refused to quit."
        raise UpdateRestartDeferredError(reason, say.restart_refused())
    if not gone or not ended(bundle):
        reason = "The app did not quit in time."
        raise UpdateRestartDeferredError(reason, say.restart_deferred(QUIT_SECONDS))


def _reopen_owned(home: Path, config: Path, bundle: Path, expected: _Receipt, reopen: Callable[[Path], None]) -> None:
    if _owned(home, config) != (bundle, expected):
        _reject("The installed app changed before reopening.")
    reopen(bundle)


def _update_is_current(record: _Receipt, executable: Path, version: str) -> bool:
    if record.executable != str(executable):
        _reject("The app belongs to a different Heinzel executable.")
    if not VERSION.fullmatch(version):
        _reject("This Heinzel version is not a published desktop release.")
    return _version_parts(record.release) > _version_parts(version) or (
        record.release == version and record.flavor == "swift"
    )
