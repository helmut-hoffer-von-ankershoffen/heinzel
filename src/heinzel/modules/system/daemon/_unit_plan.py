"""Which unit files and service manager commands an install writes and runs, per platform and mode (ADR 0020, 0169).

A mixin of DaemonService: its state lives on the service.
"""

__lazy_modules__ = [
    "heinzel.modules.system.daemon._ownership",
    "heinzel.modules.system.daemon._units",
]

from pathlib import Path
from typing import TYPE_CHECKING

from heinzel import HeinzelError
from heinzel.modules.system.daemon._ownership import ManagerState
from heinzel.modules.system.daemon._units import (
    LABEL,
    MODES,
    SYSTEMD_NAME,
    launchd_plist,
    plist_path,
    released_systemd_services,
    systemd_paths,
    systemd_resident_timer,
    systemd_service,
    systemd_timer,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from heinzel.modules.system.daemon._models import DaemonSettings


class UnitPlan:
    """The unit paths, unit files and install commands of DaemonService, and the mode it is installed in."""

    if TYPE_CHECKING:
        _platform: str
        _uid: Callable[[], int]
        _daemon: DaemonSettings
        _profile: dict[str, str]
        unit_dir: Path
        log_path: Path

        def _read_state(self, name: str) -> dict[str, str | int]: ...

    def _install_commands(self, previous: ManagerState, wanted: ManagerState, mode: str = "tick") -> list[list[str]]:
        if self._platform == "darwin":
            return [
                *([["/bin/launchctl", "bootout", f"gui/{self._uid()}/{LABEL}"]] if previous.registered else []),
                *(
                    [["/bin/launchctl", "bootstrap", f"gui/{self._uid()}", str(plist_path(self.unit_dir))]]
                    if wanted.registered
                    else []
                ),
            ]
        timer = f"{SYSTEMD_NAME}.timer"
        service = f"{SYSTEMD_NAME}.service"
        return [
            ["/usr/bin/systemctl", "--user", "daemon-reload"],
            ["/usr/bin/systemctl", "--user", "enable" if wanted.enabled else "disable", timer],
            ["/usr/bin/systemctl", "--user", "restart" if wanted.active else "stop", timer],
            # The resident supervisor drains on the restart's SIGTERM and starts again with the new definition.
            *(
                [["/usr/bin/systemctl", "--user", "restart" if wanted.active else "stop", service]]
                if mode == "resident"
                else []
            ),
        ]

    def _unit_paths(self) -> list[Path]:
        if self._platform == "darwin":
            return [plist_path(self.unit_dir)]
        if self._platform == "linux":
            return list(systemd_paths(self.unit_dir))
        msg = f"The daemon supports macOS (launchd) and Linux (systemd), not {self._platform}."
        raise HeinzelError(msg)

    def _wanted_mode(self) -> str:
        """The mode a restart or update installs: what was chosen, else the setting (a 0.9.58 or older install)."""
        recorded = self._read_state("install.json").get("mode")
        return str(recorded) if recorded in MODES else self._daemon.mode

    def _mode(self) -> str:
        """How the installed service runs: `resident` when the install record says so, else `tick` (ADR 0169)."""
        return "resident" if self._read_state("install.json").get("mode") == "resident" else "tick"

    def _unit_files(self, executable: Path, minutes: int, mode: str | None = None) -> dict[Path, str]:
        paths = self._unit_paths()
        resident = (mode or self._mode()) == "resident"
        if self._platform == "darwin":
            return {
                paths[0]: launchd_plist(executable, minutes, self.log_path.parent, self._profile, resident=resident)
            }
        return {
            paths[0]: systemd_service(executable, self._profile, resident=resident),
            paths[1]: systemd_resident_timer() if resident else systemd_timer(minutes),
        }

    def _released_unit_files(self, executable: Path) -> dict[Path, set[str]]:
        """Older releases' exact unit texts for this executable and profile, accepted as owned so upgrades work."""
        if self._platform != "linux":
            return {}
        service = self._unit_paths()[0]
        return {service: released_systemd_services(executable, self._profile, resident=self._mode() == "resident")}
