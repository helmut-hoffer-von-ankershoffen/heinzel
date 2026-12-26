"""The parts `hz system doctor fix` repairs, in order: daemon gates, installation continuity, daemon load, web launcher.

The system module owns all of them, so it provides the doctor's `LifecycleRepair` port; the doctor resolves it by type.

The order follows what refuses what: every daemon change and the standard installer refuse while a daemon lifecycle
gate exists; a daemon restart and every web change refuse while the installed tool differs from its verified record.

Installation continuity: hz records a fingerprint of the installed tool after every change it verified. When the tool
does not match it, the repair says which of five causes holds. A stale `.heinzel-startup-pending` marker (a change that
stopped, though the tool matches its record again) is removed. No record, an unsafe record, or a tool hz can't inspect
are reported with their next step. Only a real difference (the tool was changed outside hz) is repaired, by the person:
the standard installer refuses while the daemon is loaded, so the guided step names the commands in their order and
looks again once the person is done.

A dead change's marker beside a tool that differs from its record fenced both repairs at once: the marker is archived
only beside a verified tool, and the tool is recorded again only while no gate exists. The gates step proves the tool
first, with only that marker tolerated, under the daemon lifecycle lock (`OrphanProof`); the guided reinstall is left
for a tool that is not proven.
"""

__lazy_modules__ = [
    "heinzel.modules.system.daemon._service",
    "heinzel.modules.system.doctor._repair_walk",
    "heinzel.modules.system.lifecycle._service",
]

import logging
import os
import stat
import sys
from collections.abc import Callable
from pathlib import Path

from heinzel import HeinzelError, Kernel, __version__
from heinzel.kernel import Installation, ScriptedPrompter
from heinzel.kernel._lifecycle_repair import LifecycleRepair, PersonAction, RepairFinding
from heinzel.kernel._logging import log_event
from heinzel.modules.system._startup_adoption import Adoption, adopt_locked
from heinzel.modules.system.daemon._service import DaemonService
from heinzel.modules.system.doctor._repair_walk import DONE, Walk
from heinzel.modules.system.lifecycle._service import WebService
from heinzel.services.install._reinstall_advice import repair_command

logger = logging.getLogger(__name__)
CONTINUITY = "installation continuity"
GATES = "daemon gates"
DAEMON = "daemon"
WEB = "web launcher"
STARTUP_PENDING = ".heinzel-startup-pending"
STARTUP_STATE = ".heinzel-startup-state"
DAEMON_LABEL = "io.github.helmut-hoffer-von-ankershoffen.heinzel.daemon"


def _install_again() -> str:
    return f"Nothing hz may do automatically. Install the standard app again: `{repair_command(__version__)}`"


def reinstall_commands(platform: str, web_port: int | None) -> list[str]:
    """The guided reinstall, in order: stop the daemon (the installer refuses while it is loaded), install, restart."""
    stop = (
        f"launchctl bootout gui/$(id -u)/{DAEMON_LABEL}"
        if platform == "darwin"
        else "systemctl --user stop hz-daemon.timer hz-daemon.service"
    )
    commands = [stop, repair_command(__version__), "hz system daemon restart"]
    if web_port is not None:
        commands.append(f"hz ui install --port {web_port}")
    return commands


def _guided(commands: list[str]) -> PersonAction:
    if len(commands) == 1:
        return PersonAction(f"In another terminal, run `{commands[0]}`.")
    steps = "; ".join(f"{index}. `{command}`" for index, command in enumerate(commands, 1))
    return PersonAction(f"In another terminal, run in this order: {steps}.")


ORPHAN = (
    "mutation-pending.json remained from an installation change that ended without finishing, and the installed tool "
    "differs from the state hz last verified, so every daemon change refuses."
)


def _replace_finding(web_port: int | None, platform: str = sys.platform, unproven: str = "") -> RepairFinding:
    """A dead change's marker beside a tool hz could not prove: only the standard installer can retire it."""
    return RepairFinding(
        check=GATES,
        problem=ORPHAN + (f" hz could not prove the tool itself: {unproven}" if unproven else ""),
        action="Reinstall the standard app; it verifies the new tool and archives the marker with a receipt",
        person=_guided(reinstall_commands(platform, web_port)),
    )


class OrphanProof:
    """The repair of a dead change's marker beside an unverified tool: prove the tool once, else the reinstall."""

    def __init__(self, daemon: Callable[[], DaemonService], prove: Callable[[frozenset[Path]], Adoption]) -> None:
        """`prove` records the tool again by proof (ADR 0108), tolerating the gates it is given."""
        self.daemon, self.prove = daemon, prove
        self.unproven: str | None = None
        """Why the proof failed, once it was tried in this walk."""

    def finding(self, web_port: int | None) -> RepairFinding:
        """The proof while it was not tried; after a failed one, the guided reinstall with its reason."""
        if self.unproven is not None:
            return _replace_finding(web_port, unproven=self.unproven)
        return RepairFinding(
            check=GATES,
            problem=ORPHAN,
            action="Check every installed file against its release and record the tool again if all of it is "
            "proven, then archive the marker with a receipt; nothing is installed",
            apply=self._apply,
            automatic=True,
        )

    def _apply(self) -> str:
        def prove(tolerated: frozenset[Path]) -> tuple[bool, str]:
            result = self.prove(tolerated)
            return result.adopted, result.reason

        try:
            return self.daemon().recover_mutation_by_proof(prove)
        except HeinzelError as exc:
            self.unproven = str(exc)
            return f"kept the marker: {exc}"


def _not_inspectable(prefix: Path, exc: HeinzelError | OSError) -> RepairFinding:
    """The installed tool can't be looked at: a dead command has its own way out, anything else is installed again."""
    # by its attributes: an hz that updated itself still holds the error types of the version it started as
    happened, mend = getattr(exc, "happened", None), getattr(exc, "mend", None)
    if happened and mend:
        return RepairFinding(
            check=CONTINUITY,
            problem=f"{happened}, so hz refuses to change its installation and its services.",
            action="Point it at hz again; your plugins, settings and data are kept",
            person=_guided([mend]),
        )
    return RepairFinding(
        check=CONTINUITY,
        problem=f"hz can't inspect the installed tool in {prefix} ({exc}); a Python from another installer, "
        "such as Homebrew, can cause this.",
        action=_install_again(),
    )


class Continuity:
    """The installation continuity check: which of five causes keeps the tool from matching its verified record."""

    def __init__(
        self,
        installation: Installation,
        *,
        platform: str = sys.platform,
        web_port: Callable[[], int | None] = lambda: None,
        adoption: Callable[[], Adoption] | None = None,
    ) -> None:
        """Check `installation`; `web_port` is the port of an owned web launcher, which the reinstall restores.

        `adoption` records a changed tool again when it is proven (ADR 0108); it is tried once, before the guided
        reinstall. None: there is no such step.
        """
        self.installation, self.platform, self.web_port = installation, platform, web_port
        self.adoption = adoption
        self.cleared = False
        self.unproven: str | None = None
        """Why the tool could not be recorded again by proof, once that was tried."""

    def finding(self) -> RepairFinding | None:
        """What keeps the installation from matching its verified record now, with its fix; None when it matches.

        Raises:
            HeinzelError: If the installation can't be inspected at all.
        """
        installation = self.installation
        if not installation.is_tool or installation.startup_state_matches():
            return None
        prefix = installation.prefix
        if os.path.lexists(prefix / STARTUP_PENDING):
            return self._pending(prefix)
        record = _record_problem(prefix / STARTUP_STATE)
        if record is not None:
            return RepairFinding(
                check=CONTINUITY,
                problem=f"The tool's verified record ({STARTUP_STATE} in {prefix}) {record}, so hz refuses to change "
                "its services.",
                action=_install_again(),
            )
        try:
            installation.startup_fingerprint()
        except (HeinzelError, OSError) as exc:
            return _not_inspectable(prefix, exc)
        problem = (
            f"The installed tool in {prefix} differs from the state hz last verified (it was changed outside "
            "hz, for example by `uv tool` by hand, or the computer started anew and hz has not looked since), so hz "
            "refuses to change its services."
        )
        if self.adoption is not None and self.unproven is None:
            return RepairFinding(
                check=CONTINUITY,
                problem=problem,
                action="Check every installed file against its package's own list and record the tool again if all "
                "of it is proven; nothing is installed or changed",
                apply=self._adopt,
                automatic=True,
            )
        return RepairFinding(
            check=CONTINUITY,
            problem=problem + (f" hz could not prove it itself: {self.unproven}" if self.unproven else ""),
            action="Reinstall the standard app; your plugins, settings and data are kept",
            person=_guided(reinstall_commands(self.platform, self.web_port())),
        )

    def _adopt(self) -> str:
        result = self.adoption() if self.adoption is not None else Adoption(adopted=False)
        if result.adopted:
            receipt = f" (receipt: {result.receipt})" if result.receipt else ""
            return f"recorded the proven tool again{receipt}"
        self.unproven = result.reason
        return f"kept the old record: {result.reason}"

    def _pending(self, prefix: Path) -> RepairFinding:
        if self.cleared:
            return RepairFinding(
                check=CONTINUITY,
                problem=f"An earlier installation change left its unfinished marker ({STARTUP_PENDING} in {prefix}), "
                "and the tool does not match its verified record, so hz keeps it.",
                action="Nothing hz may do automatically. Finish the change: `hz system update`",
            )
        return RepairFinding(
            check=CONTINUITY,
            problem=f"An earlier installation change left its unfinished marker ({STARTUP_PENDING} in {prefix}), "
            "so hz refuses to change its services.",
            action="Remove the marker; hz does so only when the tool matches its verified record again",
            apply=self._clear,
            automatic=True,
        )

    def _clear(self) -> str:
        self.cleared = True
        if self.installation.clear_stale_startup_pending():
            return "removed the stale marker"
        return "kept the marker: the tool does not match its verified record"


def _record_problem(record: Path) -> str | None:
    """Why the verified record can't be trusted: missing or unsafe; None when it is a private file of this user."""
    try:
        info = record.lstat()
    except FileNotFoundError:
        return "is missing (hz did not install this tool, or its record was removed)"
    except OSError as exc:
        return f"can't be read ({exc.strerror or exc})"
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_nlink != 1:
        return "is not a private file of yours (owner, mode or links changed), so hz does not trust it"
    return None


def lifecycle_repair(kernel: Kernel) -> LifecycleRepair:
    """The repairable parts of this installation, in the order the doctor walks them, with what each needs."""

    def gates() -> RepairFinding | None:
        daemon = kernel.resolve(DaemonService)
        if daemon.replaceable_mutation():
            return orphan.finding(web_port())
        return daemon.gate_finding()

    def load() -> RepairFinding | None:
        return kernel.resolve(DaemonService).load_finding()

    def web() -> RepairFinding | None:
        return kernel.resolve(WebService).repair_finding()

    def web_port() -> int | None:
        try:
            return kernel.resolve(WebService).status().port
        except (HeinzelError, OSError):
            return None

    def watch() -> list[str]:
        state = kernel.settings.state_dir
        found = [daemon] if (daemon := kernel.resolve(DaemonService).watch_problem()) else []
        try:
            service = kernel.resolve(WebService)
        except (HeinzelError, OSError):  # no verified tool, so no web service it could own
            service = None
        found.extend(web_problems(service) if service is not None else [])
        found.extend(journals(state))
        return found

    installation = kernel.resolve(Installation)
    state, data = kernel.settings.state_dir, kernel.settings.data_dir
    orphan = OrphanProof(
        lambda: kernel.resolve(DaemonService),
        lambda tolerated: adopt_locked(installation, state, data, tolerated),
    )
    continuity = Continuity(
        installation,
        web_port=web_port,
        adoption=lambda: adopt_locked(installation, kernel.settings.state_dir, kernel.settings.data_dir),
    )
    return LifecycleRepair(
        checks=((GATES, gates), (CONTINUITY, continuity.finding), (DAEMON, load), (WEB, web)),
        needs={CONTINUITY: (GATES,), DAEMON: (GATES, CONTINUITY), WEB: (CONTINUITY,)},
        watch=watch,
        left=lambda: kernel.resolve(DaemonService).change_left(),
    )


def finish_left(kernel: Kernel, put_back: Callable[[], object]) -> bool | None:
    """Finish a change that ended half way, as `hz system doctor fix` does; None when there is none, else if it worked.

    First `put_back` settles the copy the change may have left: it is dropped when the installed hz is proven, for a
    person may have installed one since, and else it goes back into its place. Then the tool is proven and recorded
    again and the change's marker archived. The services are not restarted here: the daemon that asks runs already, and
    the web server's launcher goes on by itself. Only automatic fixes run, as in the background repair: they remove
    doubt and change no software, so nobody has to say yes to them.
    """
    repair = lifecycle_repair(kernel)
    if repair.left is None or not repair.left():
        return None
    put_back()
    walk = Walk(ScriptedPrompter(), dry_run=False, guided=False, automatic=True)
    steps = [walk.check(name, look) for name, look in repair.checks if name in {GATES, CONTINUITY}]
    for step in steps:
        log_event(logger, "system.left.finish", check=step.check, outcome=step.outcome, detail=step.detail or None)
    return all(step.outcome in DONE for step in steps)


JOURNALS = ("ui/launcher-transition.json", "daemon/mutation-pending.json")
"""The lifecycle journals a finished change never leaves: a web launcher transition, a pending installation change."""


def journals(state: Path) -> list[str]:
    """The lifecycle journals that exist in the state folder now, each as the watcher's problem."""
    left = [Path(name).name for name in JOURNALS if os.path.lexists(state / name)]
    return [f"{name} remained from a change that did not finish." for name in left]


def web_problems(web: WebService) -> list[str]:
    """What the background watcher sees wrong with an installed web service: not ready, or serving other code."""
    try:
        status = web.status()
    except (HeinzelError, OSError) as exc:
        return [f"The web service can't be inspected: {exc}"]
    if not status.installed:
        return []
    if not status.ready:
        return ["The web service is installed but does not answer."]
    if status.version != __version__:
        return [f"The web service runs hz {status.version}, not hz {__version__}."]
    return []
