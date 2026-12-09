"""The web server's background watcher: `hz system doctor heal` once the server answers, then every 5 minutes.

The daemon can't repair itself while its service manager does not run it, so the web server (and the Mac app, in
`desktop/src/self-heal.js`) asks the installed hz to look and repair. The child is the installed tool, not this
process's code, so it compares against the version that is installed even when this server still runs an older one.
Only a standard tool installation watches: a development checkout or a disposable desktop session never does.
"""

import logging
import subprocess
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from threading import Event, Thread

from heinzel import HeinzelError
from heinzel._adapter_system import SYSTEM_RUNNER
from heinzel.kernel import Installation, subprocess_environment
from heinzel.kernel._desktop_isolation import desktop_isolated
from heinzel.kernel._logging import log_event

log = logging.getLogger(__name__)

INTERVAL_SECONDS = 300.0
HEAL_TIMEOUT_SECONDS = 900.0
"""A repair may wait for a tick after sleep (3 minutes) and restart both services."""
HEAL = ("system", "doctor", "heal")
STOP_WAIT_SECONDS = 1.0
"""How long stopping waits for the watcher thread; a running child is never waited for."""


def installed_hz(installation: Installation) -> list[str] | None:
    """The installed tool's `hz system doctor heal`; None outside a standard tool installation."""
    if desktop_isolated() or not installation.is_tool:
        return None
    try:
        entries = installation.tool_entrypoints()
    except (HeinzelError, OSError):
        return None
    executable = next((entry for entry in entries if entry.name == "hz"), None)
    return None if executable is None else [str(executable), *HEAL]


def heal_command(kernel: object) -> list[str] | None:
    """`installed_hz` of the kernel's installation; None when it has none it can name."""
    resolve = getattr(kernel, "resolve", None)
    try:
        installation = resolve(Installation) if resolve is not None else None
    except (HeinzelError, LookupError, OSError):
        return None
    return installed_hz(installation) if isinstance(installation, Installation) else None


QUIET_ENVIRONMENT = {"HZ_UPDATE_CHECK": "false", "PYTHONDONTWRITEBYTECODE": "1"}
"""The child neither checks for updates nor writes bytecode into the tool: it starts while `uv tool install --force`
may be replacing that tool, and a `__pycache__` it created mid-removal made uv fail with "Directory not empty" (the
0.9.78 candidate's supervised e2e lane)."""


def _run(command: Sequence[str]) -> int:
    env = subprocess_environment() | QUIET_ENVIRONMENT | {"HZ_CALLER": "web-self-heal"}
    return SYSTEM_RUNNER.run(command, timeout=HEAL_TIMEOUT_SECONDS, env=env).returncode


class SelfHealWatcher:
    """Runs the background repair once the server has started, then every `interval` seconds, until stopped."""

    def __init__(
        self,
        command: Callable[[], list[str] | None],
        started: Callable[[], bool],
        *,
        interval: float = INTERVAL_SECONDS,
        run: Callable[[Sequence[str]], int] = _run,
    ) -> None:
        """`command` names the installed hz's heal (None: nothing to watch); `started` says the server answers."""
        self.command, self.started, self.interval, self.run = command, started, interval, run
        self._stop = Event()
        self._thread: Thread | None = None

    def start(self) -> None:
        """Start watching in a daemon thread."""
        self._thread = Thread(target=self._loop, name="hz-self-heal", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop, waiting briefly for the thread; a child that is running finishes on its own."""
        self._stop.set()
        if self._thread is not None:
            self._thread.join(STOP_WAIT_SECONDS)

    def _loop(self) -> None:
        while not self.started():
            if self._stop.wait(0.5):
                return
        while not self._stop.is_set():
            self.once()
            if self._stop.wait(self.interval):
                return

    def once(self) -> int | None:
        """One check; its exit code, or None when there is nothing to watch or it could not run."""
        command = self.command()
        if command is None:
            return None
        try:
            code = self.run(command)
        except (OSError, subprocess.SubprocessError) as exc:
            log_event(log, "web.self_heal", level=logging.WARNING, outcome="error", error=str(exc))
            return None
        log_event(log, "web.self_heal", exit_code=code)
        return code


@contextmanager
def healing(command: Callable[[], list[str] | None], started: Callable[[], bool]) -> Generator[SelfHealWatcher]:
    """Watch while the block runs (the server's run loop); stopped when it ends.

    Yields:
        The started watcher.
    """
    watcher = SelfHealWatcher(command, started)
    watcher.start()
    try:
        yield watcher
    finally:
        watcher.stop()
