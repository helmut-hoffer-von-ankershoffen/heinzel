"""The daemon's quiescence: proof that no unit runs or is queued before an install or removal touches it."""

__lazy_modules__ = [
    "heinzel.modules.system.daemon._abandoned_mutation",
    "heinzel.modules.system.daemon._handover_files",
    "heinzel.modules.system.daemon._left_copy",
    "heinzel.modules.system.daemon._manager_commands",
    "heinzel.modules.system.daemon._mutation_scope",
    "heinzel.modules.system.daemon._ownership",
    "heinzel.modules.system.daemon._recovery_files",
    "heinzel.modules.system.daemon._runtime",
    "heinzel.modules.system.daemon._standard_install",
    "heinzel.modules.system.daemon._units",
]

import json
import os
import re
import secrets
import stat
import subprocess
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager, suppress
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

from heinzel import HeinzelError
from heinzel.kernel import Installation, ProcessOutcome, host_maintenance_gate, private_read
from heinzel.modules.system.daemon._abandoned_mutation import (
    Evidence,
    Orphan,
    find_orphan,
    marker_token_matches,
    retire_orphan,
)
from heinzel.modules.system.daemon._handover_files import (
    safely_absent as _safely_absent,
)
from heinzel.modules.system.daemon._handover_files import (
    verified_handover_file as _open_verified_handover_file,
)
from heinzel.modules.system.daemon._left_copy import left_copy, retire_copy
from heinzel.modules.system.daemon._manager_commands import (
    launchctl_quiescent_output as _launchctl_quiescent_output,
)
from heinzel.modules.system.daemon._manager_commands import (
    launchctl_records as _launchctl_records,
)
from heinzel.modules.system.daemon._manager_commands import (
    systemd_quiescent_unit as _systemd_quiescent_unit,
)
from heinzel.modules.system.daemon._mutation_scope import CONSTRAINTS, added_by
from heinzel.modules.system.daemon._ownership import (
    ManagerState,
    launchd_owned,
    profile_digest,
    systemd_owned,
    tick_environment,
)
from heinzel.modules.system.daemon._recovery_files import RecoveryFile, recovery_file
from heinzel.modules.system.daemon._runtime import held, lock
from heinzel.modules.system.daemon._standard_install import (
    STANDARD,
    interrupted_standard,
    standard_record,
    standard_unchanged,
)
from heinzel.modules.system.daemon._units import (
    LABEL,
    PLATFORMS,
    SERVE,
    SYSTEMD_NAME,
    TICK,
    plist_path,
    systemd_paths,
)
from heinzel.services.install._reinstall_advice import repair_command, tool_version

if TYPE_CHECKING:
    from datetime import datetime

GUI_PRINT_ARGUMENTS = 3  # `/bin/launchctl print gui/UID/LABEL`


class DesktopSessionError(HeinzelError):
    """The manager refused only because this process is in another session of the same user (SSH)."""

    outside_desktop_session = True
    """Read by `getattr`: the caller may be a module of the hz that ran before the update."""


def _gui_login_handle(output: str, uid: int) -> str | None:
    """The login handle in `launchctl print gui/UID`, only when it describes this user's own desktop login.

    The facts stand before the first service; a service's name or environment can never supply one. Anything missing,
    repeated or nested elsewhere is unknown.
    """
    lines = output.splitlines()
    if not lines or lines[0] != f"gui/{uid} = {{" or "\tservices = {" not in lines:
        return None
    head = lines[1 : lines.index("\tservices = {")]
    facts = [line for line in head if re.match(r"\t(type|session|handle) = ", line)]
    handle = next((line.removeprefix("\thandle = ") for line in facts if line.startswith("\thandle = ")), "")
    if sorted(facts) != sorted(["\ttype = login", "\tsession = Aqua", f"\thandle = {handle}"]) or not re.fullmatch(
        r"[0-9]+", handle
    ):
        return None
    if head.count("\tsecurity context = {") != 1:
        return None
    context = head[head.index("\tsecurity context = {") + 1 :]
    if "\t}" not in context or f"\t\tuid = {uid}" not in context[: context.index("\t}")]:
        return None
    return handle


class QuiescenceChecks:
    """Quiescence and recovery checks of DaemonService; their state lives on the service."""

    if TYPE_CHECKING:
        _clock: Callable[[], datetime]
        _host_boot_evidence: Callable[[], tuple[str | None, int | None]]
        _linux_manager_identity: Callable[[], tuple[int, ...] | None]
        _platform: str
        _profile: dict[str, str]
        _quiescence_advice: str | None
        _quiescence_installation: Installation | None
        _quiescence_probe: Callable[[list[str]], ProcessOutcome]
        _quiescence_problem: str
        _uid: Callable[[], int]

        def _recover_abandoned_mutation_locked(self) -> Path | None: ...
        def _recover_abandoned_gates_locked(self) -> None: ...

        state_dir: Path
        unit_dir: Path

        def _handover_pending(self) -> bool: ...
        def _handover_settled(self) -> bool: ...
        def _retire_settled_handover(self) -> None: ...
        def _unsettled_advice(self, retry: str = ...) -> str: ...
        def _handover_signature(self, marker_override: bytes | None = None) -> str: ...
        @contextmanager
        def _lifecycle_writer(self) -> Generator[None]: ...
        def _read_state(self, name: str) -> dict[str, str | int]: ...
        def _unit_files(self, executable: Path, minutes: int, mode: str | None = None) -> dict[Path, str]: ...
        def _unit_paths(self) -> list[Path]: ...
        def _write_state(self, name: str, data: dict[str, str | int]) -> None: ...

    def lifecycle_busy(self) -> bool:
        """Whether a tick or another writer currently holds lifecycle authority."""
        return held(self.state_dir / "lifecycle.lock")

    def _mutation_token_matches(self, token: str, name: str = "mutation-pending.json") -> bool:
        try:
            with _open_verified_handover_file(self.state_dir / name) as handle:
                info = os.fstat(handle.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
                    return False
                raw = handle.read(256)
                if name == "mutation-pending.json":
                    return marker_token_matches(raw, token)
                return raw == (json.dumps({"token": token}, indent=2) + "\n").encode()
        except (OSError, HeinzelError):
            return False

    def _quiescence_target(self, binary: Path) -> bool:
        installation = self._quiescence_installation
        if installation is None or installation.prefix.name != "heinzel" or binary.is_relative_to(installation.prefix):
            return False
        prefix = installation.prefix
        store = prefix.parent
        try:
            for path in (store, binary):
                info = path.lstat()
                if (
                    not path.is_absolute()
                    or path.resolve(strict=True) != path
                    or not stat.S_ISDIR(info.st_mode)
                    or info.st_uid != os.getuid()
                    or info.st_mode & 0o022
                ):
                    return False
            if _safely_absent(prefix):
                return all(_safely_absent(binary / name) for name in ("hz", "heinzel", "hz-install"))
            info = prefix.lstat()
            if (
                not stat.S_ISDIR(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_mode & 0o022
                or prefix.resolve(strict=True) != prefix
            ):
                return False
            installation.verify_tool_destination(store, binary)
        except (OSError, HeinzelError):
            return False
        else:
            return True

    def owned_manager_command(self, command: list[str], *, handover: bool = False) -> subprocess.CompletedProcess[str]:
        """Use only the fixed, bounded manager in this verified user session, before and after the request.

        On macOS that is the desktop session. Only the `handover` of a verified package change may also read or restart
        exactly this daemon's job from the user's other sessions (SSH), while the same desktop login is proven before
        and after the request. Every other caller refuses there at its first read, before it writes a gate.

        Raises:
            HeinzelError: If manager authority changes or the request cannot be observed completely.
            DesktopSessionError: If only this process's session (SSH) stands in the way.
        """
        expected = "/bin/launchctl" if self._platform == "darwin" else "/usr/bin/systemctl"
        if self._platform not in PLATFORMS or not command or command[0] != expected:
            msg = "The daemon request is not addressed to the fixed local user manager."
            raise HeinzelError(msg)
        identity = self._manager_identity(command, handover=handover)
        if identity is None:
            # A handover's restart follows the package change, so there something was changed.
            kept = (
                "the daemon was not asked to restart" if handover and "kickstart" in command else "nothing was changed"
            )
            msg = f"The daemon's user service manager cannot be verified; {kept}."
            if self._outside_desktop_session():
                msg = (
                    "hz's background service belongs to the desktop session. Run this in a terminal on that Mac; "
                    f"{kept}."
                )
                raise DesktopSessionError(msg)
            raise HeinzelError(msg)
        result = self._quiescence_probe(command)
        if (
            self._manager_identity(command, handover=handover) != identity
            or result.truncated
            or result.returncode is None
        ):
            msg = "The daemon manager request is uncertain; inspect its actual state before retrying."
            raise HeinzelError(msg)
        return subprocess.CompletedProcess(command, result.returncode, result.stdout, result.stderr)

    def owned_handover_command(self, command: list[str]) -> subprocess.CompletedProcess[str]:
        """`owned_manager_command` for the handover of a verified package change, the only one SSH may serve."""
        return self.owned_manager_command(command, handover=True)

    def _manager_identity(self, command: list[str], *, handover: bool) -> tuple[int, ...] | str | None:
        """The verified manager session that may serve `command`, to compare before and after; None when unproven."""
        if self._platform == "linux":
            return self._linux_manager_identity()
        if self._mac_session_verified():
            return "Aqua"
        return self._mac_login_identity() if handover and self._own_job_request(command) else None

    def _own_job_request(self, command: list[str]) -> bool:
        """Whether `command` only reads or restarts exactly this daemon's job, named in this user's gui domain."""
        job = f"gui/{self._uid()}/{LABEL}"
        return command[1:] in (["print", job], ["kickstart", job], ["kickstart", "-k", job])

    def _mac_login_identity(self) -> str | None:
        """The handle of this user's desktop login, read from another session of the same user; None when unproven."""
        if not self._mac_user_verified():
            return None
        try:
            result = self._quiescence_probe(["/bin/launchctl", "print", f"gui/{self._uid()}"])
        except (OSError, ValueError, HeinzelError):
            return None
        if result.returncode != 0 or result.truncated:
            return None
        return _gui_login_handle(result.stdout, self._uid())

    def owned_manager_inspection(self, command: list[str]) -> subprocess.CompletedProcess[str]:
        """Read one job of this user's gui domain from any of the user's sessions; anything else is a command.

        `launchctl print gui/UID/LABEL` names its domain itself, so over SSH (session `Background`) it reads the same
        desktop job; `list` answers for the caller's own session, so it and every change keep the stricter checks of
        `owned_manager_command`.

        Raises:
            HeinzelError: If the request is not a gui-domain read of this user, or launchd serves another user.
        """
        if self._platform != "darwin" or not self._gui_inspection(command):
            return self.owned_manager_command(command)
        if not self._mac_user_verified():
            msg = "The daemon's user service manager cannot be verified; nothing was changed."
            raise HeinzelError(msg)
        result = self._quiescence_probe(command)
        if not self._mac_user_verified() or result.truncated or result.returncode is None:
            msg = "The daemon manager request is uncertain; inspect its actual state before retrying."
            raise HeinzelError(msg)
        return subprocess.CompletedProcess(command, result.returncode, result.stdout, result.stderr)

    def _gui_inspection(self, command: list[str]) -> bool:
        """Whether `command` is exactly `/bin/launchctl print gui/UID/LABEL` for this user."""
        return (
            len(command) == GUI_PRINT_ARGUMENTS
            and command[0] == "/bin/launchctl"
            and command[1] == "print"
            and re.fullmatch(rf"gui/{self._uid()}/[A-Za-z0-9][A-Za-z0-9.-]*", command[2]) is not None
        )

    def _mac_user_verified(self) -> bool:
        """Whether launchd serves this user, in any of its sessions (the desktop, or SSH as `Background`)."""
        try:
            result = self._quiescence_probe(["/bin/launchctl", "manageruid"])
        except (OSError, ValueError, HeinzelError):
            return False
        return result.returncode == 0 and not result.truncated and result.stdout.strip() == str(self._uid())

    def owned_unit_state(self, binary: Path, *, allow_absent: bool = False) -> bool:
        """Whether exact safe files, receipt, profile and tool authority agree; absence is explicit."""
        present = not all(_safely_absent(path) for path in (*self._unit_paths(), self.state_dir / "install.json"))
        return (present or allow_absent) and self._quiescence_unit_state(binary)

    def owned_manager_state(self, binary: Path, *, inspection: bool = False, handover: bool = False) -> ManagerState:
        """Observe an owned registration and activation, or verified absence, with its current tick PID.

        With `inspection` (status only) a loaded job is read from any session of this user, SSH included; absence
        still needs the desktop session, whose `list` is the only complete evidence of it. With `handover` (a verified
        package change only) the loaded job is read as `owned_manager_command` allows it.

        Raises:
            HeinzelError: If files, manager argv/profile or user-session authority cannot be verified.
        """
        if not self.owned_unit_state(binary, allow_absent=True):
            msg = "The daemon files belong to another profile or were changed; nothing was changed."
            raise HeinzelError(msg)
        executable = binary / "hz"
        environment = tick_environment(executable, self._profile)
        if self._platform == "darwin":
            read = self.owned_manager_inspection if inspection else self.owned_manager_command
            if handover:
                read = self.owned_handover_command
            result = read(["/bin/launchctl", "print", f"gui/{self._uid()}/{LABEL}"])
            if result.returncode != 0:
                records = self.owned_manager_command(["/bin/launchctl", "list"])
                listing = _launchctl_records(records.stdout) if records.returncode == 0 else None
                if listing is None or LABEL in listing:
                    msg = "The daemon's manager registration is unknown; nothing was changed."
                    raise HeinzelError(msg)
                return ManagerState(registered=False, active=False, enabled=False)
            state = launchd_owned(
                result.stdout, plist_path(self.unit_dir), executable, environment, self._loaded_arguments()
            )
        else:
            outputs: list[str] = []
            for unit in (f"{SYSTEMD_NAME}.service", f"{SYSTEMD_NAME}.timer"):
                result = self.owned_manager_command(
                    [
                        "/usr/bin/systemctl",
                        "--user",
                        "show",
                        unit,
                        "--property=Id,LoadState,FragmentPath,DropInPaths,ExecStart,Triggers,Environment,WorkingDirectory,ActiveState,UnitFileState,MainPID,ControlPID,Job",
                    ]
                )
                if result.returncode != 0:
                    msg = "The daemon's user manager unit cannot be inspected; nothing was changed."
                    raise HeinzelError(msg)
                outputs.append(result.stdout)
            state = systemd_owned(
                outputs[0], outputs[1], systemd_paths(self.unit_dir), executable, environment, self._loaded_arguments()
            )
        if state.registered and not self.owned_unit_state(binary):
            msg = "A daemon label is loaded without this profile's exact owned files; nothing was changed."
            raise HeinzelError(msg)
        return state

    def _arguments(self) -> tuple[str, ...]:
        """What the installed unit runs: the resident supervisor or the tick (ADR 0169)."""
        return SERVE if self._read_state("install.json").get("mode") == "resident" else TICK

    def _loaded_arguments(self) -> tuple[tuple[str, ...], ...]:
        """What a loaded job of this label and profile may run: either mode's command (ADR 0169).

        A switch between the tick and the resident service replaces the files before the manager reloads them, so the
        loaded job still runs the other mode's command meanwhile. Path, program, profile and the owned files decide.
        """
        installed = self._arguments()
        return (installed, TICK if installed == SERVE else SERVE)

    def _quiescence_unit_state(self, binary: Path) -> bool:
        paths = self._unit_paths()
        marker = self.state_dir / "install.json"
        absent = [_safely_absent(path) for path in paths]
        marker_absent = _safely_absent(marker)
        if all(absent) and marker_absent:
            return True
        if any(absent) or marker_absent or self._quiescence_installation is None:
            return False
        try:
            self._handover_signature()
            recorded = self._read_state("install.json")
            executable = binary / "hz"
            minutes = recorded.get("interval_minutes")
            if (
                recorded.get("profile") != profile_digest(self._profile)
                or recorded.get("executable") != str(executable)
                or recorded.get("platform") != self._platform
                or type(minutes) is not int
                or minutes <= 0
            ):
                return False
            # On macOS uv uninstall removes the tool environment and shims, retaining an owned stopped unit.
            # The enclosing snapshot still requires a trusted empty destination and actual manager absence.
            if self._platform != "darwin" or not _safely_absent(self._quiescence_installation.prefix):
                self._quiescence_installation.verify_tool_destination(
                    self._quiescence_installation.prefix.parent, binary
                )
            return all(path.read_text() == content for path, content in self._unit_files(executable, minutes).items())
        except (OSError, ValueError, HeinzelError):  # UnicodeError and a marker's impossible interval are ValueErrors
            return False

    def _recover_retained_unit(self, binary: Path) -> None:
        """Retain only a profile-bound owned stopped unit; unknown legacy definitions are never retired.

        A released byte format and a dead PID do not establish which profile or loaded job owns a fixed label.
        Recovery never bootouts, moves or deletes those definitions on the basis of that weaker evidence.
        """
        self._quiescence_advice = None
        if all(_safely_absent(path) for path in (*self._unit_paths(), self.state_dir / "install.json")):
            return
        self._quiescence_advice = (
            "The retained daemon definition or its profile cannot be verified. Inspect the user service manager, "
            "the selected configuration and existing unit before changing them; "
            "no definition was moved or unloaded."
        )
        if self.owned_unit_state(binary):
            self._quiescence_advice = None

    def _quiescent_snapshot(
        self,
        binary: Path,
        token: str | RecoveryFile | None = None,
        *,
        gate: Path | None = None,
        compatibility_gates: tuple[Path, ...] = (),
        orphan: Orphan | None = None,
    ) -> bool:
        self._quiescence_problem = "The selected installation destination could not be verified."
        if self._platform not in {"darwin", "linux"} or not self._quiescence_target(binary):
            return False
        # A reinstall that retires a dead owner's marker keeps it, and any request beside it, until it is verified.
        names = ("handover-pending.json", "mutation-pending.json")
        paths = [self.state_dir / name for name in (names[:1] if orphan else names)]
        settled = partial(self._transactions_settled, paths, orphan)

        def pending_valid() -> bool:
            if gate is not None:
                installation = self._quiescence_installation
                return (
                    installation is not None
                    and gate == host_maintenance_gate(installation.prefix)
                    and (
                        private_read(self.state_dir / "standard-install-pending.json")
                        == json.dumps({"token": token}, indent=2) + "\n"
                        if compatibility_gates == (self.state_dir / "standard-install-pending.json",)
                        else not compatibility_gates
                        and _safely_absent(self.state_dir / "standard-install-pending.json")
                    )
                    and private_read(gate) == json.dumps({"token": token}, indent=2) + "\n"
                )
            if self._quiescence_installation is not None and not _safely_absent(
                host_maintenance_gate(self._quiescence_installation.prefix)
            ):
                return False
            if token is None:
                return _safely_absent(self.state_dir / "standard-install-pending.json")
            return self._standard_matches(token, binary)

        self._quiescence_problem = "A previous daemon or installation transaction requires recovery."
        if not (pending_valid() and settled()):
            return False
        self._quiescence_problem = "The retained daemon unit or install receipt could not be verified."
        if not self._quiescence_unit_state(binary):
            return False
        if self._platform == "linux":
            return self._linux_quiescent_snapshot(binary, pending_valid, settled)
        if not self._mac_manager_absent():
            return False
        self._quiescence_problem = "The installation or daemon evidence changed during verification."
        return pending_valid() and settled() and self._quiescence_unit_state(binary) and self._quiescence_target(binary)

    def _mac_session_verified(self) -> bool:
        try:
            results = [
                self._quiescence_probe(command)
                for command in (["/bin/launchctl", "managername"], ["/bin/launchctl", "manageruid"])
            ]
        except (OSError, ValueError, HeinzelError):
            return False
        name, uid = results
        return (
            name.returncode == uid.returncode == 0
            and name.stdout.strip() == "Aqua"
            and uid.stdout.strip() == str(self._uid())
        )

    def _outside_desktop_session(self) -> bool:
        """Whether this user's manager says it runs in another session (SSH), and nothing else is known to be wrong."""
        if self._platform != "darwin" or not self._mac_user_verified():
            return False
        try:
            result = self._quiescence_probe(["/bin/launchctl", "managername"])
        except (OSError, ValueError, HeinzelError):
            return False
        return result.returncode == 0 and not result.truncated and result.stdout.strip() not in ("", "Aqua")

    def _mac_manager_absent(self) -> bool:
        commands = [
            ["/bin/launchctl", "managername"],
            ["/bin/launchctl", "manageruid"],
            ["/bin/launchctl", "list"],
            ["/bin/launchctl", "managername"],
            ["/bin/launchctl", "manageruid"],
        ]
        self._quiescence_problem = "macOS service-manager inspection failed or returned incomplete evidence."
        try:
            results = [self._quiescence_probe(command) for command in commands]
            if any(result.returncode != 0 or result.truncated for result in results):
                return False
            name1, uid1, listing, name2, uid2 = [result.stdout for result in results]
            if not (name1.strip() == name2.strip() == "Aqua" and uid1.strip() == uid2.strip() == str(self._uid())):
                self._quiescence_problem = (
                    "The current process is not in a verified macOS desktop session for this user."
                )
                return False
            self._quiescence_problem = (
                "macOS did not confirm daemon absence; the service is loaded or its list is invalid."
            )
            return _launchctl_quiescent_output(listing)
        except (OSError, ValueError, HeinzelError):
            return False

    def _linux_quiescent_snapshot(
        self, binary: Path, pending_valid: Callable[[], bool], settled: Callable[[], bool]
    ) -> bool:
        identity = self._linux_manager_identity()
        if identity is None:
            return False
        manager = ["/usr/bin/systemctl", "--user", "--no-pager", "show", "--all", "--property=Version"]
        units = [f"{SYSTEMD_NAME}.service", f"{SYSTEMD_NAME}.timer"]
        commands = [manager]
        commands.extend(
            [
                "/usr/bin/systemctl",
                "--user",
                "--no-pager",
                "show",
                "--all",
                "--property=Id,LoadState,ActiveState,SubState,Job,MainPID,ControlPID",
                unit,
            ]
            for unit in (*units, *units)
        )
        commands.append(manager)
        try:
            results = [self._quiescence_probe(command) for command in commands]
            if any(result.returncode != 0 or result.truncated for result in results):
                return False
            first, *observations, last = [result.stdout for result in results]
            return (
                bool(re.fullmatch(r"Version=[^\r\n=]{1,128}\n?", first))
                and first == last
                and all(
                    _systemd_quiescent_unit(output, unit)
                    for output, unit in zip(observations, (*units, *units), strict=True)
                )
                and self._linux_manager_identity() == identity
                and pending_valid()
                and settled()
                and self._quiescence_unit_state(binary)
                and self._quiescence_target(binary)
            )
        except (OSError, ValueError, HeinzelError):
            return False

    def _orphan_evidence(self) -> Evidence:
        return Evidence(*self._host_boot_evidence())

    def orphaned_mutation(self) -> Orphan | None:
        """`_orphaned_mutation` for the bare installer, which reinstalls over it instead of asking for an uninstall.

        Only evidence is read; the install that follows checks it again under the lifecycle and tick locks.
        """
        try:
            return self._orphaned_mutation(installs=True)
        except (OSError, HeinzelError):
            return None

    def _orphaned_mutation(self, *, installs: bool = False) -> Orphan | None:
        """The pending marker a standard reinstall may retire (`find_orphan`); None when there is none.

        The copy the dead change left to go back to is only the installer's to retire (`installs`).
        """
        installation = self._quiescence_installation
        if installation is None or _safely_absent(self.state_dir / "mutation-pending.json"):
            return None
        state = self.state_dir.parent
        return find_orphan(state, installation, self._orphan_evidence, left_copy(state) if installs else ())

    def _replace_orphaned_mutation(self, binary: Path, orphan: Orphan) -> None:
        """Archive a dead owner's marker once the reinstalled tool is verified and the daemon is still absent.

        Raises:
            HeinzelError: If the daemon or tool cannot be verified, or the marker changed; the marker stays.
            OSError: If the receipt or an archive move can't be written durably.
        """
        installation = self._quiescence_installation
        if installation is None or not self._quiescent_snapshot(binary, orphan=orphan):
            msg = "The reinstalled tool or daemon could not be verified; the pending marker was kept. Install again."
            raise HeinzelError(msg)
        state = self.state_dir.parent
        retire_orphan(state, installation, orphan, self._orphan_evidence, self._clock, copy=left_copy(state))
        retire_copy(state)  # after the marker: until then the install can be run again over both

    def _transactions_settled(self, gates: list[Path], orphan: Orphan | None) -> bool:
        """Whether no gate and no open handover is there; an open handover leaves its next step as the advice."""
        if not all(_safely_absent(path) for path in gates):
            return False
        if orphan is not None or self._handover_settled():
            return True
        self._quiescence_advice = self._unsettled_advice()
        return False

    @contextmanager
    def quiescence_guard(self, binary: Path) -> Generator[Mapping[str, object] | None]:
        """Hold lifecycle and tick locks through a trusted, quiescent standard installation.

        Non-GUI, unsupported or malformed manager evidence denies. This does not fence noncooperating OS actors or
        interpreter startup. The selected Installation must be bound before resolving this service.

        A marker whose owner provably ended is recovered first. One the installed tool cannot vouch for admits the
        install too: the marker stays the fence until the new tool is verified, so a failed install changes nothing.

        Yields:
            While cooperating daemon dispatch and lifecycle changes are fenced: what the change this install replaces
            recorded adding to the receipt, empty without a record; None when it replaces none.

        Raises:
            HeinzelError: If a lock is busy or daemon quiescence cannot be established.
        """
        with lock(self.state_dir / "lifecycle.lock") as lifecycle:
            if not lifecycle:
                msg = "The daemon lifecycle is changing or requires recovery."
                raise HeinzelError(msg)
            self._recover_abandoned_gates_locked()
            orphan = self._orphaned_mutation(installs=True)
            previous = self._interrupted_standard(binary) if orphan is None and self._handover_pending() else None
            with lock(self.state_dir / "tick.lock") as tick:
                if tick and self._platform == "linux" and self._linux_manager_identity() is None:
                    msg = (
                        "The daemon is not proven quiescent because your Linux user manager is unavailable or "
                        "cannot be verified. Open a user session with its service manager and retry; "
                        "inspect `hz system daemon status` if needed."
                    )
                    raise HeinzelError(msg)
                if tick and self._platform == "darwin" and self._quiescence_installation is not None:
                    with suppress(OSError, ValueError, HeinzelError):  # the snapshot below still decides
                        self._recover_retained_unit(binary)
                if not tick or not self._quiescent_snapshot(binary, previous, orphan=orphan):
                    if self._platform == "linux":
                        msg = (
                            "The daemon is not proven quiescent. "
                            f"{self._quiescence_advice + ' ' if self._quiescence_advice else ''}"
                            "In your Linux user session, check that the user service manager is available and "
                            "inspect `hz system daemon status`; ensure both the service and timer are stopped "
                            "before retrying."
                        )
                    elif self._platform == "darwin":
                        problem = self._quiescence_problem if tick else "The daemon tick lock is busy."
                        msg = (
                            f"The daemon is not proven quiescent. {problem} "
                            f"{self._quiescence_advice + ' ' if self._quiescence_advice else ''}"
                            "Inspect `uvx --from heinzel hz system daemon status` before retrying. "
                            "This inspection command also works when hz is not installed."
                        )
                    else:
                        msg = "The daemon is not proven quiescent on this platform; inspect it before installing."
                    raise HeinzelError(msg)
                if orphan is not None:
                    yield added_by(self.state_dir, orphan.owner.token)
                    self._replace_orphaned_mutation(binary, orphan)
                    self._retire_settled_handover()
                    (self.state_dir / CONSTRAINTS).unlink(missing_ok=True)
                    return
                with self._pending_install(binary, previous):
                    yield None

    def _interrupted_standard(self, binary: Path) -> RecoveryFile:
        installation = self._quiescence_installation
        if installation is not None and not _safely_absent(self.state_dir / STANDARD):
            marker = interrupted_standard(
                self.state_dir, installation, binary, self._orphan_evidence(), self._handover_settled
            )
            if marker is not None:
                return marker
            msg = (
                "The daemon lifecycle is changing or requires recovery. After the earlier installer and its processes "
                f"exit, retry with `{repair_command(tool_version(installation))}` using the same tool directories. "
                "Restart the machine first if the earlier process group persists. "
                "A legacy or conflicting record requires inspection."
            )
        else:
            msg = "The daemon lifecycle is changing or requires recovery."
        raise HeinzelError(msg)

    @contextmanager
    def _pending_install(self, binary: Path, previous: RecoveryFile | None) -> Generator[None]:
        """Keep the Standard fence over the install, transferring it to the retry's writer group.

        Raises:
            HeinzelError: If the selected installation or the expected marker changed.
        """
        name = "standard-install-pending.json"
        token = secrets.token_hex(32)
        installation = self._quiescence_installation
        if installation is None or not (
            _safely_absent(self.state_dir / name)
            if previous is None
            else standard_unchanged(previous, installation.prefix, binary)
        ):
            msg = "The installer transaction changed; explicit recovery is required."
            raise HeinzelError(msg)
        data = standard_record(
            self.state_dir, installation.prefix, binary, token, os.getpgrp(), self._host_boot_evidence()[0] or ""
        )
        self._write_state(name, data)
        marker = recovery_file(self.state_dir / name)
        if marker.content != (json.dumps(data, indent=2) + "\n").encode():
            msg = "The installer transaction changed; explicit recovery is required."
            raise HeinzelError(msg)
        before = self._installed_generation()
        try:
            yield
        except BaseException:
            unchanged = before is not None and self._installed_generation() == before
            if previous is None and unchanged and standard_unchanged(marker, installation.prefix, binary):
                (self.state_dir / name).unlink()
            raise
        self._finish_quiescent_install(binary, marker)

    def _standard_matches(self, token: RecoveryFile | str, binary: Path) -> bool:
        if isinstance(token, RecoveryFile):
            installation = self._quiescence_installation
            return installation is not None and standard_unchanged(token, installation.prefix, binary)
        return self._mutation_token_matches(token, STANDARD)

    def _installed_generation(self) -> str | None:
        """The tool's fingerprint; None when there is none to compare, such as before a first install."""
        if self._quiescence_installation is None:
            return None
        try:
            return self._quiescence_installation.startup_fingerprint()
        except (OSError, HeinzelError):
            return None

    def _finish_quiescent_install(self, binary: Path, marker: RecoveryFile) -> None:
        installation = self._quiescence_installation
        name = "standard-install-pending.json"
        if installation is None or not standard_unchanged(marker, installation.prefix, binary):
            msg = "The installer transaction changed; explicit recovery is required."
            raise HeinzelError(msg)
        fingerprint = installation.startup_fingerprint()
        if (
            not re.fullmatch(r"[a-f0-9]{64}", fingerprint)
            or not installation.startup_state_matches()
            or installation.startup_fingerprint() != fingerprint
            or not self._quiescent_snapshot(binary, marker)
            or installation.startup_fingerprint() != fingerprint
            or not installation.startup_state_matches()
            or not standard_unchanged(marker, installation.prefix, binary)
        ):
            msg = "The installation or daemon could not be verified; explicit recovery is required."
            raise HeinzelError(msg)
        self._retire_settled_handover()
        (self.state_dir / name).unlink()

    def recover_quiescent_install(self, binary: Path) -> None:
        """Retire an ended Standard writer's fence after verifying the restored target and manager.

        Raises:
            HeinzelError: If the record, installation or manager state cannot be verified.
        """
        with lock(self.state_dir / "lifecycle.lock") as lifecycle, lock(self.state_dir / "tick.lock") as tick:
            if not lifecycle or not tick:
                msg = "The daemon lifecycle is changing; retry recovery."
                raise HeinzelError(msg)
            marker = self._interrupted_standard(binary)
            self._finish_quiescent_install(binary, marker)
