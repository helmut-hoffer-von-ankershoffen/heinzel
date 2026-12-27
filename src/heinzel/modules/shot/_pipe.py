"""A browser hz starts for one picture, and the pipe hz tells it what to do through.

The two ends of the pipe are open files of the two programs alone: no port listens, so no other program can steer the
browser. It has no window, an empty folder of its own that goes with it, and no way to any server but hz's own. It
ends when it is told to, and by itself when the pipe closes, so none is left behind when hz is stopped.
"""

import fcntl
import json
import os
import select
import signal
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Final, Self

from pydantic import JsonValue

from heinzel import HeinzelError

type Params = dict[str, JsonValue]
"""What a command says or an event tells."""

_READ_BYTES = 1 << 16
_ABOVE = 10
"""The pipe's own ends stay above this number: the browser wants them as 3 and 4."""
_ENDING_SECONDS = 5.0
STOPPED: Final = "The browser stopped before the picture was there. Try again."
LATE: Final = "The browser did not answer in time. Try again when the computer is less busy."
PASSED_ON: Final = ("PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "XDG_RUNTIME_DIR")


def arguments(program: Path, folder: Path, port: int) -> list[str]:
    """How the browser is started: silent, on its own, and with a way to hz's server only."""
    return [
        str(program),
        "--headless=new",
        "--remote-debugging-pipe",
        f"--user-data-dir={folder}",
        "--no-first-run",
        "--no-default-browser-check",
        "--use-mock-keychain",
        "--password-store=basic",
        "--disable-background-networking",
        "--disable-component-update",
        "--disable-default-apps",
        "--disable-extensions",
        "--disable-sync",
        "--disable-breakpad",
        "--metrics-recording-only",
        "--mute-audio",
        "--hide-scrollbars",
        "--proxy-server=http://127.0.0.1:9",  # nobody there: every address but hz's own ends here
        f"--proxy-bypass-list=<-loopback>;127.0.0.1:{port}",
        "--webrtc-ip-handling-policy=disable_non_proxied_udp",  # calls speak UDP, which passes no proxy and no gate
    ]


class Browser:
    """One running browser; use it as a context, it is over afterwards."""

    def __init__(self, command: list[str], clock: Callable[[], float] = time.monotonic) -> None:
        """Start it."""
        self._clock = clock
        self._number = 0
        self._rest = bytearray()
        self._answers: dict[int, Params] = {}
        self._events: deque[Params] = deque()
        self.pid, self._out, self._in = _start(command)
        self._over = False

    def __enter__(self) -> Self:
        """The browser, running."""
        return self

    def __exit__(self, *_exc: object) -> None:
        """End it, and wait until it is gone."""
        self.end()

    def send(self, method: str, params: Params | None = None, session: str | None = None) -> int:
        """Give one command and go on; its number.

        Raises:
            HeinzelError: If the browser is gone.
        """
        self._number += 1
        message: Params = {"id": self._number, "method": method, "params": params or {}}
        if session is not None:
            message["sessionId"] = session
        rest = json.dumps(message).encode() + b"\0"
        try:
            while rest:
                rest = rest[os.write(self._out, rest) :]
        except OSError as exc:
            raise HeinzelError(STOPPED) from exc
        return self._number

    def call(
        self,
        method: str,
        params: Params | None = None,
        session: str | None = None,
        *,
        until: float,
        event: Callable[[Params], None],
    ) -> Params:
        """Give one command and return its answer; `event` hears what happens meanwhile.

        Raises:
            HeinzelError: If there is no answer by `until`, or it is a refusal.
        """
        number = self.send(method, params, session)
        while number not in self._answers:
            if self._clock() >= until:
                raise HeinzelError(LATE)
            self.hear(until, event)
        answer = self._answers.pop(number)
        if isinstance(problem := answer.get("error"), dict):
            msg = f"The browser could not do its part ({method}: {problem.get('message')})."
            raise HeinzelError(msg)
        result = answer.get("result")
        return result if isinstance(result, dict) else {}

    def hear(self, until: float, event: Callable[[Params], None]) -> None:
        """Wait for the next message, at most `until`, and give `event` each event there is.

        Raises:
            HeinzelError: If the browser is gone.
        """
        if not self._events:
            ready, _, _ = select.select([self._in], [], [], max(0.0, until - self._clock()))
            if not ready:
                return
            read = os.read(self._in, _READ_BYTES)
            if not read:
                raise HeinzelError(STOPPED)
            self._rest += read
            *whole, rest = self._rest.split(b"\0")
            self._rest = bytearray(rest)
            for text in whole:
                message = json.loads(text)
                if (number := message.get("id")) is not None:
                    self._answers[number] = message
                else:
                    self._events.append(message)
        while self._events:
            event(self._events.popleft())

    def end(self) -> None:
        """End the browser this object started and no other; a second time does nothing."""
        if self._over:
            return
        self._over = True
        for descriptor in (self._out, self._in):  # the browser ends when its pipe closes
            os.close(descriptor)
        for number in (None, signal.SIGTERM, signal.SIGKILL):
            if number is not None:
                os.kill(self.pid, number)  # our own child, not waited for yet: the number is still its own
            end = self._clock() + _ENDING_SECONDS
            while self._clock() < end or number is signal.SIGKILL:
                if os.waitpid(self.pid, os.WNOHANG)[0]:
                    return
                time.sleep(0.02)


def _start(command: list[str]) -> tuple[int, int, int]:
    """Start `command` with the pipe as its files 3 and 4; its number, where to write and where to read.

    Raises:
        HeinzelError: If it can't be started.
    """
    theirs_in, ours_out = os.pipe()
    ours_in, theirs_out = os.pipe()
    given: list[int] = []
    try:
        given = [fcntl.fcntl(end, fcntl.F_DUPFD_CLOEXEC, _ABOVE) for end in (theirs_in, theirs_out)]
        pid = os.posix_spawn(
            command[0],
            command,
            {name: os.environ[name] for name in PASSED_ON if name in os.environ},
            file_actions=[
                (os.POSIX_SPAWN_OPEN, 0, os.devnull, os.O_RDONLY, 0),
                (os.POSIX_SPAWN_OPEN, 1, os.devnull, os.O_WRONLY, 0),
                (os.POSIX_SPAWN_OPEN, 2, os.devnull, os.O_WRONLY, 0),
                (os.POSIX_SPAWN_DUP2, given[0], 3),
                (os.POSIX_SPAWN_DUP2, given[1], 4),
            ],
            setpgroup=0,
        )
    except OSError as exc:
        os.close(ours_out)
        os.close(ours_in)
        msg = f"The browser {command[0]} can't be started ({exc.strerror})."
        raise HeinzelError(msg) from exc
    finally:
        for end in (theirs_in, theirs_out, *given):
            os.close(end)
    return pid, ours_out, ours_in
