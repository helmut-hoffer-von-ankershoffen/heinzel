"""A completed handover's request is history, not a gate, for an install or a removal of the tool.

Every completed update leaves `handover-request.json` with the matching `handover-observation.json`. Only a request the
daemon has not answered yet blocks: replacing the tool below it would leave a request no tick could answer truthfully.
"""

__lazy_modules__ = [
    "heinzel.modules.system.daemon._handover_answer",
    "heinzel.modules.system.daemon._handover_files",
    "heinzel.modules.system.daemon._uninstall_history",
    "heinzel.modules.system.daemon._units",
]

import secrets
import shlex
from typing import TYPE_CHECKING

from heinzel.modules.system.daemon._handover_answer import REQUEST, handover_answered
from heinzel.modules.system.daemon._handover_files import safely_absent
from heinzel.modules.system.daemon._uninstall_history import UninstallHistory
from heinzel.modules.system.daemon._units import SYSTEMD_NAME

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


class SettledHandover:
    """What an install or removal does with the last handover of DaemonService; its state lives on the service."""

    if TYPE_CHECKING:
        _platform: str
        _uid: Callable[[], int]
        state_dir: Path

        def _capture_install_files(self) -> dict[Path, bytes | None]: ...
        def _handover_marker_valid(self, recorded: dict[str, str | int], *, polled: bool = False) -> bool: ...
        def _read_state(self, name: str) -> dict[str, str | int]: ...
        def _unit_paths(self) -> list[Path]: ...

    def _handover_settled(self) -> bool:
        """Whether no handover request waits for the daemon: there is none, or the daemon answered it."""
        return safely_absent(self.state_dir / REQUEST) or handover_answered(self.state_dir)

    def _unsettled_advice(self, retry: str = "stop it again and retry") -> str:
        """What to do about a request the daemon has not answered; `retry` is the refused step."""
        path = self.state_dir / REQUEST
        units = self._unit_paths()
        if not all(unit.exists() for unit in units):
            aside = shlex.join(["mv", str(path), str(path.with_suffix(".unanswered"))])
            return f"No daemon is installed that could answer {path}. Move it aside with `{aside}`, then retry."
        start = (
            f"launchctl bootstrap gui/{self._uid()} {shlex.quote(str(units[0]))}"
            if self._platform == "darwin"
            else f"systemctl --user start {SYSTEMD_NAME}.timer"
        )
        resume = "" if safely_absent(self.state_dir / "paused") else "Run `hz system daemon resume`: it is paused. "
        return (
            f"The daemon has not confirmed the last update yet ({path}). {resume}If it is not loaded, start it with "
            f"`{start}`. Wait until `hz system daemon status` shows no version mismatch, then {retry}."
        )

    def _retire_settled_handover(self) -> None:
        """Archive an answered handover that no longer describes what is installed, after a verified install.

        A request without a valid observation would refuse the next `daemon install` or `restart`. An install that
        left tool and daemon as they were keeps the request: it still holds.

        Raises:
            HeinzelError: If the evidence changed before it was archived.
            OSError: If the archive can't be written durably.
        """
        if safely_absent(self.state_dir / REQUEST) or self._handover_marker_valid(self._read_state("install.json")):
            return
        if not handover_answered(self.state_dir):
            return  # an orphaned change's own newer request: its recovery decides
        history = UninstallHistory.capture(self.state_dir, self._capture_install_files())
        # A name of its own: a kill in here leaves a folder that the next attempt must not run into.
        history.archive(self.state_dir / f"reinstall-{secrets.token_hex(32)}")
