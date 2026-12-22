"""The trial start of a newly installed hz, before anything restarts into it (ADR 0116): slow is not broken.

It runs `hz ui serve` as the restart would, on throwaway folders. A trial that ended by itself, or answered as
something else, proves that this hz doesn't start here. One that still runs proves nothing: on a busy computer a
background process gets little of the processor and of the disk. So its own progress counts, the CPU time it uses, and
not the clock on the wall; if it doesn't get there, the update is tried again later.
"""

import contextlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from http import HTTPStatus
from pathlib import Path
from typing import Any, cast

import psutil

from heinzel._adapter_system import SYSTEM_CLOCK, SYSTEM_RUNNER
from heinzel.kernel import clean_text, redact_emails, user_config_dir
from heinzel.modules.system._trial_start import TrialOutcome, TrialStart
from heinzel.ports import Clock, ProcessRunner, RunningProcess
from heinzel.spec._redaction import REDACTED, redact_secrets
from heinzel.spec._telemetry import looks_like_credential

END_SECONDS = 600.0
"""A trial that still makes progress is waited for this long."""
STALL_SECONDS = 120.0
"""A trial that used no CPU time for this long makes no progress."""
LOOK_SECONDS = 2.0
"""How often its CPU time is read."""
POLL_SECONDS = 0.1
PROGRESS = 0.01
"""CPU seconds that count as progress: what the system clocks can tell apart."""
ANSWER_SECONDS = 10.0
"""How long one request may take. A server that is only slow to answer is asked again."""
STOP_SECONDS = 15.0
"""How long the trial's server may take to stop, and to be gone once it was killed."""

ERROR_LINES, ERROR_LENGTH, ERROR_BYTES = 6, 200, 16 * 1024
"""How much of what the trial wrote to its error output is kept: its last lines, each cut."""

TRIAL_DIRECTORIES = {
    "HZ_STATE_DIR": "state",
    "HZ_DATA_DIR": "data",
    "HZ_CACHE_DIR": "cache",
    "HZ_LOG_DIR": "log",
    "HZ_SYSTEM_DAEMON__UNIT_DIR": "units",
}
"""Where a trial start keeps what it writes: empty folders of its own, never the live ones."""
CONFIGURATION = ("skills", "workflows")
"""The folders beside `config.toml` that are configuration, where the same folder holds hz's state and data as well."""

_OUTSIDE = frozenset({signal.SIGHUP, signal.SIGINT, signal.SIGKILL, signal.SIGTERM})
"""Signals that come from somebody else: a log-out, a shutdown, a system short of memory. They prove nothing."""

INTERRUPTIBLE = (
    "import os, signal, sys; signal.signal(signal.SIGINT, signal.SIG_DFL); os.execvp(sys.argv[1], sys.argv[1:])"
)
"""Starts a trial's command with SIGINT at its default, in the same process (it replaces itself with the command).

A process started by a background shell job or under `nohup` ignores SIGINT, and every child inherits that. The trial
is stopped with SIGINT, so a server that started with SIGINT ignored would stop the trial only after the wait and the
kill. A function run between fork and exec would do the same, but is not safe in a process with threads.
"""
ERRORS = "import os, sys; os.dup2(os.open(sys.argv.pop(1), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), 2); "
"""Before that: its error output goes into the file named first, for the reason when it doesn't start."""


def interruptible(command: Sequence[str], errors: Path | None = None) -> list[str]:
    """`command`, started so that SIGINT stops it whatever this process inherited for that signal."""
    if errors is None:
        return [sys.executable, "-I", "-S", "-c", INTERRUPTIBLE, *command]
    return [sys.executable, "-I", "-S", "-c", ERRORS + INTERRUPTIBLE, str(errors), *command]


def copy_configuration(config: Path, copy: Path, shared: Collection[Path] = ()) -> None:
    """Copy the configuration folder; where it is one of the `shared` folders, only what is configuration.

    On macOS the configuration, the state and the data are one folder by default. All of it was copied for every trial
    and deleted after it, tens of thousands of receipts, which took minutes at background priority.
    """
    copy.mkdir(parents=True, exist_ok=True)
    if not config.is_dir():
        return
    whole = partial(shutil.copytree, symlinks=True, ignore_dangling_symlinks=True, dirs_exist_ok=True)
    if config.resolve() not in {folder.expanduser().resolve() for folder in shared}:
        whole(config, copy)
        return
    for entry in config.iterdir():
        if entry.suffix == ".toml" and entry.is_file():
            shutil.copy2(entry, copy / entry.name)
        elif entry.name in CONFIGURATION and entry.is_dir():
            whole(entry, copy / entry.name)


def trial_environment(
    scratch: Path, environ: Mapping[str, str], config: Path, shared: Collection[Path] = ()
) -> dict[str, str]:
    """The environment of a trial start: a throwaway copy of the configuration, empty folders for everything else.

    The trial reads the same settings and plugins as the restart would, but anything it writes (state, data, cache,
    logs, the configuration) lands in `scratch`, which is deleted after it; it neither checks nor installs updates.
    """
    env = {key: value for key, value in environ.items() if key != "HEINZEL_UI_RESUME"}
    copy = scratch / "config"
    copy_configuration(config, copy, shared)
    env["HZ_CONFIG_HOME"] = str(copy)
    for variable, name in TRIAL_DIRECTORIES.items():
        (scratch / name).mkdir(parents=True, exist_ok=True)
        env[variable] = str(scratch / name)
    env["HZ_AUTO_UPDATE"] = "false"
    env["HZ_UPDATE_CHECK"] = "false"
    return env


def ready_trial(shared: Collection[Path]) -> Callable[[str], TrialStart]:
    """`trial_start` for a tool whose state or data folders are `shared`, with all its code loaded.

    To be called before anything is installed: afterwards the tool folder this process loads from holds another hz.
    """
    trial = partial(trial_start, shared=tuple(shared))
    _ = (cpu_seconds(os.getpid()), private_lines(""), TrialStart(outcome="started"), SYSTEM_CLOCK.monotonic())
    return trial


def trial_start(  # noqa: PLR0913 - the two ends, then the seams tests replace, all by keyword
    version: str,
    timeout: float = END_SECONDS,
    command: Sequence[str] | None = None,
    runner: ProcessRunner = SYSTEM_RUNNER,
    *,
    stall: float = STALL_SECONDS,
    clock: Clock = SYSTEM_CLOCK,
    shared: Collection[Path] = (),
) -> TrialStart:
    """Whether the installed hz starts a web app server that answers with `version`, before this one restarts into it.

    It runs `hz ui serve` as the restart would, on a free port with its own token, against a throwaway copy of the
    configuration and empty folders (`trial_environment`), asks `/api/lifecycle`, then stops it and deletes what
    it wrote. Nothing of this server or its live folders is touched, so a failure changes nothing here.

    It is waited for while it uses CPU time, at most `timeout` seconds, and `stall` seconds without any.
    """
    command = list(command or [sys.executable, "-m", "heinzel", "ui", "serve", "--port", "0", "--no-browser"])
    began = clock.monotonic()
    # The verdict is known once the server stopped. A child that still writes into the throwaway folders while they
    # are deleted (ENOTEMPTY, seen live on 0.9.78) must not turn a finished trial into an error: that left the
    # update's daemon mutation pending under the still running web server, which fenced the daemon for hours.
    try:
        with tempfile.TemporaryDirectory(prefix="hz-trial-", ignore_cleanup_errors=True) as folder:
            scratch = Path(folder)
            env = trial_environment(scratch, os.environ, user_config_dir(), shared)
            prepared = clock.monotonic() - began
            errors = scratch / "errors.txt"
            try:
                child = runner.spawn(interruptible(command, errors), env=env, capture=True)
            except (FileNotFoundError, NotADirectoryError, PermissionError) as exc:  # this tool folder has no Python
                return TrialStart(outcome="missing", errors=private_lines(str(exc)))
            watch = _Watch(child, version, clock, timeout, stall)
            try:
                outcome, code = watch.verdict()
            finally:
                _stop(child)
                watch.reader.join(1)
                if child.stdout is not None and not watch.reader.is_alive():  # else a grandchild still holds the pipe
                    child.stdout.close()
            return TrialStart(
                outcome=outcome,
                exit_code=code,
                seconds=round(clock.monotonic() - began, 1),
                prepare_seconds=round(prepared, 1),
                cpu_seconds=None if watch.used is None else round(watch.used, 1),
                load=_load(),
                cores=os.cpu_count(),
                errors=[] if outcome == "started" else private_lines(_tail(errors)),
            )
    except OSError as exc:  # no room or no memory for a trial says nothing about the new hz
        return TrialStart(
            outcome="unprepared",
            seconds=round(clock.monotonic() - began, 1),
            load=_load(),
            cores=os.cpu_count(),
            errors=private_lines(f"{type(exc).__name__}: {exc.strerror or exc}"),
        )


@dataclass
class _Watch:
    """One running trial: when it is ready, when it is over, and whether it still makes progress."""

    child: RunningProcess
    version: str
    clock: Clock
    timeout: float
    stall: float
    used: float | None = None
    """The CPU seconds it used so far, with its children; None while the system doesn't say."""

    def __post_init__(self) -> None:
        """Read its output for the session link, on a thread: a pipe has no time limit."""
        self._link: str | None = None
        self._seen: float | None = None
        self.reader = threading.Thread(target=self._read, name="hz-trial-output", daemon=True)
        self.reader.start()

    def _read(self) -> None:
        with contextlib.suppress(OSError, ValueError):  # closed meanwhile
            for line in self.child.stdout or ():
                if _session(line) is not None:
                    self._link = line
                    return

    def verdict(self) -> tuple[TrialOutcome, int | None]:
        """How the trial went, and its exit code when it ended by itself."""
        begun = moved = self.clock.monotonic()
        look = begun
        while True:
            code = self.child.poll()
            if self._link is not None and (answer := _answer(self._link, self.version)) is not None:
                return ("started" if answer else "wrong-answer"), None
            if code is not None:
                return ("stopped" if -code in _OUTSIDE else "ended"), code
            now = self.clock.monotonic()
            if now >= look:
                look = now + LOOK_SECONDS
                if self._moved():
                    moved = now
            if now - begun >= self.timeout:
                return "slow", None
            if now - moved >= self.stall:
                return "stalled", None
            self.clock.sleep(POLL_SECONDS)

    def _moved(self) -> bool:
        """Whether it used CPU time since the last look; a system that doesn't say counts as progress."""
        used, before = cpu_seconds(self.child.pid), self._seen
        if used is None:
            return True
        self._seen, self.used = used, max(used, self.used or 0.0)  # a child that ended takes its time with it
        return before is None or abs(used - before) >= PROGRESS


def cpu_seconds(pid: int) -> float | None:
    """The CPU seconds the process `pid` and its children used so far; None when the system doesn't say."""
    total = 0.0
    try:
        process = psutil.Process(pid)
        total = _used(process)
        family = process.children(recursive=True)
    except (psutil.Error, OSError):
        return total or None
    for child in family:
        with contextlib.suppress(psutil.Error, OSError):
            total += _used(child)
    return total


def _used(process: psutil.Process) -> float:
    times: Any = process.cpu_times()
    return float(times.user) + float(times.system)


def _stop(child: RunningProcess) -> None:
    """Stop the trial's server, and what it started when it has to be killed. Never raises: the verdict stands."""
    with contextlib.suppress(OSError):
        child.send_signal(signal.SIGINT)
    try:
        child.wait(STOP_SECONDS)
    except subprocess.TimeoutExpired:
        family: list[psutil.Process] = []
        with contextlib.suppress(psutil.Error, OSError):
            family = psutil.Process(child.pid).children(recursive=True)
        with contextlib.suppress(OSError):
            child.kill()
        for process in family:  # psutil checks that the number still names the same process
            with contextlib.suppress(psutil.Error, OSError):
                process.kill()
        with contextlib.suppress(subprocess.TimeoutExpired):  # it waits for the disk; it is gone after that
            child.wait(STOP_SECONDS)


def _session(line: str) -> tuple[int, str] | None:
    """The port and token of the session link in `line`; None when it is something else."""
    url = urllib.parse.urlsplit(line.strip())
    token = urllib.parse.parse_qs(url.fragment).get("token", [""])[0]
    try:
        port = url.port
    except ValueError:
        return None
    return (port, token) if url.scheme == "http" and url.hostname == "127.0.0.1" and port and token else None


def _answer(line: str, version: str) -> bool | None:
    """Whether the server whose session link is `line` answers `/api/lifecycle` with `version`; None: not yet."""
    session = _session(line)
    if session is None:
        return False
    port, token = session
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}/api/lifecycle", headers={"Authorization": f"Bearer {token}"}
    )
    try:
        with urllib.request.urlopen(request, timeout=ANSWER_SECONDS) as response:  # noqa: S310 - checked above
            answer: object = json.loads(response.read(64 * 1024))
    except urllib.error.HTTPError as exc:
        with exc:
            return None if exc.code == HTTPStatus.SERVICE_UNAVAILABLE else False
    except OSError:  # too slow to answer, or not listening yet
        return None
    except ValueError:
        return False
    return isinstance(answer, dict) and cast("dict[str, object]", answer).get("version") == version


def _load() -> float | None:
    try:
        return round(os.getloadavg()[0], 1)
    except OSError:
        return None


def _tail(path: Path) -> str:
    try:
        with path.open("rb") as file:
            file.seek(max(0, path.stat().st_size - ERROR_BYTES))
            return file.read(ERROR_BYTES).decode("utf-8", "replace")
    except OSError:
        return ""


_PATH = re.compile(r"(?:~|\.{1,2})?/[^\s'\"`,;:()]+")
_QUERY = re.compile(r"(?<=[^\s?#])[?#][^\s'\"]{1,2000}")
_INPUT = re.compile(r"(input_value=)[^\n]{0,2000}?(?=, input_type=|\]|$)")


_BOX = tuple("\u2502\u256d\u2570\u2500\u250c\u2514\u251c")
_FRAME = re.compile(r"[\w-]+\.py:\d+ in [\w<>.]+")


def private_lines(text: str) -> list[str]:
    """The last lines of an error output, short and without secrets, addresses, links' queries, values and paths.

    hz draws a traceback in a box that breaks long lines, also in the middle of a path: of a box, only where each call
    was is kept.
    """
    lines = [line for raw in text.splitlines() if (line := _plain(" ".join(clean_text(raw).split())))]
    return [_private(line) for line in lines[-ERROR_LINES:]]


def _plain(line: str) -> str:
    if line.startswith(_BOX):
        frame = _FRAME.search(line)
        return "" if frame is None else frame.group()
    return line if line.strip("^~ ") else ""


def _private(line: str) -> str:
    line = _QUERY.sub("", _INPUT.sub(rf"\1{REDACTED}", line))
    line = _PATH.sub(lambda found: name if (name := Path(found.group()).name).endswith(".py") else "a file", line)
    line = redact_emails(redact_secrets(line))
    if looks_like_credential(line, free_text=True):
        return REDACTED
    return line if len(line) <= ERROR_LENGTH else line[: ERROR_LENGTH - 1].rstrip() + "\u2026"


# What people read -----------------------------------------------------------------------------------------------------


def tried_start(answer: TrialStart | bool) -> TrialStart:
    """What a trial said; a bare no is one that ended."""
    if isinstance(answer, TrialStart):
        return answer
    return TrialStart(outcome="started" if answer else "ended")


def trial_reason(version: str, trial: TrialStart) -> str:
    """Why the trial start of hz `version` didn't work, in one short sentence without a full stop."""
    code, after = trial.exit_code, "" if trial.seconds is None else f" after {_span(trial.seconds)}"
    how = "" if code is None else f" with exit code {code}" if code >= 0 else f" with signal {-code}"
    said = {
        "ended": f"ended by itself{how}{after}",
        "wrong-answer": f"started, but didn't answer as hz {version}",
        "missing": "couldn't be run",
        "stopped": f"was stopped by something else while it was starting{after}",
        "unprepared": f"got no trial start: {' '.join(trial.errors) or 'its folders could not be prepared'}",
        "stalled": f"was still starting{after} and had stopped making progress{_figures(trial)}",
    }
    return f"hz {version} {said.get(trial.outcome) or f'was still starting{after}{_figures(trial)}'}"


def _figures(trial: TrialStart) -> str:
    said: list[str] = []
    if trial.cpu_seconds is not None:
        said.append(f"it had {_span(trial.cpu_seconds)} of processor time")
    if trial.load is not None and trial.cores:
        said.append(f"load {trial.load:g} on {trial.cores} cores")
    return f" ({', '.join(said)})" if said else ""


def _span(seconds: float) -> str:
    whole = round(seconds)
    if whole >= 120:  # noqa: PLR2004 - two minutes
        return f"{round(whole / 60)} minutes"
    return "1 second" if whole == 1 else f"{whole} seconds"


def put_back_message(current: str, why: str | None, tried: tuple[str, TrialStart] | None) -> str:
    """The one plain message after an update that was put back, with what happens next."""
    if tried is None:
        return (
            f"The automatic update didn't install exactly the announced versions ({why}), so hz {current} and its "
            "plugins were put back as they were and keep running. It will try again in 6 hours."
        )
    version, trial = tried
    back = f"hz {current} and its plugins were put back as they were and keep running."
    if trial.broken:
        return (
            f"hz {version} was installed but didn't start: {trial_reason(version, trial)}. {back} That update won't be "
            "tried again; a newer one will."
        )
    return f"hz {version} was installed but didn't finish starting: {trial_reason(version, trial)}. {back}"
