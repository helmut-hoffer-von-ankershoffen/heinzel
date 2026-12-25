"""Bounded desktop quit lifecycle shared by installation and explicit update."""

import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path

from heinzel.heads import _desktop_widget as widget
from heinzel.heads._desktop_log import step
from heinzel.kernel._desktop_isolation import desktop_isolated

QUIT_SECONDS = 20.0
"""How long `hz app install --restart` waits for an open app to quit.

`heinzel.modules.system.updater._update_rules` mirrors it.
"""
REOPEN_BEHIND = "HEINZEL_APP_REOPEN_BEHIND"
"""Set to 1 for an `hz app install --restart` nobody saw begin: the app then opens again without coming to the front.

A variable and no option: an hz that does not know it opens the app as before instead of refusing the update.
"""
_QUIT_POLL_SECONDS = 0.5
_QUIT_SCRIPT = ("on run argv", "tell application (item 1 of argv) to quit", "end run")
"""osascript runs it. The Mac app knows the installer's quit by that sender and may refuse it (`staysOpen`)."""
_REFUSED = b"(-128)"
"""How osascript names the refusal, in every language: macOS answers "user cancelled" for an app that stays open."""


def is_open(bundle: Path) -> bool:
    """Whether the app at `bundle` is open now: one of its processes runs, not counting the native app's widgets.

    macOS keeps the widget extension running after the app quits; the installer stops it on its own (`quiesce`), so
    it never means the person has to quit anything.
    """
    return not desktop_isolated() and bundle_in_use(bundle, besides=bundle / widget.WIDGET_EXECUTABLE)


def bundle_in_use(bundle: Path, *, besides: Path | None = None) -> bool:
    """Whether a process runs inside the bundle or its translocated copy, excluding `besides`."""
    result = subprocess.run(["/bin/ps", "-ww", "-axo", "comm="], check=True, stdout=subprocess.PIPE, timeout=10)
    prefix = os.fsencode(bundle) + b"/"
    translocated = b"/AppTranslocation/"
    name = b"/" + os.fsencode(bundle.name) + b"/"
    skip = None if besides is None else os.fsencode(besides)
    return any(
        line != skip and (line.startswith(prefix) or (translocated in line and name in line))
        for line in result.stdout.splitlines()
    )


def quit_app(  # noqa: PLR0913 - the seams a test replaces: the clock, the wait, the quit and the check
    bundle: Path,
    *,
    wait: float = QUIT_SECONDS,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    run: Callable[..., "subprocess.CompletedProcess[bytes]"] = subprocess.run,
    running: Callable[[Path], bool] = is_open,
) -> bool | None:
    """Ask the open app to quit with an Apple event and wait up to `wait` seconds; whether it is gone.

    It never signals the process: an app that is still open after `wait` (an unsaved-changes dialog, no Automation
    permission) stays open and the caller defers. The path goes in as an argument, never into the script.

    None, at once, when the app refused: somebody uses it. Whoever quits it from then on does not do so for hz, so the
    caller never opens it again.
    """
    if desktop_isolated():
        return False
    with step("install", "quit", path=str(bundle)) as result:
        command = ["/usr/bin/osascript", *(part for line in _QUIT_SCRIPT for part in ("-e", line)), str(bundle)]
        try:
            answer = run(command, check=False, capture_output=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            result["asked"] = False
        else:
            if answer.returncode and _REFUSED in answer.stderr:
                result["outcome"] = "refused"
                return None
        deadline = clock() + wait
        while running(bundle):
            if clock() >= deadline:
                result["outcome"] = "open"
                return False
            sleep(_QUIT_POLL_SECONDS)
        result["outcome"] = "gone"
        return True
