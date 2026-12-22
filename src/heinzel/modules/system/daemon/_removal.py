"""Guard daemon uninstall and offline package removal using the owned service files."""

__lazy_modules__ = [
    "heinzel.modules.system.daemon._handover_files",
    "heinzel.modules.system.daemon._manager_commands",
    "heinzel.modules.system.daemon._mutation_scope",
    "heinzel.modules.system.daemon._ownership",
    "heinzel.modules.system.daemon._recovery_files",
    "heinzel.modules.system.daemon._runtime",
    "heinzel.modules.system.daemon._uninstall_history",
    "heinzel.modules.system.daemon._units",
]

import os
import secrets
from collections.abc import Callable, Generator
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING

from heinzel import HeinzelError
from heinzel.kernel import Installation, MaintenanceLocks, private_directory, private_lock
from heinzel.kernel.install._tool_uninstall import OwnedFile, owned_file, remove_owned_file
from heinzel.modules.system.daemon._handover_files import safely_absent as _safely_absent
from heinzel.modules.system.daemon._manager_commands import STOPPING, booted_out
from heinzel.modules.system.daemon._mutation_scope import DaemonRemoval
from heinzel.modules.system.daemon._ownership import ManagerState, tick_environment
from heinzel.modules.system.daemon._recovery_files import recovery_file, rename_exclusive
from heinzel.modules.system.daemon._runtime import fsync_dir
from heinzel.modules.system.daemon._settled_handover import SettledHandover
from heinzel.modules.system.daemon._uninstall_history import UninstallHistory
from heinzel.modules.system.daemon._units import LABEL, SYSTEMD_NAME

if TYPE_CHECKING:
    import subprocess


class OfflineRemoval(SettledHandover):
    """Removal operations for DaemonService; its state lives on the service."""

    if TYPE_CHECKING:
        _platform: str
        _profile: dict[str, str]
        _quiescence_installation: Installation | None
        _quiescence_problem: str
        _uid: Callable[[], int]
        state_dir: Path

        def _capture_install_files(self) -> dict[Path, bytes | None]: ...
        def _handover_marker_valid(self, recorded: dict[str, str | int], *, polled: bool = False) -> bool: ...
        def _handover_pending(self) -> bool: ...
        def _mutation_token_matches(self, token: str, name: str = "mutation-pending.json") -> bool: ...
        def _read_state(self, name: str) -> dict[str, str | int]: ...
        def _quiescent_snapshot(
            self,
            binary: Path,
            token: str | None = None,
            *,
            gate: Path | None = None,
            compatibility_gates: tuple[Path, ...] = (),
        ) -> bool: ...
        def _unit_paths(self) -> list[Path]: ...
        def owned_manager_command(self, command: list[str]) -> subprocess.CompletedProcess[str]: ...
        def owned_manager_state(self, binary: Path) -> ManagerState: ...
        def owned_unit_state(self, binary: Path, *, allow_absent: bool = False) -> bool: ...

    def _capture_uninstall_history(self, before: dict[Path, bytes | None]) -> UninstallHistory | None:
        history = None
        if not _safely_absent(self.state_dir / "handover-request.json"):
            history = UninstallHistory.capture(self.state_dir, before)
        if not self._handover_marker_valid(self._read_state("install.json")):
            # Without its request a reinstall archived the handover; a restart then records the daemon anew.
            step = "hz system daemon restart" if history is None else "hz system doctor fix"
            msg = (
                "The previous handover cannot be verified; its files were retained before uninstalling. "
                f"Run `{step}`, then uninstall again."
            )
            raise HeinzelError(msg)
        return history

    def _archive_uninstall_history(self, history: UninstallHistory | None, token: str) -> None:
        if not self._mutation_token_matches(token, "handover-pending.json"):
            msg = "The daemon removal writer changed; its files and pending gate were retained."
            raise HeinzelError(msg)
        if history is not None:
            history.archive(self.state_dir / f"uninstall-{token}")
        elif not _safely_absent(self.state_dir / "handover-request.json"):
            msg = "A handover appeared during uninstall; its files and pending gate were retained."
            raise HeinzelError(msg)

    def _remove_install_files(self, before: dict[Path, bytes | None]) -> list[Path]:
        removed: list[Path] = []
        expected = dict(before)
        for path, payload in before.items():
            if self._capture_install_files() != expected:
                msg = "The owned daemon files changed during removal; explicit recovery is required."
                raise HeinzelError(msg)
            if payload is not None:
                path.unlink()
                fsync_dir(path.parent)
                if path.name != "install.json":
                    removed.append(path)
            expected[path] = None
        return removed

    def _request_stop(self, command: list[str]) -> bool:
        """Ask the manager to stop the owned daemon, and wait until it is gone; whether the manager took the request.

        `systemctl` answers once the unit stopped. `launchctl bootout` answers at once, while the job may drain for up
        to its exit timeout. The wait is bounded and proves nothing: the caller reads the manager's state after it.
        """
        result = self.owned_manager_command(command)
        if self._platform != "darwin":
            return result.returncode == 0
        accepted = result.returncode in STOPPING
        if accepted:
            booted_out(self.owned_manager_command, command[2])
        return accepted

    def _offline_probe(self, command: list[str]) -> str | None:
        result = self.owned_manager_command(command)
        if result.returncode != 0:
            return None
        return result.stdout

    def _offline_files(self, binary: Path) -> list[OwnedFile]:
        if not self.owned_unit_state(binary, allow_absent=True):
            msg = "The daemon's service files are foreign or changed; they were left unchanged."
            raise HeinzelError(msg)
        if not self._handover_settled():
            msg = f"Nothing was stopped or removed. {self._unsettled_advice('retry')}"
            raise HeinzelError(msg)
        # An answered handover is about the tool and unit removed here; left alone it would hold the next install.
        paths = [*self._unit_paths(), self.state_dir / "install.json", self.state_dir / "handover-request.json"]
        return [owned_file(path) for path in paths if os.path.lexists(path)]

    def _offline_archives(self, files: list[OwnedFile]) -> dict[Path, Path]:
        """Where an answered handover goes with its install marker, as `daemon uninstall` keeps them; else nothing."""
        kept = {file.path for file in files if file.path.parent == self.state_dir}
        if self.state_dir / "handover-request.json" not in kept:
            return {}
        folder = self.state_dir / f"uninstall-{secrets.token_hex(32)}"
        return {path: folder / path.name for path in kept}

    def _offline_stop(
        self,
        binary: Path,
        files: list[OwnedFile],
        state: ManagerState,
        token: str,
        *,
        fence: tuple[Path | None, tuple[Path, ...]] = (None, ()),
    ) -> None:
        gate, compatibility_gates = fence
        if any(owned_file(file.path) != file for file in files) or self.owned_manager_state(binary) != state:
            msg = "The daemon changed before stopping; it was left unchanged."
            raise HeinzelError(msg)
        if state.registered:
            command = (
                ["/bin/launchctl", "bootout", f"gui/{self._uid()}/{LABEL}"]
                if self._platform == "darwin"
                else [
                    "/usr/bin/systemctl",
                    "--user",
                    "disable",
                    "--now",
                    f"{SYSTEMD_NAME}.timer",
                    f"{SYSTEMD_NAME}.service",
                ]
            )
            if not self._request_stop(command):
                msg = "The owned daemon could not be stopped; its files and installation were retained."
                raise HeinzelError(msg)
        if not self._quiescent_snapshot(binary, token, gate=gate, compatibility_gates=compatibility_gates):
            msg = (
                f"The daemon is not proven quiescent; the installation was retained. {self._quiescence_problem} "
                "Inspect its local service manager."
            )
            raise HeinzelError(msg)

    def _offline_manager_units(self, binary: Path, files: list[OwnedFile]) -> dict[str, dict[str, object]]:
        from heinzel.modules.system.daemon._units import TICK  # noqa: PLC0415 - shared fixed argv

        if self._platform != "linux" or not files:
            return {}
        service, timer = self._unit_paths()
        executable = binary / "hz"
        environment = tick_environment(executable, self._profile)
        return {
            service.name: {
                "fragment": str(service),
                "program": str(executable),
                "arguments": f"{executable} {' '.join(TICK)}",
                "environment": environment,
                "directory": environment["HOME"],
            },
            timer.name: {"fragment": str(timer), "triggers": service.name, "disabled": True},
        }

    @contextmanager
    def offline_removal_guard(
        self,
        binary: Path,
        *,
        locks: MaintenanceLocks | None = None,
        gate: Path | None = None,
        compatibility_gates: tuple[Path, ...] = (),
    ) -> Generator[DaemonRemoval]:
        """Hold daemon lifecycle/tick authority while a durable coordinator stops and removes one tool.

        Yields:
            Captured owned definitions and separate stop/final-cleanup actions.

        Raises:
            HeinzelError: If ownership, quiescence or final cleanup cannot be established.
            OSError: If physical local authority cannot be inspected.
        """
        lifecycle, tick = self.state_dir / "lifecycle.lock", self.state_dir / "tick.lock"
        with (
            locks.guard(lifecycle) if locks is not None else private_lock(lifecycle),
            locks.guard(tick) if locks is not None else private_lock(tick),
        ):
            if self._handover_pending():
                msg = "A Heinzel lifecycle change requires recovery; nothing was uninstalled."
                raise HeinzelError(msg)
            files = self._offline_files(binary)
            state = self.owned_manager_state(binary)
            archives = self._offline_archives(files)

            def stop(token: str) -> None:
                self._offline_stop(binary, files, state, token, fence=(gate, compatibility_gates))

            def finish() -> None:
                if self._quiescence_installation is None or not _safely_absent(self._quiescence_installation.prefix):
                    msg = "The Heinzel tool removal is incomplete; its stopped service files were retained."
                    raise HeinzelError(msg)
                for captured in files:
                    if (target := archives.get(captured.path)) is None:
                        remove_owned_file(captured)
                    elif (record := recovery_file(captured.path)).content == captured.content:
                        private_directory(target.parent)
                        rename_exclusive(captured.path, target, expected_source=record)
                    else:
                        msg = "The daemon handover changed during removal; its files were retained."
                        raise HeinzelError(msg)
                if (
                    self._platform == "linux"
                    and self._offline_probe(["/usr/bin/systemctl", "--user", "daemon-reload"]) is None
                ):
                    msg = "Heinzel was removed, but the user manager needs a local reload; user data was kept."
                    raise HeinzelError(msg)

            yield DaemonRemoval(tuple(files), stop, finish, self._offline_manager_units(binary, files), archives)
