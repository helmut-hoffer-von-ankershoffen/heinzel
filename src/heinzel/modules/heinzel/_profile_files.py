"""The files in which a person told Claude Code or Codex what they want of it (ADR 0218).

hz looks only whether one is there. It reads one when its person presses for that very file, and keeps nothing of it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import os
import re
import stat
from pathlib import Path
from typing import Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._profile_models import FileOf, FoundFile, TakenFile

_MOST: Final = 200_000
"""So many bytes one may have."""
_NAMED: Final = re.compile(r"(?m)^\s*(?:[-*]\s+)?@(\S+)")


def _place(of: FileOf) -> Path:
    variable, folder, name = {
        "claude-code": ("CLAUDE_CONFIG_DIR", ".claude", "CLAUDE.md"),
        "codex": ("CODEX_HOME", ".codex", "AGENTS.md"),
    }[of]
    said = os.environ.get(variable)
    return (Path(said).expanduser() if said else Path.home() / folder) / name


def _plain(about: os.stat_result) -> bool:
    return stat.S_ISREG(about.st_mode) and 0 < about.st_size <= _MOST


def found_files() -> list[FoundFile]:
    """Those that are there, without opening one."""
    both: tuple[FileOf, ...] = ("claude-code", "codex")
    said = list[FoundFile]()
    for of in both:
        place = _place(of)
        try:
            there = _plain(place.lstat())
        except OSError:
            continue
        if there:
            said.append(FoundFile(of=of, file=str(place)))
    return said


def taken_file(of: FileOf) -> TakenFile:
    """The text of one of them.

    Raises:
        HeinzelError: If it is not there, or no plain text of that size.
    """
    place = _place(of)
    try:
        with os.fdopen(os.open(place, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as opened:
            text = opened.read(_MOST + 1).decode() if _plain(os.fstat(opened.fileno())) else None
    except (OSError, UnicodeDecodeError):
        text = None
    if text is None or len(text.encode()) > _MOST:
        msg = f"{place} can't be read: it is no plain text file of up to 200 kB"
        raise HeinzelError(msg)
    return TakenFile(of=of, file=str(place), text=text.strip(), others=list(dict.fromkeys(_NAMED.findall(text))))


__all__ = ["found_files", "taken_file"]
