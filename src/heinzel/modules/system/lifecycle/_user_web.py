"""The web service of the person at this computer: their user scope and the installation's own verified uv and hz."""

__lazy_modules__ = [
    "heinzel.modules.system.lifecycle",
    "heinzel.modules.system.lifecycle._installation_check",
    "heinzel.modules.system.lifecycle._profile",
    "heinzel.modules.system.lifecycle._recovery_launcher",
]

import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from heinzel import Config, HeinzelError, Kernel, Settings
from heinzel.kernel import HostServiceManager, Installation, boot
from heinzel.modules.system.lifecycle import _adapter_launchd as launchd
from heinzel.modules.system.lifecycle import _adapter_systemd as systemd
from heinzel.modules.system.lifecycle._installation_check import InstallationVerifier
from heinzel.modules.system.lifecycle._profile import installation_overrides, user_profile
from heinzel.modules.system.lifecycle._recovery_launcher import interpreter

if TYPE_CHECKING:
    from heinzel.modules.system.lifecycle._service import WebService


def user_web_service(cls: "type[WebService]", kernel: Kernel) -> "WebService":
    """`WebService.for_user`: user scope and the current installation's verified stable uv bin entry point.

    Raises:
        HeinzelError: If the selected standard tool or fixed user-manager authority cannot be verified.
    """
    config = Config.load(Path.home())
    settings = config.settings(Settings, "hz")
    if not settings.state_dir.is_absolute():
        msg = "Persistent web availability requires an absolute hz.state_dir in your user configuration."
        raise HeinzelError(msg)
    installation = kernel.resolve(Installation)
    _store, binary = installation.tool_destination()
    uv = installation.prefix / "bin/uv"
    manager = boot(builtin_only=True, cwd=Path.home(), maintenance=True).resolve_builtin_service(
        HostServiceManager, "system.daemon"
    )
    service = cls(
        settings.state_dir,
        Path.home(),
        binary / "hz",
        prefix=installation.prefix.resolve(strict=True),
        uv=uv,
        runner=lambda command: manager.command(list(command)),
        which=lambda name: launchd.PATH if name == launchd.MANAGER else systemd.PATH,
        profile=user_profile(config, settings, Path.home(), installation.prefix.resolve(strict=True), binary / "hz"),
        unsupported=installation_overrides(config),
        repair=installation.clear_stale_startup_pending,
        recovery=interpreter(installation.prefix),
        verify=InstallationVerifier(installation, binary / "hz", uv),
    )
    # Set after construction, never as a keyword: during `hz system update` the published WebService class still in
    # memory gets this function from the new file, and an unknown keyword would break the update. An old manager
    # class in memory has no `inspect`; it then keeps the desktop-only read.
    inspect: Callable[[list[str]], subprocess.CompletedProcess[str]] = getattr(manager, "inspect", manager.command)

    def inspector(command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        return inspect(list(command))

    service.inspector = inspector
    return service
