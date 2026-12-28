"""The small program that asks what macOS brings along about a text, `heinzel-mind` (ADR 0235).

One of it for the whole process. It starts with the first question, answers through a pipe, and ends once nobody has
asked for a while; what it holds in memory goes with it. It runs without a network and can't write a file. When it is
gone, or does not answer in time, that is an answer too: a word for the reason, no exception and no text in a log.
"""

import atexit
import contextlib
import json
import logging
import os
import platform
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Final

from heinzel.services.core._logging import log_event

logger = logging.getLogger(__name__)

PROGRAM: Final = Path(__file__).parent / "mind" / "heinzel-mind"
SANDBOX: Final = "/usr/bin/sandbox-exec"
RULES: Final = (
    "(version 1)(allow default)(deny network*)(deny file-write*)"
    '(deny process-exec*)(allow process-exec* (literal (param "PROGRAM")))'
    "(deny appleevent-send)(deny job-creation)(deny lsopen)"
    '(deny mach-lookup (global-name "com.apple.nsurlsessiond")(global-name "com.apple.pasteboard.1"))'
)
FIRST_MACOS: Final = 26
IDLE: Final = 60.0
"""Seconds without a question after which it ends."""
_LOOK: Final = 0.1
_LINE: Final = 1024 * 1024
"""Letters of one answer; a longer one ends the program."""

type Answer = Mapping[str, Any]
"""What it said: `problem` is empty, or one word for why there is no answer."""


def missing() -> str:
    """Why this computer can't have it, as one word; empty when it can."""
    if str(sys.platform) != "darwin":
        return "no-mac"
    first = platform.mac_ver()[0].split(".")[0]
    if not first.isdigit() or int(first) < FIRST_MACOS:
        return "too-old"
    return "" if PROGRAM.is_file() and Path(SANDBOX).is_file() else "no-program"


def command() -> list[str]:
    """How it is started: without a network, without a file to write, and it can start nothing."""
    program = os.path.realpath(PROGRAM)
    return [SANDBOX, "-D", f"PROGRAM={program}", "-p", RULES, program]


class MindProgram:
    """The running program, and who waits for which answer."""

    def __init__(self, start: Callable[[], list[str]] = command, *, idle: float = IDLE) -> None:
        """`start`: the command line; a test gives one of its own."""
        self._start, self._idle = start, idle
        self._lock = threading.Lock()
        self._process: subprocess.Popen[bytes] | None = None
        self._waiting: dict[int, tuple[threading.Event, dict[str, Any]]] = {}
        self._number = 0
        self._last = 0.0

    @property
    def running(self) -> bool:
        """Whether it is there now."""
        process = self._process
        return process is not None and process.poll() is None

    @property
    def pid(self) -> int | None:
        """Its process number while it runs."""
        return self._process.pid if self._process is not None and self.running else None

    def ask(self, op: str, *, seconds: float, stopped: Callable[[], bool] = lambda: False, **what: Any) -> Answer:  # noqa: ANN401 - one line of JSON
        """Ask one thing and wait for it, `seconds` at most."""
        done, said = threading.Event(), dict[str, Any]()
        with self._lock:
            self._number += 1
            number = self._number
            self._last = time.monotonic()
            for _ in range(2):  # it may just have ended by itself
                if not self.running and not self._begin():
                    return {"problem": "no-program"}
                self._waiting[number] = done, said
                if self._write({"id": number, "op": op, **what}):
                    break
                del self._waiting[number]
                self._end()
            else:
                return {"problem": "no-program"}
        until = time.monotonic() + seconds
        why = ""
        while not done.wait(_LOOK):
            why = "stopped" if stopped() else "slow" if time.monotonic() > until else ""
            if why:
                break
        with self._lock:
            self._waiting.pop(number, None)
            self._last = time.monotonic()
            if why and not done.is_set():
                self._write({"id": 0, "op": "cancel", "of": number})
                return {"problem": why}
        return said

    def _write(self, line: dict[str, Any]) -> bool:
        process = self._process
        if process is None or process.stdin is None:
            return False
        try:
            process.stdin.write(json.dumps(line, ensure_ascii=False).encode() + b"\n")
            process.stdin.flush()
        except OSError:
            return False
        return True

    def _begin(self) -> bool:
        try:
            process = subprocess.Popen(  # noqa: S603 - hz's own program, and nothing of a text in its arguments
                self._start(),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,  # what a framework prints could quote the text
                cwd="/",
                env={"HOME": str(Path.home()), "LANG": "C.UTF-8"},
                start_new_session=True,
            )
        except OSError as error:
            log_event(logger, "ai.local_mind.not_started", level=logging.WARNING, error=type(error).__name__)
            return False
        self._process = process
        threading.Thread(target=self._listen, args=(process,), name="hz-mind-hears", daemon=True).start()
        threading.Thread(target=self._watch, args=(process,), name="hz-mind-rests", daemon=True).start()
        return True

    def _listen(self, process: "subprocess.Popen[bytes]") -> None:
        assert process.stdout is not None  # noqa: S101 - asked for above
        with contextlib.suppress(OSError, ValueError), process.stdout:
            while line := process.stdout.readline(_LINE):
                try:
                    said = json.loads(line)
                    number = said["id"]
                except (ValueError, KeyError, TypeError):
                    break  # half a line or none of ours: what follows can't be trusted either
                if type(number) is not int:
                    break
                with self._lock:
                    if waits := self._waiting.pop(number, None):
                        waits[1].update(said)
                        waits[0].set()
        with self._lock:
            if self._process is process:
                self._end()

    def _watch(self, process: "subprocess.Popen[bytes]") -> None:
        """End it once nobody has asked for `idle` seconds."""
        while process.poll() is None:
            time.sleep(min(self._idle, 1.0) / 2)
            with self._lock:
                if self._process is not process:
                    return
                if not self._waiting and time.monotonic() - self._last > self._idle:
                    self._end()

    def _end(self) -> None:
        """Let it go; whoever still waits gets no answer. Under the lock."""
        process, self._process = self._process, None
        for done, said in self._waiting.values():
            said["problem"] = "ended"
            done.set()
        self._waiting.clear()
        if process is None:
            return
        with contextlib.suppress(OSError):
            if process.stdin is not None:
                process.stdin.close()
        with contextlib.suppress(OSError):
            process.kill()  # the child this object started, by its own handle
        with contextlib.suppress(subprocess.TimeoutExpired):
            process.wait(2)

    def close(self) -> None:
        """End it now."""
        with self._lock:
            self._end()


THE_PROGRAM: Final = MindProgram()
"""The one of this process: a service is built anew when a setting changes, the program is not."""
atexit.register(THE_PROGRAM.close)


__all__ = ["FIRST_MACOS", "IDLE", "THE_PROGRAM", "Answer", "MindProgram", "missing"]
