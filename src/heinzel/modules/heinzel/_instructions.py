"""Which files say how work is done in a folder a person gave: AGENTS.md, CLAUDE.md, GEMINI.md (ADR 0214, point 10).

They count from the top of the given folder down to the place that is worked in, and nothing above it does. Each file is
opened part by part and never through a link (`_thing_folder`). Where one of these names is a link, hz reads where it
leads and opens that file itself, if it is in the given folder too: so `CLAUDE.md -> AGENTS.md` counts once.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._context_had",
    "heinzel.modules.heinzel._done_hidden",
    "heinzel.modules.heinzel._thing_mark",
]

import os
import posixpath
import re
import stat
import time
from bisect import bisect_right
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Final, Literal, NamedTuple

from heinzel import HeinzelError, clean_text
from heinzel.modules.heinzel._context_had import sum_of
from heinzel.modules.heinzel._done_hidden import hidden
from heinzel.modules.heinzel._thing_folder import DEEPEST, GivenFolder, is_here, is_hidden
from heinzel.modules.heinzel._thing_mark import read_marked

if TYPE_CHECKING:
    from heinzel.modules.heinzel._space_record import SpaceRecord

AGENTS: Final = "AGENTS.md"
CLAUDE: Final = "CLAUDE.md"
GEMINI: Final = "GEMINI.md"
"""Only where neither of the two is there."""
MOST_BYTES: Final = 200_000
"""A larger file is not taken, nor is more than that brought into one."""
STEPS: Final = 5
"""So many files deep an `@` is followed."""
_LINKS: Final = 5
MOST_FOLDERS: Final = 100
"""Of so many folders in a given one the files are listed."""
_LOOKED_INTO: Final = 5_000

type Why = Literal["", "link-out", "hidden", "not-here", "no-text", "too-large", "same-as", "too-deep", "closed"]
"""Why a file is not taken."""

SAID: Final[dict[str, str]] = {
    "link-out": "it lies outside of this folder",
    "hidden": "it lies in a hidden folder",
    "not-here": "it is only in iCloud",
    "no-text": "it is no plain text",
    "too-large": "it is too large",
    "too-deep": f"it is more than {STEPS} files deep",
    "closed": "hz can't open it",
}
"""The same for a model."""


class Named(NamedTuple):
    """A file that an `@` names and hz does not open."""

    path: str
    """As it was written."""
    why: Why


@dataclass(frozen=True, slots=True)
class Instructs:
    """One such file, as it is now."""

    path: str
    """From the given folder on."""
    text: str = field(default="", repr=False)
    """What a Heinzel gets of it: with the files it takes in, and without what looks like a key."""
    why: Why = ""
    same_as: str = ""
    mark: int = 0
    """Whose words are in it, at worst (`_space_record`)."""
    parts: tuple[str, ...] = ()
    """The files its text comes from, each by its real place."""
    links: tuple[str, ...] = ()
    """The links that led to one of them, each by its place."""
    named: tuple[Named, ...] = ()
    at: float | None = None
    """When it was changed last."""

    @property
    def digest(self) -> str:
        """The fingerprint of its text."""
        return sum_of(self.text)

    @property
    def above(self) -> str:
        """The folder it speaks for."""
        return self.path.rpartition("/")[0]


@dataclass(frozen=True, slots=True)
class _Raw:
    """A file as it lies there, or why it can't be taken."""

    path: str
    text: str = ""
    why: Why = ""
    mark: int = 0
    at: float | None = None
    links: tuple[str, ...] = ()
    """The links on the way to it."""


@dataclass(slots=True)
class _Way:
    """What was met on one way down."""

    files: dict[str, str] = field(default_factory=dict[str, str])
    """Each file by its real place, and which of the instruction files it stands in."""
    texts: dict[str, str] = field(default_factory=dict[str, str])
    """The files by their fingerprints."""


@dataclass(slots=True)
class _Taking:
    """One file while the ones it takes in are put into it."""

    path: str
    way: _Way
    mark: int
    parts: list[str]
    links: list[str]
    named: list[Named] = field(default_factory=list[Named])
    left: int = MOST_BYTES
    again: list[str] = field(default_factory=list[str])
    """The files it names that count already."""
    own: bool = False
    """Whether it says anything beside them."""


class InstructionFiles:
    """The instruction files of one given folder, each opened once."""

    def __init__(self, folder: GivenFolder, record: "Callable[[], SpaceRecord | None]" = lambda: None) -> None:
        """`record`: what hz knows of the files in this folder."""
        self._folder, self._record = folder, record
        self._opened = dict[str, _Raw | None]()

    def on_the_way(self, below: str = "") -> list[Instructs]:
        """Those that count for work in the folder `below`, from the top down; the last one is the nearest."""
        way, found, parts = _Way(), list[Instructs](), self._real(below)
        for deep in range(len(parts) + 1):
            for name in self._names(parts[:deep]):
                path = "/".join((*parts[:deep], name))
                if (one := self._one(path, way)) is not None:
                    found.append(one)
        return found

    def everywhere(self, seconds: float = 3.0) -> tuple[list[Instructs], bool]:
        """All of them in this folder and below it, the top first; and whether that is all."""
        found, whole = list[Instructs](), True
        for number, (above, all_seen) in enumerate(self._folders(seconds)):
            whole = whole and all_seen
            if number >= MOST_FOLDERS:
                return found, False
            if above is not None:
                found += [each for each in self.on_the_way(above) if each.above == above]
        return found, whole

    # The disk ---------------------------------------------------------------------------------------------------------

    def _real(self, below: str) -> tuple[str, ...]:
        """The way as it is written on the disk, as far as there are folders."""
        real = list[str]()
        for part in filter(None, below.split("/")):
            try:
                *_, name = self._folder.written("/".join((*real, part))).split("/")
                with self._folder.below((*real, name)):
                    real.append(name)
            except (HeinzelError, OSError):
                break
        return tuple(real)

    def _names(self, parts: tuple[str, ...]) -> list[str]:
        """The names that count in one folder, exactly as they are written there."""
        try:
            with self._folder.below(parts) as here, os.scandir(here) as entries:
                return _counting({each.name for each in entries})
        except OSError:
            return []

    def _folders(self, seconds: float) -> Iterator[tuple[str | None, bool]]:
        """Every folder with such a file, the top first; None and False once hz has stopped looking.

        Yields:
            Its way from the given folder on, and whether hz still looks at all of them.
        """
        until, looked = time.monotonic() + seconds, 0
        waiting: list[tuple[str, ...]] = [()]
        while waiting:
            if time.monotonic() > until or looked >= _LOOKED_INTO:
                yield None, False
                return
            parts, looked = waiting.pop(0), looked + 1
            try:
                with self._folder.below(parts) as here, os.scandir(here) as entries:
                    seen = [(each.name, each.is_dir(follow_symlinks=False)) for each in entries]
            except OSError:
                continue
            if _counting({name for name, _ in seen}):
                yield "/".join(parts), True
            if len(parts) < DEEPEST:
                inside = sorted(name for name, folder in seen if folder and not is_hidden(name) and name.isprintable())
                waiting += [(*parts, name) for name in inside]

    def _open(self, path: str, links: int = 0) -> _Raw | None:
        """One file by its place in the folder; None if there is none of this name."""
        if path not in self._opened:
            self._opened[path] = self._look(path, links)
        return self._opened[path]

    def _look(self, path: str, links: int) -> _Raw | None:
        *above, name = path.split("/")
        try:
            with self._folder.below(tuple(above)) as here:
                about = os.stat(name, dir_fd=here, follow_symlinks=False)
                leads = os.readlink(name, dir_fd=here) if stat.S_ISLNK(about.st_mode) else None
        except FileNotFoundError:
            return None
        except OSError:
            return _Raw(path, why="closed")
        if leads is not None:
            to, why = self._leads("/".join(above), leads)
            if not why and links < _LINKS and (found := self._open(to, links + 1)) is not None:
                return replace(found, links=(path, *found.links))
            return _Raw(path, why=why or "closed")
        if stat.S_ISDIR(about.st_mode):
            return None
        why = _why_not(about)
        return _Raw(path, why=why, at=about.st_mtime) if why else self._read(path, about.st_mtime)

    def _read(self, path: str, at: float) -> _Raw:
        try:
            raw, path, mark = read_marked(self._folder, path, self._record)
            text = raw.decode("utf-8-sig")
        except HeinzelError:
            return _Raw(path, why="closed", at=at)
        except UnicodeDecodeError:
            return _Raw(path, why="no-text", at=at)
        return _Raw(path, why="no-text", at=at) if "\0" in text else _Raw(path, clean_text(text), mark=mark, at=at)

    def _leads(self, above: str, to: str) -> tuple[str, Why]:
        """Where a way leads that begins in the folder `above`; it is only worked out, and nothing is opened."""
        if to.startswith(("/", "~")):
            try:
                to = str(Path(os.path.normpath(Path(to).expanduser())).relative_to(self._folder.place))
            except (ValueError, RuntimeError):
                return "", "link-out"
        else:
            to = posixpath.normpath(posixpath.join(above, to))
        parts = to.split("/")
        if parts[0] == "..":
            return "", "link-out"
        return (to, "hidden") if any(map(is_hidden, parts)) and to != "." else (to, "")

    # One file ---------------------------------------------------------------------------------------------------------

    def _one(self, path: str, way: _Way) -> Instructs | None:
        raw = self._open(path)
        if raw is None:
            return None
        if raw.why:
            return Instructs(path, why=raw.why, at=raw.at)
        if raw.path in way.files:
            return Instructs(path, why="same-as", same_as=way.files[raw.path], mark=raw.mark, at=raw.at)
        way.files[raw.path] = path
        taking = _Taking(path, way, raw.mark, [raw.path], [*raw.links])
        text = self._with_others(raw, taking, 1) if path.rpartition("/")[2] == CLAUDE else raw.text
        text = hidden(text).strip()
        same = way.texts.setdefault(sum_of(text), path) if text else path
        if taking.again and not taking.own:
            same = taking.again[0]
        if same != path:
            return Instructs(path, why="same-as", same_as=same, mark=raw.mark, at=raw.at)
        parts, links = tuple(taking.parts), tuple(taking.links)
        return Instructs(path, text, "", "", taking.mark, parts, links, tuple(taking.named), raw.at)

    def _with_others(self, raw: _Raw, taking: _Taking, deep: int) -> str:
        """Its text, and in place of each `@` line the file that is named there; behind a line that says more."""
        said = list[str]()
        for line, plain in zip(raw.text.split("\n"), without_code(raw.text).split("\n"), strict=True):
            asked = [each[1].replace("\\ ", " ") for each in _AT.finditer(plain)]
            alone = len(asked) == 1 and _BULLET.sub("", plain).strip() == f"@{asked[0]}".replace(" ", "\\ ")
            brought = [each for path in asked if (each := self._brought(path, raw.path, taking, deep, alone=alone))]
            if not (alone and brought):
                said.append(line)
                taking.own = taking.own or bool(line.strip())
            said += brought
        return "\n".join(said)

    def _brought(self, asked: str, by: str, taking: _Taking, deep: int, *, alone: bool) -> str:
        """What an `@` brings; empty if it is none, such as somebody's name."""
        to, why = self._leads(by.rpartition("/")[0], asked)
        found = None
        if not why:
            found = self._open(to) or (self._open(to.rstrip(_STOPS)) if to[-1:] in _STOPS else None)
            if found is None:
                return ""
            why = found.why
        elif not alone and not (asked.startswith(("~/", "/", "../")) or "/" in asked):
            return ""
        if found is not None and not why:
            if found.path in taking.way.files:
                taking.again.append(taking.way.files[found.path])
                return f"[{found.path}: a file of its own, it counts once]"
            why = "too-deep" if deep > STEPS else "too-large" if len(found.text) > taking.left else ""
        if found is None or why:
            taking.named.append(Named(asked, why))
            taking.own = True
            return f"[@{asked}: not taken, {SAID.get(why, SAID['closed'])}]"
        taking.way.files[found.path] = taking.path
        taking.parts.append(found.path)
        taking.links += found.links
        taking.mark = max(taking.mark, found.mark)
        taking.left -= len(found.text)
        taking.own = True
        return f"[{found.path}]\n{self._with_others(found, taking, deep + 1).strip()}\n[end of {found.path}]"


_AT: Final = re.compile(r"(?:^|(?<=\s))@((?:[^\s\\]|\\ )+)")
"""A file to take in, as Claude Code writes it: behind a space or at the beginning of a line, a space in it as `\\ `."""
_BULLET: Final = re.compile(r"^\s*(?:[-*+]\s+)?")
_STOPS: Final = ".,;:!?)]}\"'"
"""What may end a sentence right behind a path."""
_FENCE: Final = re.compile(r" {0,3}(`{3,}|~{3,})")
_TICKS: Final = re.compile(r"`+")
_LISTED: Final = re.compile(r" {0,3}(?:[-*+]|\d{1,9}[.)])\s")


def _counting(names: set[str]) -> list[str]:
    """Of the names in a folder those that count, in their order."""
    return [name for name in (AGENTS, CLAUDE) if name in names] or [name for name in (GEMINI,) if name in names]


def _why_not(about: os.stat_result) -> Why:
    """Why hz does not open a file, by what the disk says of it."""
    if not stat.S_ISREG(about.st_mode):
        return "closed"
    if not is_here(about):
        return "not-here"
    return "too-large" if about.st_size > MOST_BYTES else ""


def without_code(text: str) -> str:
    """`text` with spaces in place of its blocks and spans of code, each line as long as it was."""
    lines, fence, listed, block = text.split("\n"), "", False, True
    for at, line in enumerate(lines):
        marks = _FENCE.match(line)
        if fence:
            if marks and marks[1].startswith(fence) and not line[marks.end() :].strip():
                fence = ""
            lines[at] = " " * len(line)
            continue
        if marks and not (marks[1][0] == "`" and "`" in line[marks.end() :]):
            fence, lines[at] = marks[1], " " * len(line)
            block = True
            continue
        deep = line.startswith(("    ", "\t"))
        if deep and block and not listed:
            lines[at] = " " * len(line)
            continue
        if line.strip() and not deep:
            listed = _LISTED.match(line) is not None
        block = not line.strip()
    return "\n\n".join(map(_without_spans, "\n".join(lines).split("\n\n")))


def _without_spans(paragraph: str) -> str:
    """The same for spans, each between two runs of as many ticks; one that nothing closes is none."""
    runs = [(each.start(), each.end()) for each in _TICKS.finditer(paragraph)]
    by_length = dict[int, list[int]]()
    for number, (start, end) in enumerate(runs):
        by_length.setdefault(end - start, []).append(number)
    said, at, number = list[str](), 0, 0
    while number < len(runs):
        start, end = runs[number]
        same = by_length[end - start]
        closes = bisect_right(same, number)
        if closes == len(same):
            number += 1
            continue
        stop = runs[same[closes]][1]
        said += [paragraph[at:start], re.sub(r"[^\n]", " ", paragraph[start:stop])]
        at, number = stop, same[closes] + 1
    return "".join([*said, paragraph[at:]])


__all__ = [
    "MOST_BYTES",
    "SAID",
    "InstructionFiles",
    "Instructs",
    "Named",
    "Why",
    "without_code",
]
