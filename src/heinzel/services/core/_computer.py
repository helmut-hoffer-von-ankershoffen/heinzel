"""What people call the computer hz runs on: a person at another device has to know which one to walk to."""

import platform
import subprocess
from socket import gethostname

from heinzel.spec._text import clean_text

LONGEST = 64
"""Characters kept: a name on a card, never a paragraph."""


def computer_name() -> str:
    """The name its owner gave it (macOS: System Settings, General, About), else its host name; empty if it has none.

    Asked anew each time, a few milliseconds: a name kept after one failed look would stand until hz starts again, as
    would the old one after somebody renamed the computer.
    """
    return _clean(_given()) or _clean(_host().removesuffix(".local"))


def _given() -> str:
    if platform.system() != "Darwin":
        return ""
    try:
        done = subprocess.run(
            ["/usr/sbin/scutil", "--get", "ComputerName"], check=False, capture_output=True, text=True, timeout=5
        )
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""
    return done.stdout if done.returncode == 0 else ""


def _host() -> str:
    try:
        return gethostname()
    except OSError:
        return ""


def _clean(name: str) -> str:
    return " ".join(clean_text(name).split())[:LONGEST].strip()
