"""Ask the person at this Mac themself, with a finger or the login password, before one thing is allowed (ADR 0199).

A press in the app shows that somebody has the app's sign-in, and any program of the same account can get that. So the
process that writes the yes down asks macOS itself, and macOS asks the person. No proof travels, so none can be forged:
every program can make the window appear, but only hz's own question brings hz an answer.

Nothing is allowed when macOS can't ask, nobody answers, or the answer is no. One question stands at a time, and after
a no it is quiet for a while, so that nobody is worn down by asking.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import subprocess
import sys
import threading
import time
from collections.abc import Callable
from typing import Final

from heinzel.services.core._signed_app import asking_program
from heinzel.services.install._own_python import isolated
from heinzel.spec._errors import HeinzelError

SECONDS: Final = 60.0
"""How long the window waits for an answer."""
QUIET: Final = 30.0
"""Seconds after a no, or no answer, in which hz does not ask again."""
YES: Final = "yes"
"""What the asking process says when macOS does; anything else is an error's number."""
MODULE: Final = "heinzel.services.core._owner_check"
"""hz's own way to ask, where the signed Mac app is not there to do it under its name."""
OPTION: Final = "--ask-person"
"""What the Mac app is started with to ask and do nothing else (`PersonCheck.swift`)."""
_SPARE: Final = 5.0
"""Seconds the asking program has beyond the time of its window, before it is ended."""
_NOTHING: Final = "so nothing is allowed"
_WRONG: Final = ("-1", "-8")
_CANCELLED: Final = "-2"
_TOO_LATE: Final = "-9"

type Asks = Callable[[str, float], str | None]
"""Asks with a sentence for so many seconds: `YES`, macOS's number for another end, or None when nobody answered."""


def _by_macos(does: str, seconds: float) -> str | None:
    """Let a process of its own ask: it takes its window away when the time is over, and what breaks breaks there.

    macOS names the program that asks, so the signed Mac app does it where there is one that can.
    """
    app = asking_program()
    program = [str(app), OPTION] if app is not None else [sys.executable, *isolated(), "-m", MODULE]
    try:
        done = subprocess.run(  # noqa: S603 - the signed app or this interpreter; the sentence is no command
            [*program, f"{seconds:g}", does],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=seconds + _SPARE,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return None
    except OSError:
        return ""
    return done.stdout.decode(errors="replace").strip() if done.returncode == 0 else ""


class PersonHere:
    """The one place where hz asks for the person themself."""

    def __init__(self, asks: Asks | None = None, *, system: str = sys.platform) -> None:
        """`asks` stands in for macOS in a test."""
        self._asks, self._system = asks or _by_macos, system
        self._one_at_a_time, self._quiet_until = threading.Lock(), 0.0

    def missing(self) -> str:
        """Why nobody can be asked on this computer, in plain words; empty on a Mac."""
        return "" if self._system == "darwin" else "hz can only ask you yourself on a Mac"

    def confirm(self, does: str) -> None:
        """Return when the person has said yes with their finger or password; `does` follows "is trying to".

        Raises:
            HeinzelError: In every other case, with a reason in plain words.
        """
        if why := self.missing():
            msg = f"{why}, {_NOTHING}"
            raise HeinzelError(msg)
        if not self._one_at_a_time.acquire(blocking=False):
            msg = "Your Mac asks you something already; answer that first"
            raise HeinzelError(msg)
        try:
            if (left := self._quiet_until - time.monotonic()) > 0:
                msg = f"You have just not confirmed this; press again in {left:.0f} seconds"
                raise HeinzelError(msg)
            said = self._asks(does, SECONDS)
            if said == YES:
                return
            self._quiet_until = time.monotonic() + QUIET
            raise HeinzelError(_why(said))
        finally:
            self._one_at_a_time.release()


def _why(said: str | None) -> str:
    if said is None or said == _TOO_LATE:
        return f"Nobody confirmed it on your Mac within {SECONDS:.0f} seconds, {_NOTHING}"
    if said == _CANCELLED:
        return f"You did not confirm it, {_NOTHING}"
    if said in _WRONG:
        return f"The finger or the password was wrong, {_NOTHING}"
    return f"Your Mac could not ask you, {_NOTHING}; unlock it, sit at it and press again"


__all__ = ["MODULE", "OPTION", "QUIET", "SECONDS", "YES", "PersonHere"]
