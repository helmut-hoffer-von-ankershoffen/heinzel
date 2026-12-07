"""Small pieces of the web service: the reason behind a failure, the manager's own words, a detached start."""

import subprocess
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol

from pydantic import JsonValue

from heinzel import HeinzelError
from heinzel._adapter_system import SYSTEM_RUNNER

REASON_LIMIT = 300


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
