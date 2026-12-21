"""Bounded launchctl and systemctl children and the parsers of what they print."""

__lazy_modules__ = [
    "heinzel.modules.system.daemon._units",
]

import os
import re
import selectors
import stat
import subprocess
import time
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Never

from heinzel import HeinzelError
from heinzel.kernel import ProcessOutcome
from heinzel.kernel._lifecycle_repair import NeedsPersonError, PersonAction
from heinzel.modules.system.daemon._units import LABEL, STOP_SECONDS, THROTTLE_SECONDS

MAX_SERVICE_MANAGER_OUTPUT = 1_000_000
MANAGER_TIMEOUT = 5


def launchctl_quiescent_output(output: str) -> bool:
    """Whether the documented legacy list format holds no daemon record."""
    labels = _launchctl_records(output)
    return labels is not None and LABEL not in labels


def _launchctl_records(output: str) -> dict[str, str] | None:
    """Each label's PID column from the documented legacy list format; any unexpected record fails closed."""
    if len(output.encode("utf-8")) > MAX_SERVICE_MANAGER_OUTPUT:
        return None
    lines = output.splitlines()
    if not lines or lines[0].split() != ["PID", "Status", "Label"]:
        return None
    labels: dict[str, str] = {}
    expected_columns = 3
    for line in lines[1:]:
        parts = line.split()
        if (
            len(parts) != expected_columns
            or (parts[0] != "-" and not parts[0].isdigit())
            or not re.fullmatch(r"-?[0-9]+", parts[1])
            or parts[2] in labels
        ):
            return None
        labels[parts[2]] = parts[0]
    return labels


def _manager_environment(command: list[str]) -> dict[str, str]:
    if command[0] != "/usr/bin/systemctl":
        return {"PATH": "/usr/bin:/bin", "LANG": "C", "HOME": str(Path.home())}
    runtime = f"/run/user/{os.getuid()}"
    return {
        "PATH": "/usr/bin:/bin",
        "LANG": "C",
        "XDG_RUNTIME_DIR": runtime,
    }


def _manager_deadline(command: list[str]) -> float:
    target = f"gui/{os.getuid()}/{LABEL}"
    timeout = MANAGER_TIMEOUT
    if command == ["/bin/launchctl", "kickstart", "-k", target]:
        # A resident handover waits for the old supervisor to stop before launchd can respawn it.
        timeout += STOP_SECONDS + THROTTLE_SECONDS
    elif command == ["/bin/launchctl", "kickstart", target]:
        timeout += THROTTLE_SECONDS
    return time.monotonic() + timeout


def bounded_manager_command(
    command: list[str], *, deadline: float | None = None, env: dict[str, str] | None = None
) -> ProcessOutcome:
    """Bound a manager child; never signal a reaped or unknown process."""
    process = subprocess.Popen(  # noqa: S603 - fixed absolute launchctl and fixed subcommands
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=env if env is not None else _manager_environment(command),
    )
    deadline = deadline if deadline is not None else _manager_deadline(command)
    captured = bytearray()
    truncated = False
    try:
        if process.stdout is None:
            return ProcessOutcome(None, "", "")
        with selectors.DefaultSelector() as selector:
            selector.register(process.stdout, selectors.EVENT_READ)
            while time.monotonic() < deadline:
                events = selector.select(max(0, deadline - time.monotonic()))
                if not events:
                    break
                chunk = os.read(process.stdout.fileno(), 65536)
                if not chunk:
                    break
                captured.extend(chunk)
                if len(captured) > MAX_SERVICE_MANAGER_OUTPUT:
                    truncated = True
                    break
        if truncated or time.monotonic() >= deadline:
            return ProcessOutcome(None, "", "", truncated=truncated)
        try:
            status = process.wait(timeout=max(0.01, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            return ProcessOutcome(None, "", "")
        return ProcessOutcome(status, captured.decode("utf-8"), "")
    finally:
        if process.poll() is None:
            with suppress(ProcessLookupError, PermissionError):
                process.kill()
            with suppress(subprocess.TimeoutExpired):
                process.wait(timeout=1)
        if process.stdout is not None:
            process.stdout.close()


# Retain the internal lifecycle probe name used by the Linux session acceptance harness.
quiescence_command = bounded_manager_command


def linux_user_manager_identity(run_root: Path = Path("/run")) -> tuple[int, ...] | None:
    """Observe the private manager socket and its physical, safely owned parent directories."""
    try:
        uid = os.getuid()
        parents = [run_root, run_root / "user"]
        runtime = run_root / "user" / str(uid)
        for path in parents:
            info = path.lstat()
            if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
                return None
        directory = runtime.lstat()
        systemd = (runtime / "systemd").lstat()
        socket = (runtime / "systemd/private").lstat()
        if (
            not stat.S_ISDIR(directory.st_mode)
            or directory.st_uid != uid
            or directory.st_mode & 0o022
            or not stat.S_ISDIR(systemd.st_mode)
            or systemd.st_uid != uid
            or systemd.st_mode & 0o022
            or not stat.S_ISSOCK(socket.st_mode)
            or socket.st_uid != uid
        ):
            return None
    except OSError:
        return None
    else:
        return directory.st_dev, directory.st_ino, systemd.st_dev, systemd.st_ino, socket.st_dev, socket.st_ino


def systemd_quiescent_unit(output: str, name: str) -> bool:
    """Require the documented unit properties, including an empty queued-job property."""
    values: dict[str, str] = {}
    for line in output.splitlines():
        key, separator, value = line.partition("=")
        if not separator or key in values:
            return False
        values[key] = value
    required = {"Id", "LoadState", "ActiveState", "SubState", "Job"}
    if not required.issubset(values) or set(values) - required - {"MainPID", "ControlPID"}:
        return False
    if (
        values["Id"] != name
        or values["LoadState"] not in {"loaded", "not-found"}
        or values["ActiveState"] != "inactive"
        or values["SubState"] != "dead"
        or values["Job"] != ""
    ):
        return False
    if name.endswith(".service") and values["LoadState"] == "loaded":
        return values.get("MainPID") == values.get("ControlPID") == "0"
    return all(values.get(key, "0") == "0" for key in ("MainPID", "ControlPID"))


def launchctl_records(output: str) -> dict[str, str] | None:
    """Parse the same complete service-manager listing used by normal lifecycle checks."""
    return _launchctl_records(output)


LAUNCHCTL = "/bin/launchctl"
LOGIN_ITEMS = "System Settings > General > Login Items & Extensions"
LOGIN_ITEMS_PANE = "x-apple.systempreferences:com.apple.LoginItems-Settings.extension"


def manager_words(result: subprocess.CompletedProcess[str]) -> str:
    """The last line the manager said, with its exit status."""
    detail = (result.stderr or result.stdout).strip().splitlines()
    return f"{detail[-1][:300]}, exit {result.returncode}" if detail else f"exit {result.returncode}"


def launchd_disabled(output: str) -> bool:
    """Whether `launchctl print-disabled DOMAIN` lists the daemon's label as disabled (`=> disabled` or `=> true`)."""
    return re.search(rf'(?m)^\s*"{re.escape(LABEL)}" => (disabled|true)\s*$', output) is not None


BOOTOUT_SECONDS = 95.0
"""How long a bootout may take to finish: launchd returns before the job has gone, at the latest after the
`ExitTimeOut` the resident supervisor has to drain (`STOP_SECONDS`), plus launchd's own bookkeeping."""
STOPPING = frozenset({0, 36})
"""What `launchctl bootout` exits with while the job stops: accepted, or EINPROGRESS ("Operation now in progress")."""
BOOTOUT_POLL_SECONDS = 0.2


def booted_out(
    run: Callable[[list[str]], subprocess.CompletedProcess[str]],
    service: str,
    *,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> bool:
    """Wait until launchd no longer lists `service` (`launchctl print` fails); False if it still does in time."""
    deadline = clock() + BOOTOUT_SECONDS
    while run([LAUNCHCTL, "print", service]).returncode == 0:
        if clock() >= deadline:
            return False
        sleep(BOOTOUT_POLL_SECONDS)
    return True


def require_manager_change(run: Callable[[list[str]], subprocess.CompletedProcess[str]], command: list[str]) -> None:
    """Run one change of the daemon's registration; a refusal names the manager's own words and the fix.

    A launchd `bootstrap` of a label that is still loaded (its bootout had not finished) is booted out, awaited until
    launchd no longer lists it, and asked once more. A label launchd keeps disabled names `launchctl enable`; another
    refusal names the Login Items switch, where macOS blocks a background item by policy.

    Raises:
        HeinzelError: If the manager refuses the change.
        NeedsPersonError: If launchd refuses a load in a way only the person can fix (Login Items).
    """
    result = run(command)
    if result.returncode == 0:
        return
    words = manager_words(result)
    if command[:2] == [LAUNCHCTL, "bootout"] and result.returncode in STOPPING and booted_out(run, command[2]):
        return
    if command[:2] != [LAUNCHCTL, "bootstrap"]:
        msg = f"The verified user manager refused the daemon change ({words})."
        raise HeinzelError(msg)
    domain = command[2]
    service = f"{domain}/{LABEL}"
    if run([LAUNCHCTL, "print", service]).returncode == 0:
        stopped = run([LAUNCHCTL, "bootout", service])
        if stopped.returncode in STOPPING and not booted_out(run, service):
            msg = f"launchd still lists the daemon {BOOTOUT_SECONDS:g} seconds after its bootout ({words})."
            raise HeinzelError(msg)
        retry = run(command) if stopped.returncode in STOPPING else stopped
        if retry.returncode == 0:
            return
        msg = f"launchd still had the daemon loaded and would not replace it ({words}; then {manager_words(retry)})."
    elif launchd_disabled(run([LAUNCHCTL, "print-disabled", domain]).stdout):
        msg = f"launchd keeps the daemon disabled ({words}). Run `launchctl enable {service}`, then retry."
    else:
        msg = (
            f"launchd refused to load the daemon ({words}). If {LOGIN_ITEMS} does not allow Heinzel in the "
            "background, allow it there (macOS blocks a background item by policy), then retry."
        )
        where = (
            f'Open {LOGIN_ITEMS}, find Heinzel (or hz) under "Allow in the Background" and turn it on. If the '
            "switch is greyed out, your organization manages it: ask your IT administrator to allow it."
        )
        raise NeedsPersonError(msg, PersonAction(where, LOGIN_ITEMS_PANE))
    raise HeinzelError(msg)


def install_incomplete(error: BaseException, detail: str) -> HeinzelError:
    """The refusal of an install that did not complete, with its cause; a person's step stays one."""
    msg = f"The daemon installation did not complete: {error} {detail}"
    return NeedsPersonError(msg, error.person) if isinstance(error, NeedsPersonError) else HeinzelError(msg)


def refuse_unconfirmed_load(
    run: Callable[[list[str]], subprocess.CompletedProcess[str]], platform: str, uid: int
) -> Never:
    """Refuse because the manager does not list the daemon after its load was accepted, naming why.

    On macOS it asks `launchctl print` and `print-disabled` and names both answers. A label launchd accepted, does
    not list and does not keep disabled is what Background Task Management does to a background item macOS or the
    organization blocks: only the person can allow it, so the error points at the exact settings page.

    Raises:
        HeinzelError: Always, naming what launchd or systemd answered.
        NeedsPersonError: When macOS or the organization blocks the background item.
    """
    if platform != "darwin":
        msg = "systemd did not confirm the daemon's timer as enabled and active after loading it."
        raise HeinzelError(msg)
    domain = f"gui/{uid}"
    printed = run([LAUNCHCTL, "print", f"{domain}/{LABEL}"])
    disabled = run([LAUNCHCTL, "print-disabled", domain])
    if disabled.returncode == 0 and launchd_disabled(disabled.stdout):
        msg = (
            f"launchd accepted the daemon but does not list it (`launchctl print`: {manager_words(printed)}) and "
            f"keeps its label disabled. Run `launchctl enable {domain}/{LABEL}`, then retry."
        )
        raise HeinzelError(msg)
    state = "enabled" if disabled.returncode == 0 else f"unknown ({manager_words(disabled)})"
    msg = (
        f"launchd accepted the daemon's bootstrap but does not list it afterwards (`launchctl print`: "
        f"{manager_words(printed)}; label {state}). macOS or your organization blocks Heinzel in the background."
    )
    where = (
        f'Open {LOGIN_ITEMS}, find Heinzel (or hz) under "Allow in the Background" and turn it on. If the switch is '
        "greyed out, your organization manages it: ask your IT administrator to allow it."
    )
    raise NeedsPersonError(msg, PersonAction(where, LOGIN_ITEMS_PANE))
