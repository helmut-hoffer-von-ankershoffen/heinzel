"""Small pieces of the web service: the reason behind a failure, the manager's own words, a detached start."""

import os
import plistlib
import re
import subprocess
from collections.abc import Callable, Sequence
from contextlib import suppress
from pathlib import Path
from typing import Any, Protocol

from pydantic import JsonValue, TypeAdapter

from heinzel import HeinzelError, __version__
from heinzel._adapter_system import SYSTEM_RUNNER
from heinzel.kernel import HeadRefresh, installation_mutation_pending
from heinzel.kernel._lifecycle_repair import RepairFinding
from heinzel.modules.system.lifecycle._web_models import WebStatus

# Compile the schema once. Every probe still re-reads and authenticates the current files.
RECORD = TypeAdapter(dict[str, JsonValue])
REASON_LIMIT = 300
UNANSWERED = "The owned job has not reported a matching ready web server."
"""`WebStatus.problem` of a loaded job whose server does not answer on its control channel."""
WEB_CHECK = "web launcher"
BRIDGE_RETRY_SECONDS = 3.0
"""How long attach asks again when the server refuses the bridge token: a desktop app that just quit may still be
connected for a moment, until the server sees its socket close."""
COOKIE_RETRY_SECONDS = 6.0
"""The same for the Mac app's place: a service that just restarted keeps it a few seconds for the app it had."""
BRIDGE_POLL_SECONDS = 0.1
BRIDGE_REFUSED = "Another program holds the browser bridge, so the built-in browser is off."
"""The one line `hz ui attach` prints when the server keeps another program's bridge: under 80 characters, so a
terminal or the desktop app's pipe never wraps it."""


class BridgeRefusedError(HeinzelError):
    """The service runs and `url` opens it, but it kept another program's browser bridge; not a failed attach."""

    def __init__(self, url: str) -> None:
        """Carry the session link the attach already has."""
        super().__init__(BRIDGE_REFUSED)
        self.url = url


def attach_problem(status: WebStatus, prefix: Path, state: Path) -> str:
    """The Mac waits through an installation but restarts an unresponsive service.

    A recovery worker can still be checking the tool before the service opens its control socket.
    """
    if status.problem == UNANSWERED and installation_mutation_pending(prefix, state):
        return "Waiting for an update or its recovery"
    return status.problem or "The web service did not become ready. Inspect `hz ui status`."


def sign_in_link(control: Callable[[str], dict[str, JsonValue]], *, new: bool) -> JsonValue:
    """The live service's sign-in link; with `new` one whose token only its receiver holds.

    So removing that device signs nobody else out. A running service of an older hz has no such link and gives its one.

    Raises:
        HeinzelError: If the service says why there can't be another one.
    """
    answer: dict[str, JsonValue] = {}
    if new:
        with suppress(HeinzelError):
            answer = control("link")
        if answer.get("error") == "no-link":
            raise HeinzelError(str(answer.get("problem")))
    return answer.get("url") or control("open").get("url")


def register_bridge(
    control: Callable[[str], dict[str, JsonValue]],
    bridge: str,
    url: str,
    timing: tuple[Callable[[], float], Callable[[float], None]],
) -> None:
    """Register the desktop app's bridge token with the live server, asking again while a connected desktop holds it.

    The server refuses another token while a desktop is connected (bead ei58y); the app's own token is always taken.
    `timing` is the clock and the sleep.

    Raises:
        BridgeRefusedError: If the server still refuses it after that time; it carries `url`.
    """
    clock, sleep = timing
    deadline = clock() + (COOKIE_RETRY_SECONDS if bridge.startswith("cookies:") else BRIDGE_RETRY_SECONDS)
    while control(f"bridge {bridge}").get("bridge") is not True:
        if clock() >= deadline:
            raise BridgeRefusedError(url)
        sleep(BRIDGE_POLL_SECONDS)


class Verified(Protocol):
    """What `require_verified` reads of the web service."""

    executable: Path
    verify: Callable[[], bool]
    explain: Callable[[], str | None] | None


def require_verified(service: Verified, message: str) -> None:
    """Refuse with `message` and the part that failed unless the selected installation verifies.

    Raises:
        HeinzelError: If the installation or its executable does not verify.
    """
    if service.verify() and service.executable.is_file():
        return
    reason = service.explain() if service.explain is not None else None
    if reason is None and not service.executable.is_file():
        reason = f"{service.executable} is missing"
    msg = f"{message}: {reason}." if reason else f"{message}."
    raise HeinzelError(msg)


def cause(error: BaseException) -> str:
    """The underlying reason of `error` in one line, for the error that wraps it."""
    if isinstance(error, OSError) and error.strerror:
        text = f"{error.strerror}: {error.filename}" if error.filename else error.strerror
    else:
        text = str(error).strip() or type(error).__name__
    return text.splitlines()[0][:REASON_LIMIT]


def manager_reason(result: subprocess.CompletedProcess[str]) -> str:
    """The last line the service manager said when it refused, else its exit status."""
    detail = (result.stderr or result.stdout).strip().splitlines()
    return detail[-1][:REASON_LIMIT] if detail else f"exit {result.returncode}"


def spawn_detached(command: Sequence[str]) -> None:
    """Start a fixed argument vector in a new session that outlives this process.

    Raises:
        OSError: If the program can't be started.
    """
    SYSTEM_RUNNER.spawn(command, detached=True)


def systemd_state(
    returncode: int, stdout: str, record: dict[str, JsonValue] | None, unit: str, launcher: str
) -> tuple[bool, int | None]:
    """Whether `systemctl --user show` names the exact owned unit loaded, and its main process.

    Raises:
        HeinzelError: If the manager could not be inspected, or the unit is foreign, overridden or changed.
    """
    if returncode != 0:
        msg = "The web service manager could not be inspected."
        raise HeinzelError(msg)
    values = {key: value for line in stdout.splitlines() if "=" in line for key, value in [line.split("=", 1)]}
    if values.get("LoadState") == "not-found":
        return False, None
    if (
        record is None
        or values.get("LoadState") != "loaded"
        or values.get("FragmentPath") != unit
        or values.get("DropInPaths") != ""
    ):
        msg = "The loaded web service is unowned or has overrides; it was left unchanged."
        raise HeinzelError(msg)
    # ExecStart's machine property includes argv[]; compare its complete fixed vector, not an executable substring.
    prefix = f"{{ path=/bin/sh ; argv[]=/bin/sh {launcher} ; ignore_errors=no ;"
    starts = values.get("ExecStart", "")
    if not starts.startswith(prefix) or starts.count("argv[]=") != 1:
        msg = "The loaded web command differs from its owned integration; it was left unchanged."
        raise HeinzelError(msg)
    pid = values.get("MainPID", "")
    return True, int(pid) if pid.isdigit() and int(pid) > 0 else None


def launchd_state(stdout: str, record: dict[str, JsonValue] | None, unit: str) -> tuple[bool, int | None]:
    """Whether the manager's `print` answer names the exact owned job loaded, and its process.

    Raises:
        HeinzelError: If the loaded job is unowned or differs from its owned integration.
    """
    if record is None:
        msg = "An unowned web service is loaded; it was left unchanged."
        raise HeinzelError(msg)
    paths = re.findall(r"(?m)^\s*path = (.+)$", stdout)
    expected = plistlib.loads(str(record["content"]).encode())["ProgramArguments"]
    programs = re.findall(r"(?m)^\s*program = (.+)$", stdout)
    match = re.search(r"(?ms)^\s*arguments = \{\n(.*?)^\s*\}", stdout)
    arguments = [line.strip() for line in match[1].splitlines()] if match else []
    if paths != [unit] or programs != ["/bin/sh"] or arguments != expected:
        msg = "The loaded web job differs from its owned integration; it was left unchanged."
        raise HeinzelError(msg)
    pids = re.findall(r"(?m)^\s*pid = ([1-9]\d*)$", stdout, flags=re.ASCII)
    return True, int(pids[0]) if len(pids) == 1 else None


class Repairable(Protocol):
    """What `web_finding` uses of the web service."""

    def historical_record(self, record: dict[str, JsonValue] | None, /, *, content: bool = True) -> bool: ...
    def install(self, port: int) -> object: ...
    def uninstall(self) -> object: ...
    def status(self) -> WebStatus: ...
    def refresh(self, target: str) -> HeadRefresh: ...


class Journal(Protocol):
    """What `web_finding` reads of a pending launcher transition."""

    path: Path

    def load(self) -> Any: ...  # noqa: ANN401 - the transition's own record type, read for its kind and old port


def transition_command(kind: str, old: dict[str, JsonValue]) -> str:
    """The one command that finishes a pending launcher transition: its own install (recorded port) or uninstall."""
    return f"hz ui install --port {old['port']}" if kind == "web-launcher-migrate" else "hz ui uninstall"


def transition_problem(transition: Journal) -> str:
    """`WebStatus.problem` of a pending launcher transition: what stopped, and the exact command that finishes it."""
    try:
        pending = transition.load()
    except (OSError, ValueError, HeinzelError) as error:
        return (
            f"The web launcher transition record {transition.path} does not match this installation "
            f"({cause(error)}); it and its recovery fences were kept, and no command finishes it by itself."
        )
    what = "migration" if pending.kind == "web-launcher-migrate" else "removal"
    return (
        f"A web launcher {what} stopped half way. Run `{transition_command(pending.kind, pending.old)}` to finish "
        "it; the desktop app and `hz system update` also finish it by themselves."
    )


def own_pending_migration(transition: Journal, generation: str) -> int | None:
    """The recorded port of an interrupted migration to the server's own `generation`; None for anything else.

    That server runs the new launcher, so the migration got past its replacement: `hz ui install` finishes it after
    validating the journal again. A removal, another generation or an unreadable record is left to `hz ui status`.
    """
    try:
        pending = transition.load()
    except (OSError, ValueError, HeinzelError):
        return None
    if pending.kind != "web-launcher-migrate" or pending.new is None or pending.new["generation"] != generation:
        return None
    return int(str(pending.old["port"]))


def web_finding(record: dict[str, JsonValue] | None, service: Repairable, transition: Journal) -> RepairFinding | None:
    """An unfinished launcher transition (finished by its own command) or a historical launcher (migrated)."""
    if os.path.lexists(transition.path):
        pending = transition.load()
        port = int(str(pending.old["port"]))
        migrate = pending.kind == "web-launcher-migrate"
        return RepairFinding(
            check=WEB_CHECK,
            problem="A change of the web launcher stopped half way; its recovery fences hold every installation "
            "change until it finishes.",
            action=f"Finish it: {transition_command(pending.kind, pending.old)}",
            apply=(lambda: _done(service.install(port), "finished the launcher migration"))
            if migrate
            else (lambda: _done(service.uninstall(), "finished the launcher retirement")),
            automatic=True,
        )
    if record is not None and service.historical_record(record):
        port = int(str(record["port"]))
        return RepairFinding(
            check=WEB_CHECK,
            problem="The web launcher was written by an earlier hz; the web service needs it migrated.",
            action=f"Migrate it: hz ui install --port {port}",
            apply=lambda: _done(service.install(port), f"migrated the web launcher on port {port}"),
            automatic=True,
        )
    return None if record is None else _stale_finding(service)


def _stale_finding(service: Repairable) -> RepairFinding | None:
    """A web server that serves an older version than the installed one, or is loaded but does not answer."""
    status = service.status()
    if status.ready and status.version != __version__:
        problem = f"The web server still runs hz {status.version}, but hz {__version__} is installed."
    elif status.loaded and not status.ready and status.pid is not None and status.problem in {None, UNANSWERED}:
        problem = f"The web server (pid {status.pid}) is loaded but does not answer."
    else:
        return None

    def restart() -> str:
        refreshed = service.refresh(__version__)
        if refreshed.status != "verified":
            raise HeinzelError(refreshed.detail or f"The web server did not restart into hz {__version__}.")
        return f"restarted the web server into hz {__version__}"

    return RepairFinding(
        check=WEB_CHECK,
        problem=problem,
        action="Restart it through its service manager and wait for the new server to answer",
        apply=restart,
        automatic=True,
    )


def _done(_result: object, said: str) -> str:
    return said
