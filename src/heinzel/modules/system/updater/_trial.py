"""The trial start of a newly installed hz, before anything restarts into it (ADR 0116): slow is not broken.

It runs `hz ui serve` as the restart would, on throwaway folders. A trial that ended by itself, or answered as
something else, proves that this hz doesn't start here. One that still runs proves nothing: on a busy computer a
background process gets little of the processor and of the disk. So its own progress counts, the CPU time it uses, and
not the clock on the wall; if it doesn't get there, the update is tried again later.
"""

__lazy_modules__ = [
    "heinzel.modules.system.updater._adapter_trial_guard",
]

import contextlib
import errno
import http.client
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
from collections import deque
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from http import HTTPStatus
from pathlib import Path
from typing import Any, NamedTuple, cast

import psutil

from heinzel._adapter_system import SYSTEM_CLOCK, SYSTEM_RUNNER
from heinzel.kernel import user_config_dir
from heinzel.modules.system._trial_start import TrialOutcome, TrialStart
from heinzel.modules.system.updater._adapter_trial_guard import GUARD
from heinzel.ports import Clock, ProcessRunner, RunningProcess

END_SECONDS = 600.0
"""A trial that still makes progress is waited for this long."""
STALL_SECONDS = 120.0
"""A trial that used no CPU time for this long makes no progress."""
LOOK_SECONDS = 2.0
"""How often its CPU time is read."""
POLL_SECONDS = 0.1
READ_SECONDS = 5.0
"""How long the rest of the trial's output may take once it is over."""
PROGRESS = 0.01
"""CPU seconds that count as progress: what the system clocks can tell apart."""
ANSWER_SECONDS = 10.0
"""How long one request may take. A server that is only slow to answer is asked again."""
STOP_SECONDS = 15.0
"""How long the trial's server may take to stop, and to be gone once it was killed."""

OUTPUT_LINES, OUTPUT_LENGTH = 500, 4096
"""How much of what the trial writes is held in memory, for its error; none of it is written anywhere."""
CALLS = 3
"""How many of the calls that led to its error are kept."""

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


def guarded(command: Sequence[str], scratch: Path) -> list[str]:
    """`command` under `GUARD`, for this process and the trial's folder `scratch`."""
    return [sys.executable, "-I", "-S", "-c", GUARD, str(os.getpid()), str(scratch), *command]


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
    env["TYPER_STANDARD_TRACEBACK"] = "1"  # not the drawn one, which breaks long paths: `known_failure` reads it
    return env


def ready_trial(shared: Collection[Path]) -> Callable[[str], TrialStart]:
    """`trial_start` for a tool whose state or data folders are `shared`, with all its code loaded.

    To be called before anything is installed: afterwards the tool folder this process loads from holds another hz.
    """
    trial = partial(trial_start, shared=tuple(shared))
    _ = (cpu_seconds(os.getpid()), TrialStart(outcome="started"), SYSTEM_CLOCK.monotonic(), SYSTEM_RUNNER, GUARD)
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
            try:
                child = runner.spawn(guarded(command, scratch), env=env, capture=True)
            except (FileNotFoundError, NotADirectoryError, PermissionError) as exc:  # this tool folder has no Python
                return TrialStart(outcome="missing", error=_error(exc))
            watch = _Watch(child, version, clock, timeout, stall)
            try:
                outcome, code = watch.verdict()
            finally:
                _stop(child)
                watch.reader.join(READ_SECONDS)
                if child.stdout is not None and not watch.reader.is_alive():  # else a grandchild still holds the pipe
                    child.stdout.close()
            error, where = known_failure(watch.lines) if outcome != "started" else (None, [])
            if outcome == "ended" and error is not None and not SCARCE.isdisjoint(error.split()):
                outcome = "starved"
            return TrialStart(
                outcome=outcome,
                exit_code=code,
                seconds=round(clock.monotonic() - began, 1),
                prepare_seconds=round(prepared, 1),
                cpu_seconds=None if watch.used is None else round(watch.used, 1),
                load=_load(),
                cores=os.cpu_count(),
                error=error
                if outcome in {"ended", "starved"}
                else None,  # else it is the KeyboardInterrupt that stopped it
                where=where,
            )
    except Exception as exc:  # noqa: BLE001 - no room for a trial, or its own mistake: no word about the new hz
        seconds = round(clock.monotonic() - began, 1)
        return own_failure(exc).model_copy(update={"seconds": seconds, "load": _load(), "cores": os.cpu_count()})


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
        self.lines: deque[str] = deque(maxlen=OUTPUT_LINES)
        self._seen: float | None = None
        self.reader = threading.Thread(target=self._read, name="hz-trial-output", daemon=True)
        self.reader.start()

    def _read(self) -> None:
        """Read all of its output, to the end: a full pipe would hold the trial up."""
        if self.child.stdout is None:
            return
        pipe: Any = getattr(self.child.stdout, "buffer", self.child.stdout)  # bytes: any output can be read
        rest = ""
        with contextlib.suppress(OSError, ValueError):  # closed meanwhile
            while raw := pipe.readline(OUTPUT_LENGTH):
                line: str = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
                if self._link is None and (link := _LINK.search(rest + line)) is not None and _session(link.group()):
                    self._link = link.group()
                else:
                    self.lines.append(line)
                rest = "" if line.endswith("\n") else line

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
        exc.close()
        return None if exc.code == HTTPStatus.SERVICE_UNAVAILABLE else False
    except (OSError, http.client.IncompleteRead):  # too slow to answer, not listening yet, or cut off
        return None
    except (ValueError, http.client.HTTPException):  # no JSON, or not even HTTP
        return False
    return isinstance(answer, dict) and cast("dict[str, object]", answer).get("version") == version


def _load() -> float | None:
    try:
        return round(os.getloadavg()[0], 1)
    except OSError:
        return None


_LINK = re.compile(re.escape("http://127.0.0.1:") + r"\d+/\S*#\S+(?=\s)")
"""The session link, once it is there to its end: half a token would get a refusal, and that a verdict."""
_CALL = re.compile(r'\s+File "[^"]*/heinzel/((?:\w+/)*\w+)\.py", line (\d{1,6})(?:, in |$)')
_ANY_CALL = re.compile(r'\s+File "')
_TYPE = re.compile(r"(?:[A-Za-z_]\w*\.)*([A-Za-z_]\w{0,60})(?::|(?:\s*$))")
_NUMBER = re.compile(r"\[Errno (\d{1,3})\]")
SCARCE = frozenset(
    ["MemoryError", "TimeoutError", "TimeoutExpired", "EAGAIN", "EDQUOT", "EMFILE", "ENFILE", "ENOMEM", "ENOSPC"]
)
"""Errors that say what the computer lacked, room, memory or time, and nothing about the new hz."""
PACKAGE = Path(__file__).parents[3]
"""The folder of the `heinzel` package, which the new hz has as well: it was installed over this one."""


def known_failure(lines: Iterable[str], package: Path = PACKAGE) -> tuple[str | None, list[str]]:
    """The type of the last error in a trial's output, and the last calls inside hz that led to it.

    Only names hz itself knows: a type that ends a traceback, and `module:line` for a file this package really has.
    What an error says is free text. It can hold a path, a name from the calendar or a password in plain words, which
    no pattern finds reliably, so none of it is kept.
    """
    error, calls, inside = None, list[str](), False
    for line in lines:
        if _ANY_CALL.match(line):
            if not inside:  # the next traceback, of the error that followed from this one
                inside, calls = True, []
            call = _CALL.match(line)
            if call is not None and (package / f"{call[1]}.py").is_file():
                calls.append(f"{'.'.join(('heinzel', *call[1].split('/'))).removesuffix('.__init__')}:{call[2]}")
        elif inside and line.strip() and not line[0].isspace():
            inside, named = False, _TYPE.match(line)
            number = _NUMBER.search(line)
            error = None if named is None else _numbered(named[1], None if number is None else int(number[1]))
    return error, calls[-CALLS:]


def _numbered(name: str, number: int | None) -> str:
    code = None if number is None else errno.errorcode.get(number)
    return name if code is None else f"{name} {code}"


def _error(exc: BaseException) -> str:
    return _numbered(type(exc).__name__, exc.errno if isinstance(exc, OSError) else None)


def own_failure(exc: BaseException) -> TrialStart:
    """A trial that never came to a verdict because of `exc`: with its type and place, without its words."""
    calls: list[str] = []
    trace = exc.__traceback__
    while trace is not None:
        if (name := str(trace.tb_frame.f_globals.get("__name__"))).split(".")[0] == "heinzel":
            calls.append(f"{name}:{trace.tb_lineno}")
        trace = trace.tb_next
    return TrialStart(outcome="unprepared", error=_error(exc), where=calls[-CALLS:])


# What people read -----------------------------------------------------------------------------------------------------


class Tried(NamedTuple):
    """A version and how its trial went."""

    version: str
    trial: TrialStart
    ends: BaseException | None = None
    """What asked this process to end during the trial; to be raised once everything is put back."""


def tried_start(trial: Callable[[str], TrialStart | bool], version: str) -> Tried:
    """What `trial` says about `version`; a bare no is one that ended. Never raises: the new hz is installed already."""
    try:
        answer = trial(version)
    except Exception as exc:  # noqa: BLE001 - without a verdict the old hz comes back, whatever went wrong
        return Tried(version, own_failure(exc))
    except BaseException as exc:  # noqa: BLE001 - the same, and then it ends
        return Tried(version, own_failure(exc), exc)
    if isinstance(answer, TrialStart):
        return Tried(version, answer)
    return Tried(version, TrialStart(outcome="started" if answer else "ended"))


def trial_reason(version: str, trial: TrialStart) -> str:
    """Why the trial start of hz `version` didn't work, in one short sentence without a full stop."""
    code, after = trial.exit_code, "" if trial.seconds is None else f" after {_span(trial.seconds)}"
    how = "" if code is None else f" with exit code {code}" if code >= 0 else f" with signal {-code}"
    if code == os.EX_CONFIG:  # hz ends so for settings it can't use, and `hz system doctor` names them
        how += ", which means a setting it can't use,"
    said = {
        "ended": f"ended by itself{how}{after}{_place(trial)}",
        "wrong-answer": f"started, but didn't answer as hz {version}",
        "missing": "couldn't be run",
        "starved": f"ended for lack of room, memory or time{after}{_place(trial)}",
        "stopped": f"was stopped by something else while it was starting{after}",
        "unprepared": f"could not be tried{_place(trial)}",
        "stalled": f"was still starting{after} and had stopped making progress{_figures(trial)}",
    }
    return f"hz {version} {said.get(trial.outcome) or f'was still starting{after}{_figures(trial)}'}"


def _place(trial: TrialStart) -> str:
    said = [trial.error] if trial.error else []
    if trial.where:
        module, _, line = trial.where[-1].partition(":")
        said.append(f"in {module}, line {line}")
    return f" ({' '.join(said)})" if said else ""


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
