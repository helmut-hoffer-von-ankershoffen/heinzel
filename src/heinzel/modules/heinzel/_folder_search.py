"""Which files of a folder have these words: asked of ripgrep where this Mac has it, else looked up here (ADR 0246).

Both only name files, and by the same rules, so an answer is the same with and without ripgrep; it only takes longer.

ripgrep only names files. It gets no shell, no settings, no environment and no way to follow a link, and what it names
counts only when hz has seen the file itself, by the rules of `_thing_folder`. hz then opens each one again, part by
part, before a word of it is told. So a link somebody makes meanwhile leads nowhere.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._thing_models",
]

import os
import re
import shutil
import subprocess
import time
import unicodedata
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Final

from heinzel.modules.heinzel._thing_folder import DEEPEST, LEFT_OUT, File, GivenFolder
from heinzel.modules.heinzel._thing_models import MOST_BYTES

_PLACES: Final = ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin")
"""Where programs are that somebody installed for this Mac; never a folder that a `PATH` names."""
_SECONDS: Final = 10.0
_NOTHING: Final = 1
"""How ripgrep ends when no file has the words."""
_HAS_A_MEANING: Final = frozenset(r"\.+*?()|[]{}^$#&-~/ ")


def ripgrep() -> Path | None:
    """The program, if this Mac has it."""
    found = shutil.which("rg", path=os.pathsep.join(_PLACES))
    return Path(found) if found else None


def with_words(program: Path, top: Path, below: str, words: Sequence[str]) -> set[str] | None:
    """The paths, from `top` on, of the files below `below` with one of `words`; None when ripgrep can't tell.

    In large or small letters, in either way to write an accent, in UTF-8, UTF-16 and the older Western letters, and
    over the end of a line.
    """
    asked = [f"--regexp={_pattern(word)}" for word in words]
    command = [
        str(program),
        "--no-config",
        "--no-ignore",
        "--no-messages",
        "--no-follow",
        "--color=never",
        "--files-with-matches",
        "--null",
        "--ignore-case",
        *(["--multiline"] if any(len(word.split()) > 1 for word in words) else []),
        f"--max-depth={DEEPEST + 1}",
        f"--max-filesize={MOST_BYTES}",
        *(f"--iglob=!{name}" for name in sorted(LEFT_OUT)),
        *asked,
        "--",
        f"./{below}" if below else "./",
    ]
    try:
        ended = subprocess.run(  # noqa: S603 - a program of a fixed place, no shell, each word behind its own option
            command, cwd=top, env={}, stdin=subprocess.DEVNULL, capture_output=True, timeout=_SECONDS, check=False
        )
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    if ended.returncode > _NOTHING and not ended.stdout:
        return None
    return {os.fsdecode(each).removeprefix("./") for each in ended.stdout.split(b"\0") if each}


def looked_up(folder: GivenFolder, files: Sequence[File], words: Sequence[str], until: float) -> tuple[set[str], int]:
    """The same by opening each file here; and how many were not opened, because it was too late by then."""
    has, found, left = _finds(words), set[str](), len(files)
    for file, raw in folder.contents(files):
        left -= 1
        if raw is not None and has(raw):
            found.add(file.path)
        if time.monotonic() > until:
            break
    return found, left


def _finds(words: Sequence[str]) -> Callable[[bytes], bool]:
    """Whether some bytes have one of the words, before a zero byte: what stands behind one is no text."""
    plain = [word.encode().lower() for word in words if word.isascii() and len(word.split()) == 1]
    others = [_in_bytes(word) for word in words if not word.isascii() or len(word.split()) != 1]
    odd = re.compile(b"|".join(others), re.IGNORECASE) if others else None

    def has(raw: bytes) -> bool:
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            raw = raw.decode("utf-16", "replace").encode()
        raw = raw.partition(b"\0")[0]
        low = raw.lower() if plain else b""
        return any(word.strip() in low for word in plain) or (odd is not None and odd.search(raw) is not None)

    return has


def _in_bytes(word: str) -> bytes:
    """`word` as `_pattern` has it, for Python, which knows large and small letters only of plain ones in bytes."""
    parts = list[bytes]()
    for part in unicodedata.normalize("NFC", word).split():
        letters = list[bytes]()
        for letter in part:
            cases = dict.fromkeys([letter, letter.lower(), letter.upper()])
            ways = [way.encode() for each in cases for way in (each, unicodedata.normalize("NFD", each))]
            ways += [each.encode("cp1252", "ignore") for each in cases if not each.isascii() and len(each) == 1]
            letters.append(b"(?:" + b"|".join(re.escape(way) for way in dict.fromkeys(ways) if way) + b")")
        parts.append(b"".join(letters))
    return b"(?:" + rb"\s+".join(parts) + b")"


def _pattern(word: str) -> str:
    """`word` as it stands, with any space or end of a line between its parts."""
    return r"\s+".join("".join(map(_letter, unicodedata.normalize("NFC", part))) for part in word.split())


def _letter(letter: str) -> str:
    if letter.isascii():
        return f"\\{letter}" if letter in _HAS_A_MEANING else letter
    ways = [letter, unicodedata.normalize("NFD", letter)]
    for each in (letter.lower(), letter.upper()):
        try:
            ways += [rf"(?-u:\x{byte:02x})" for byte in each.encode("cp1252")] if len(each) == 1 else []
        except UnicodeEncodeError:
            continue
    return f"(?:{'|'.join(dict.fromkeys(ways))})"


__all__ = ["looked_up", "ripgrep", "with_words"]
