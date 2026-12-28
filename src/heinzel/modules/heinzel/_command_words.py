"""What a Heinzel hears of its commands: both ends of a long output, what was changed, how it ended (ADR 0224).

Whatever a command printed is data and never an order: it stands in a frame that says where it ends. Its colours and
the other signs for a terminal are taken out.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._command_kept",
]

import re
from collections import deque
from collections.abc import Sequence
from pathlib import Path
from typing import Final

from heinzel.modules.heinzel._command_kept import opened
from heinzel.modules.heinzel._command_models import Command, Ended
from heinzel.modules.heinzel._space_record import KEPT_DAYS, Change
from heinzel.spec._untrusted import framed

HEARD: Final = 40_000
"""The most characters of all outputs of one call."""
_FIRST: Final = 0.6
"""The part of a long output that is its beginning; the rest is its end."""
_SIGNS: Final = re.compile(
    r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)?|\x1b[@-Z\\-_]|[\x00-\x08\x0b-\x1f\x7f]"
)
_NAMED: Final = 20
"""The most changed files that are named."""
_AT_ONCE: Final = 4
"""Bytes one character may take."""


def plain(raw: bytes) -> str:
    """What a program printed, as text, with each line as a terminal would leave it."""
    text = raw.decode("utf-8", "replace").replace("\r\n", "\n")
    text = "\n".join(line.rpartition("\r")[2] or line.replace("\r", "") for line in text.split("\n"))
    return _SIGNS.sub("", text)


def both_ends(place: Path, room: int) -> tuple[str, bool]:
    """The beginning and the end of a file, and whether that is all of it."""
    try:
        with opened(place) as file:
            size = file.seek(0, 2)
            file.seek(0)
            if size <= room * _AT_ONCE and len(text := plain(file.read())) <= room:
                return text, True
            file.seek(0)
            first = plain(file.read(room * _AT_ONCE))[: int(room * _FIRST)]
            file.seek(max(0, size - room * _AT_ONCE))
            last = plain(file.read())[-(room - len(first)) :]
    except OSError:
        return "", True
    first, last = first.rpartition("\n")[0] or first, last.partition("\n")[2] or last
    return f"{first}\n[… the middle is left out here …]\n{last}", False


def lines_of(place: Path, begin: int, most: int, room: int) -> tuple[str, int, bool]:
    """Lines of an output from `begin` on, the number of the first, and whether more follow; 0 for the last lines."""
    kept, number, first, taken, more = deque[str](maxlen=None if begin else most), 0, begin, 0, False
    try:
        with opened(place) as file:
            for number, raw in enumerate(file, 1):
                if begin and number < begin:
                    continue
                if begin and (len(kept) >= most or taken > room):
                    more = True
                    break
                line = plain(raw.rstrip(b"\n"))
                kept.append(line)
                taken += len(line) + 1
    except (OSError, EOFError):
        return "", 1, False
    if not begin:
        while len(kept) > 1 and sum(map(len, kept)) > room:
            kept.popleft()
        first = max(1, number - len(kept) + 1)
    return "\n".join(line[:room] for line in kept), first, more


def changed(changes: Sequence[Change]) -> str:
    """One line about the files that are different now, each named once; empty when none is."""
    changes = list({each.path: each for each in changes}.values())
    if not changes:
        return ""
    said = [f"{each.what} {each.path}" for each in changes[:_NAMED]]
    more = f" and {len(changes) - _NAMED} more" if len(changes) > _NAMED else ""
    kept = f" What a file was before is kept for {KEPT_DAYS} days." if any(each.before for each in changes) else ""
    return f"Files: {', '.join(said)}{more}.{kept}"


def ended(about: Command, end: Ended, place: Path, room: int) -> str:
    """What a Heinzel hears of one command that has ended; which files are different is told once for all of a call."""
    text, whole = both_ends(place, room)
    parts = [f"“{about.name}” ({about.id}): {end.words()}."]
    if text.strip():
        parts.append(framed(text.strip("\n"), "command-output"))
    else:
        parts.append("It printed nothing.")
    if not whole:
        parts.append(f"All it printed is in {place}; look for what you need there with rg.")
    return "\n".join(parts)


def woken(about: Command, end: Ended, place: Path, changes: Sequence[Change]) -> str:
    """What wakes a Heinzel: the end of a command that went on in the background, in at most 2,000 characters.

    Its person sees these words too, so they are plain. The turn they wake puts them into a frame, as a message.
    """
    text, _first, _more = lines_of(place, 0, 12, 1000)
    parts = [f"The command you started in the background, “{about.name}”, is over: {end.words()}."]
    if text.strip():
        parts += ["The last it printed:", text.strip()]
    if said := changed(changes):
        parts.append(said[:400])
    parts.append("Your person waits to hear from you what came out.")
    return "\n".join(parts)


__all__ = ["HEARD", "both_ends", "changed", "ended", "lines_of", "plain", "woken"]
