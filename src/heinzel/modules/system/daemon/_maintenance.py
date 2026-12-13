"""Public host-manager port backed by the daemon's existing fixed session authority."""

__lazy_modules__ = [
    "heinzel.modules.system.daemon._service",
]

import subprocess

from heinzel import Kernel
from heinzel.kernel import HostServiceManager
from heinzel.modules.system.daemon._service import DaemonService


class SystemHostServiceManager(HostServiceManager):
    """Construction reads only the user profile and local installation, never account/provider services."""

    def __init__(self, kernel: Kernel) -> None:
        self.service = DaemonService.for_user(kernel)

    def command(self, arguments: list[str]) -> subprocess.CompletedProcess[str]:
        """Retain the existing fixed executable, bounded output and before/after UID/session/bus checks."""
        return self.service.owned_manager_command(arguments)

    def inspect(self, arguments: list[str]) -> subprocess.CompletedProcess[str]:
        """Read one job of this user's gui domain from any of its sessions (SSH too); anything else as `command`."""
        # A published DaemonService class still in memory during an update has no inspection: desktop-only read.
        return getattr(self.service, "owned_manager_inspection", self.service.owned_manager_command)(arguments)
