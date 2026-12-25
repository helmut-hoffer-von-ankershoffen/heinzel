"""What `hz system doctor fix` finds and repairs about the daemon: its lifecycle gates, then its load.

A mixin of DaemonService: its state lives on the service.

A lifecycle gate (`handover-pending.json`, `mutation-pending.json`, `standard-install-pending.json`, the host
maintenance gate) says a change is in progress or its outcome is uncertain; every later change refuses while one is
there. An abandoned mutation marker has a proven recovery (`_recover_abandoned_mutation`: its owner provably
ended and the tool is a verified generation); the repair runs it. A dead owner's marker beside an unverified tool is
first recovered by proof (`recover_mutation_by_proof`: the tool is checked against its release and recorded again,
then the marker is archived); only a tool that is not proven is left to the standard reinstall
(`replaceable_mutation`). A handover token whose writer is provably gone
(`_recover_abandoned_handover`: not loaded, no request, the install marker older than the token, the units as
recorded) is archived the same way. The other gates are never removed automatically: the repair names each with its
next step. The load step (a label launchd keeps disabled, a daemon not loaded) comes after the installation's
continuity, because a restart refuses while the tool differs from its record.
"""

__lazy_modules__ = [
    "heinzel.modules.system.daemon._abandoned_handover",
    "heinzel.modules.system.daemon._abandoned_mutation",
    "heinzel.modules.system.daemon._manager_commands",
    "heinzel.modules.system.daemon._runtime",
    "heinzel.modules.system.daemon._units",
]

import logging
import os
import time
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from heinzel import HeinzelError, __version__
from heinzel.kernel import host_maintenance_gate
from heinzel.kernel._lifecycle_repair import RepairFinding
from heinzel.modules.system.daemon._abandoned_handover import recover_abandoned_handover
from heinzel.modules.system.daemon._abandoned_mutation import (
    RECOVER,
    RETIRE,
    Evidence,
    archive_plan,
    ended_half_way,
    held_until,
    needs_reinstall,
    retire_orphan,
    work_left,
)
from heinzel.modules.system.daemon._manager_commands import (
    LAUNCHCTL,
    launchd_disabled,
    manager_words,
    require_manager_change,
)
from heinzel.modules.system.daemon._runtime import lock
from heinzel.modules.system.daemon._units import LABEL
from heinzel.services.install._reinstall_advice import repair_command

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Callable

    from heinzel.kernel import Installation
    from heinzel.modules.system.daemon._abandoned_mutation import Orphan
    from heinzel.modules.system.daemon._models import Restarted
    from heinzel.modules.system.daemon._ownership import ManagerState

logger = logging.getLogger(__name__)

GATES_CHECK = "daemon gates"
LOAD_CHECK = "daemon"
LOCK_WAIT_SECONDS = 180.0
"""How long the repair waits for a tick or another change to let go of the lifecycle lock: a tick after sleep."""
LOCK_POLL_SECONDS = 2.0
AT_WORK = "Nothing is broken: Heinzel is at work and goes on by itself."
STARTUP_PENDING = ".heinzel-startup-pending"
WEB_TRANSITION = "ui/launcher-transition.json"
"""The web launcher transition's journal: while it exists, the gates it holds are its own, finished by the web step."""
SUPPORT = "send the support summary below (`hz system doctor fix` prints it) to support"
NEXT_STEP = {
    "handover-pending.json": "A daemon update handover stopped midway. hz keeps the marker because nothing proves "
    f"its outcome; inspect it with `hz system daemon status` and {SUPPORT}.",
    "standard-install-pending.json": "A standard install stopped midway. Run the standard installer again: "
    "`{reinstall}`.",
    "host": "An installation change is in progress or was interrupted. Let a running `hz system update` finish; "
    f"if none runs, run `hz system update` again, and if it still refuses, {SUPPORT}.",
}


class LifecycleRepair:
    """The daemon's findings for `hz system doctor fix`, and their fixes."""

    if TYPE_CHECKING:
        _platform: str
        _clock: Callable[[], datetime]
        _uid: Callable[[], int]
        _quiescence_installation: Installation | None
        state_dir: Path

        def _shim(self, *, dry_run: bool) -> Path: ...
        def _unit_paths(self) -> list[Path]: ...
        def _unit_files(self, executable: Path, minutes: int, mode: str | None = None) -> dict[Path, str]: ...
        def _capture_install_files(self) -> dict[Path, bytes | None]: ...
        def _orphaned_mutation(self, *, installs: bool = False) -> Orphan | None: ...
        def _orphan_evidence(self) -> Evidence: ...

        _host_boot_evidence: Callable[[], tuple[str | None, int | None]]

        def _recover_abandoned_mutation(self) -> Path | None: ...
        def _recover_abandoned_mutation_locked(self) -> Path | None: ...
        def _read_state(self, name: str) -> dict[str, str | int]: ...
        def owned_manager_command(self, command: list[str]) -> subprocess.CompletedProcess[str]: ...
        def owned_manager_state(self, binary: Path) -> ManagerState: ...
        def restart(self) -> Restarted: ...
        def lifecycle_busy(self) -> bool: ...
        @property
        def paused(self) -> bool: ...

    @staticmethod
    def load_advice(*, paused: bool) -> str:
        """The doctor's fix for an installed daemon that is not loaded; a paused one is loaded and stays paused."""
        del paused  # the repair loads either: pausing never unloads the daemon
        return "Run `hz system doctor fix`; pause state is retained"

    def _load_one(self, command: list[str]) -> None:
        """Run one registration change; a refusal names the manager's words and the fix (`require_manager_change`)."""
        require_manager_change(self.owned_manager_command, command)

    def gate_finding(self) -> RepairFinding | None:
        """A lock or lifecycle gate that holds every daemon change now, with its fix or next step; None when none.

        Raises:
            HeinzelError: If the daemon's files can't be inspected.
        """
        if self.lifecycle_busy():
            return RepairFinding(
                check=GATES_CHECK,
                problem="A daemon tick or another change holds the daemon's lifecycle lock right now (after the Mac "
                "wakes from sleep, a tick can take a few minutes).",
                action=f"Wait for it to let go (up to {LOCK_WAIT_SECONDS / 60:g} minutes), then look again",
                apply=self._wait_for_lifecycle,
                automatic=True,
                goes_on=f"{AT_WORK} Look again in a few minutes.",
            )
        gates = self._open_gates()
        mutation = self.state_dir / "mutation-pending.json"
        if mutation in gates:
            until = held_until(self.state_dir.parent, self._free_evidence, self._clock())
            if until is not None:
                return RepairFinding(
                    check=GATES_CHECK,
                    problem="An update or a plugin change has just stopped or still ends, so every other change waits.",
                    action="Wait",
                    goes_on=f"{AT_WORK} It clears this up from {until.astimezone():%H:%M} on.",
                )
            return RepairFinding(
                check=GATES_CHECK,
                problem="mutation-pending.json remained from an installation change that did not finish, so every "
                "daemon change refuses.",
                action="Recover it the way hz does after a crash: archive it with a receipt once its owner provably "
                "ended and the tool is a verified generation",
                apply=self._recover_mutation,
                automatic=True,
            )
        if not gates:
            return None
        gate = gates[0]
        if gate.name == "handover-pending.json":
            return RepairFinding(
                check=GATES_CHECK,
                problem="handover-pending.json remained from a daemon update handover that did not finish, so every "
                "daemon change refuses.",
                action="Archive it with a receipt once the daemon that wrote it is provably gone (not loaded, no "
                "handover request, the install marker older than it); otherwise keep it",
                apply=self._recover_handover,
                automatic=True,
            )
        step = NEXT_STEP[gate.name if gate.name in NEXT_STEP else "host"]
        step = step.replace("{reinstall}", repair_command(__version__))
        return RepairFinding(
            check=GATES_CHECK,
            problem=f"{gate.name} remained from a change that did not finish, so every daemon change refuses.",
            action=f"Nothing hz may do automatically. {step}",
        )

    def change_left(self) -> bool:
        """Whether an installation change ended half way, so that no job starts until somebody finishes it.

        Never one that still runs: its process or scope provably ended, and it holds the lifecycle lock no more.
        """
        if not os.path.lexists(self.state_dir / "mutation-pending.json"):
            return False
        with lock(self.state_dir / "lifecycle.lock") as acquired:
            return acquired and ended_half_way(self.state_dir.parent, self._held_evidence)

    def work_left(self) -> bool:
        """Whether uv of a change whose hz was killed is still at work: until then nobody else touches the tool."""
        return work_left(self.state_dir.parent, self._orphan_evidence)

    def _free_evidence(self) -> "Evidence":
        """What the host says about a marker's owner now, for a caller that does not hold the lifecycle lock."""
        return Evidence(*self._host_boot_evidence())

    def _held_evidence(self) -> "Evidence":
        """What the host says about a marker's owner now, for a caller that holds the lifecycle lock."""
        held_at = round(self._clock().timestamp() * 1_000_000_000)
        return Evidence(*self._host_boot_evidence(), lifecycle_held_at_ns=held_at)

    def recover_mutation_by_proof(self, prove: "Callable[[frozenset[Path]], tuple[bool, str]]") -> str:
        """Record a proven tool again beside a dead owner's marker, then archive the marker with its receipt.

        The marker and an unverified tool fence each other: the marker is archived only beside a verified tool, and
        the tool is recorded again only when no gate exists. Under the lifecycle lock (no live mutation scope exists
        and no tick runs), with the owner proven ended and the archive decided first (`archive_plan`), `prove` checks
        the tool and records it while tolerating just this marker and the tool's own unfinished marker, which the
        record supersedes; then the marker is archived as decided. Should the archive not follow (a crash), the next
        repair finishes it (`_recover_mutation`). `prove` gets the tolerated paths and returns whether it recorded the
        tool, and why not.

        Raises:
            HeinzelError: If the lock is held, the owner is not proven ended, the marker could not be archived, the
                tool is not proven, or the marker changed; the marker is kept in each case, and nothing is recorded
                unless only the archive failed.
        """
        installation = self._quiescence_installation
        marker = self.state_dir / "mutation-pending.json"
        with lock(self.state_dir / "lifecycle.lock") as acquired:
            if not acquired or installation is None:
                msg = "A tick or another change holds the daemon's lifecycle; mutation-pending.json was kept."
                raise HeinzelError(msg)
            orphan = self._orphaned_mutation()
            if orphan is None:
                msg = (
                    "mutation-pending.json was kept: nothing proves its owner ended, or another change is pending. "
                    "Let a running `hz system update` finish, or run `hz system doctor fix` again."
                )
                raise HeinzelError(msg)
            try:
                plan = archive_plan(self.state_dir.parent, orphan)
            except HeinzelError as exc:
                msg = f"mutation-pending.json was kept and the tool was not recorded: {exc}"
                raise HeinzelError(msg) from exc
            adopted, reason = prove(frozenset({marker, installation.prefix / STARTUP_PENDING}))
            if not adopted:
                msg = f"mutation-pending.json was kept: {reason}"
                raise HeinzelError(msg)
            receipt = self._archive_proven(installation, orphan, plan)
        return f"recorded the proven tool again and archived mutation-pending.json (receipt: {receipt.name})"

    def _archive_proven(self, installation: "Installation", orphan: "Orphan", plan: str) -> Path:
        """Archive a dead owner's marker beside a recorded tool as `plan` says; the lifecycle lock is held.

        Raises:
            HeinzelError: If the marker, its request or the tool changed; the marker is kept.
        """
        if plan == RECOVER:
            receipt = self._recover_abandoned_mutation_locked()
        else:
            with lock(self.state_dir / "tick.lock") as acquired:
                receipt = (
                    retire_orphan(
                        self.state_dir.parent,
                        installation,
                        orphan,
                        self._orphan_evidence,
                        self._clock,
                        by="doctor-proof",
                    )
                    if acquired
                    else None
                )
        if receipt is None:
            msg = "The tool is recorded, but mutation-pending.json changed and was kept; run the repair again."
            raise HeinzelError(msg)
        return receipt

    def _retire_after_proof(self) -> Path | None:
        """Finish a proof whose archive did not follow: a dead owner's marker, its own newer request, a recorded tool.

        The usual recovery can't archive that pair (the request is bound to the generation the ended change meant),
        so without this the repair would ask for itself again for good.
        """
        installation = self._quiescence_installation
        with lock(self.state_dir / "lifecycle.lock") as acquired:
            if not acquired or installation is None or not installation.startup_state_matches():
                return None
            orphan = self._orphaned_mutation()
            try:
                if orphan is None or archive_plan(self.state_dir.parent, orphan) != RETIRE:
                    return None
                return self._archive_proven(installation, orphan, RETIRE)
            except (HeinzelError, OSError):
                return None

    def replaceable_mutation(self) -> bool:
        """Whether only a standard reinstall can retire the pending marker: owner ended, tool not verified."""
        installation = self._quiescence_installation
        if installation is None or self.lifecycle_busy():
            return False
        orphan = self._orphaned_mutation()
        return orphan is not None and needs_reinstall(self.state_dir.parent, installation, orphan)

    def load_finding(self) -> RepairFinding | None:
        """A daemon that is installed but launchd keeps disabled or that is not loaded, with its fix; None otherwise.

        Raises:
            HeinzelError: If the daemon's manager can't be inspected.
        """
        installed = (self.state_dir / "install.json").exists() and all(path.exists() for path in self._unit_paths())
        if not installed:
            return None
        if self._platform == "darwin" and self._label_disabled():
            return RepairFinding(
                check=LOAD_CHECK,
                problem="launchd keeps the daemon disabled, so it can't load and no jobs run.",
                action=f"Enable it again: launchctl enable gui/{self._uid()}/{LABEL}",
                apply=self._enable_label,
                automatic=True,
            )
        if self._loaded():
            other = self.other_version()
            if other is None:
                return None
            return RepairFinding(
                check=LOAD_CHECK,
                problem=f"The daemon runs hz {other}, but hz {__version__} is installed.",
                action="Restart it: hz system daemon restart",
                apply=self._restart_for_repair,
                automatic=True,
            )
        return RepairFinding(
            check=LOAD_CHECK,
            problem="The daemon is installed but not loaded, so no jobs run.",
            action="Restart it: hz system daemon restart",
            apply=self._restart_for_repair,
            automatic=True,
        )

    def watch_problem(self) -> str | None:
        """What the background watcher sees wrong with an installed daemon: absent, unloaded or on other code."""
        installed = (self.state_dir / "install.json").exists() and all(path.exists() for path in self._unit_paths())
        if not installed:
            return None
        if not self._loaded():
            return "The background service is installed but its service manager does not run it."
        other = self.other_version()
        return None if other is None else f"The background service runs hz {other}, not hz {__version__}."

    def other_version(self) -> str | None:
        """The other hz the loaded daemon was installed with or still ran after its last load; None when none.

        A tick from before the last load proves nothing about what the load runs: only a later one counts, so a
        restart is not repeated while its first tick is still to come.
        """
        recorded, heartbeat = self._read_state("install.json"), self._read_state("heartbeat.json")
        installed, ran = recorded.get("version"), heartbeat.get("version")
        if isinstance(installed, str) and installed != __version__:
            return installed
        if not isinstance(ran, str) or ran == __version__:
            return None
        last, loaded = _moment(heartbeat.get("last_tick")), _moment(recorded.get("installed_at"))
        try:
            after = last is not None and (loaded is None or last > loaded)
        except TypeError:  # one with a zone, one without: nothing proves the order
            return None
        return ran if after else None

    def _wait_for_lifecycle(self) -> str:
        deadline = time.monotonic() + LOCK_WAIT_SECONDS
        while self.lifecycle_busy():
            if time.monotonic() >= deadline:
                msg = (
                    f"The daemon's lifecycle lock is still held after {LOCK_WAIT_SECONDS / 60:g} minutes; it is never "
                    "removed while held. Run `hz system doctor fix` again later."
                )
                raise HeinzelError(msg)
            time.sleep(LOCK_POLL_SECONDS)
        return "the lifecycle lock was let go"

    def _recover_mutation(self) -> str:
        if self._recover_abandoned_mutation() is None and self._retire_after_proof() is None:
            msg = (
                "mutation-pending.json was kept: its owner may still run, or the installed tool is not a verified "
                "generation. Let a running `hz system update` finish, or run `hz system doctor fix` again."
            )
            raise HeinzelError(msg)
        return "archived mutation-pending.json with its receipt"

    def _recover_handover(self) -> str:
        if self._recover_abandoned_handover() is None:
            step = NEXT_STEP["handover-pending.json"]
            msg = f"handover-pending.json was kept: nothing proves its daemon is gone. {step}"
            raise HeinzelError(msg)
        return "archived handover-pending.json with its receipt"

    def _daemon_not_loaded(self) -> bool:
        """Whether the service manager provably runs no daemon job; an inspection failure proves nothing."""
        try:
            state = self.owned_manager_state(self._shim(dry_run=False).parent)
        except (HeinzelError, OSError):
            return False
        return not state.registered and not state.active

    def _units_match_record(self) -> bool:
        """Whether the unit files on disk are exactly the ones `install.json` records; any doubt is False."""
        try:
            recorded = self._read_state("install.json")
            minutes, mode = recorded.get("interval_minutes"), recorded.get("mode")
            executable = self._shim(dry_run=False)
            if (
                type(minutes) is not int
                or mode not in {"tick", "resident"}
                or recorded.get("executable") != str(executable)
            ):
                return False
            wanted = self._unit_files(executable, minutes, str(mode))
            current = self._capture_install_files()
        except (HeinzelError, OSError, ValueError):
            return False
        return set(wanted) == set(self._unit_paths()) and all(
            current.get(path) == text.encode() for path, text in wanted.items()
        )

    def _recover_abandoned_gates(self) -> None:
        """Recover an abandoned mutation, then an abandoned handover, each taking the lifecycle lock without waiting."""
        self._recover_abandoned_mutation()
        self._recover_abandoned_handover()

    def _recover_abandoned_gates_locked(self) -> None:
        """Recover an abandoned mutation, then an abandoned handover, under the held lifecycle lock."""
        self._recover_abandoned_mutation_locked()
        self._recover_abandoned_handover_locked()

    def _recover_abandoned_handover(self) -> Path | None:
        """Take the lifecycle lock without waiting, then recover an abandoned handover as the locked variant does."""
        if not os.path.lexists(self.state_dir / "handover-pending.json"):
            return None
        with lock(self.state_dir / "lifecycle.lock") as acquired:
            return self._recover_abandoned_handover_locked() if acquired else None

    def _recover_abandoned_handover_locked(self) -> Path | None:
        """Archive a handover commit token whose daemon is provably gone, with a receipt; the lifecycle lock is held."""
        installation = self._quiescence_installation
        if installation is None or not os.path.lexists(self.state_dir / "handover-pending.json"):
            return None
        with lock(self.state_dir / "tick.lock") as acquired:
            if not acquired:
                return None
            try:
                return recover_abandoned_handover(
                    self.state_dir.parent, installation, self._daemon_not_loaded, self._units_match_record, self._clock
                )
            except (OSError, HeinzelError):
                logger.warning("An abandoned daemon handover could not be archived; it stays pending.")
                return None

    def _open_gates(self) -> list[Path]:
        """The lifecycle gates that exist now, without those of a pending web launcher transition."""
        host = (
            []
            if self._quiescence_installation is None
            else [host_maintenance_gate(self._quiescence_installation.prefix)]
        )
        web = [self.state_dir / "standard-install-pending.json", *host]
        held = os.path.lexists(self.state_dir.parent / WEB_TRANSITION)
        names = ("mutation-pending.json", "handover-pending.json", "standard-install-pending.json")
        gates = [self.state_dir / name for name in names] + host
        return [gate for gate in gates if os.path.lexists(gate) and not (held and gate in web)]

    def _label_disabled(self) -> bool:
        result = self.owned_manager_command([LAUNCHCTL, "print-disabled", f"gui/{self._uid()}"])
        return result.returncode == 0 and launchd_disabled(result.stdout)

    def _enable_label(self) -> str:
        service = f"gui/{self._uid()}/{LABEL}"
        result = self.owned_manager_command([LAUNCHCTL, "enable", service])
        if result.returncode:
            msg = f"launchd did not enable the daemon ({manager_words(result)})."
            raise HeinzelError(msg)
        return f"enabled {service}"

    def _loaded(self) -> bool:
        """Whether the service manager runs the recorded daemon; an inspection failure counts as not loaded."""
        try:
            state = self.owned_manager_state(self._shim(dry_run=False).parent)
        except (HeinzelError, OSError):
            return False
        return state.registered and state.active

    def _restart_for_repair(self) -> str:
        restarted = self.restart()
        if not restarted.restarted:
            msg = "The daemon could not be restarted: it is not installed completely."
            raise HeinzelError(msg)
        return f"restarted the daemon on hz {restarted.version}"


def _moment(value: object) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if isinstance(value, str) and value else None
    except ValueError:
        return None
