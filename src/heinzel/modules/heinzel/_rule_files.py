"""For a rule: what stands in a file (ADR 0264).

The files a Heinzel may see anyway: the shared `Files`, the notes that are not closed to it, and the folders its person
gave it; asked anew at each look, so a folder that was taken back is closed at once. hz looks at the size and the time
of a file twice a minute and reads it only when these are others and it has been still for a moment. A file that is
gone, half written or only in iCloud is “not known”, and no value.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._commands",
    "heinzel.modules.heinzel._given_folders",
    "heinzel.modules.heinzel._note_closed",
    "heinzel.modules.heinzel._rule_formats",
    "heinzel.modules.heinzel._shared_space",
    "heinzel.modules.heinzel._space_record",
    "heinzel.modules.heinzel._thing_folder",
    "heinzel.modules.heinzel._thing_mark",
    "heinzel.modules.heinzel._two_places",
]

import contextlib
import hashlib
import os
import stat
import threading
from collections import Counter
from collections.abc import Callable, Mapping
from contextvars import copy_context
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, cast, override

from heinzel import HeinzelError
from heinzel.modules.heinzel._commands import Commands
from heinzel.modules.heinzel._given_folders import folders_of
from heinzel.modules.heinzel._note_closed import closed_notes
from heinzel.modules.heinzel._rule_formats import KINDS, MARKDOWN, Markdown, as_data, as_text
from heinzel.modules.heinzel._rule_models import Comparison
from heinzel.modules.heinzel._rule_sources import Entry, Look, Source, Value, as_kept
from heinzel.modules.heinzel._rule_values import (
    NothingThereError,
    Wanted,
    in_a_phrase,
    refuse_a_clock,
    refuse_unlike,
    texts_of,
    value_of,
    wanted,
)
from heinzel.modules.heinzel._shared_space import FILES, NOTES, shared_folder
from heinzel.modules.heinzel._space_record import STRANGER
from heinzel.modules.heinzel._thing_folder import (
    GivenFolder,
    SharedFolder,
    is_here,
    is_hidden,
    opened_below,
    same_name,
    way_to,
)
from heinzel.modules.heinzel._thing_mark import read_marked
from heinzel.modules.heinzel._two_places import theirs
from heinzel.spec._place import from_outside

if TYPE_CHECKING:
    from heinzel.modules.heinzel._rule_models import Literals
    from heinzel.modules.heinzel._rule_sources import Language
    from heinzel.modules.heinzel._space_record import SpaceRecord

_MOST: Final = 1_000_000
_STILL: Final = timedelta(seconds=2)
"""A file that changed so short a time ago may be half written."""
_NEVER_STILL: Final = timedelta(minutes=2)
"""One that something writes into all the time is read after so long all the same."""
_WAIT: Final = 5.0
"""So many seconds a look waits for a disk, for a folder on the net may never answer."""
_KEPT: Final = timedelta(minutes=2)
_SAYS: Final = frozenset({"file", "take", "way", "where", "under", "front", "has", "heading"})
_BOXES: Final = {"open": ("open tasks", "offenen Aufgaben"), "done": ("done tasks", "erledigten Aufgaben")}
_OF_TEXTS: Final = frozenset({*_BOXES, "lines"})
_WORDS: Final = 200
OUTSIDE: Final = "Only you yourself or your person can set this, not an agent from outside"

_stuck: Final = set[str]()
"""What a disk or a tool has not answered yet: nobody asks it a second time meanwhile."""


def in_time[T](what: str, seconds: float, work: Callable[[], T]) -> T:
    """What `work` finds, in a thread of its own, so that one that never answers holds up nothing else.

    Raises:
        HeinzelError: If it takes longer, or the last one has not ended yet; and whatever `work` raises.
    """
    done, wrong = list[T](), list[Exception]()

    def run() -> None:
        try:
            done.append(work())
        except Exception as exc:  # noqa: BLE001 - it is raised again where somebody waits for it
            wrong.append(exc)
        finally:
            _stuck.discard(what)

    late = f"it did not answer within {seconds:g} seconds"
    if what in _stuck:
        raise HeinzelError(late)
    _stuck.add(what)
    thread = threading.Thread(target=copy_context().run, args=(run,), daemon=True)
    thread.start()
    thread.join(seconds)
    if wrong:
        raise wrong[0]
    if not done:
        raise HeinzelError(late)
    return done[0]


@dataclass(frozen=True, slots=True)
class _File:
    """A file a Heinzel may see now."""

    folder: GivenFolder
    top: Path
    before: tuple[str, ...]
    path: str
    """From the folder on."""
    named: str
    """How the rule calls it, from the beginning on: `Files/todo.md`."""
    record: "Callable[[], SpaceRecord | None]"
    is_note: bool = False

    @property
    def ending(self) -> str:
        return self.path.rpartition(".")[2].casefold() if "." in self.path else ""


@dataclass(frozen=True, slots=True)
class _Read:
    data: object
    mark: int
    why: str = ""
    """Why nothing can be taken from it as it is now."""


@dataclass(frozen=True, slots=True)
class _Asks:
    """What of a file is asked for."""

    wanted: Wanted
    take: str = ""
    """What only a text has: its open or done tasks, or its lines."""
    under: str = ""
    front: bool = False
    has: str = ""
    heading: str = ""


class FileSource(Source):
    """A value in a file."""

    every = least = timedelta(seconds=30)
    own_work = True
    of_one = True
    private = True
    how = (
        '{"file": "Files/todo.md", "take": "open"}: a file in Files, in Notes or in a folder your person gave you '
        "(Folder/name.csv), up to 1 MB. Of Markdown take is open or done (tick boxes) or lines, under: a heading; or "
        "instead of take has: letters that stand in it, heading: one that is there (both true or false), front: a "
        "field of its front matter. Of a CSV, or a table in Markdown: way is the column, where which rows "
        '({"date": "$month", "category": "eating out"}; $today, $month, $year for a column of days), take is count, '
        "sum, min, max, average, first or last. Of YAML and JSON: way leads to the value, "
        '["builds", 0, "state"], and to rows as in a CSV'
    )

    # Setting it -------------------------------------------------------------------------------------------------------

    @override
    def selected(self, look: Look, each: Comparison) -> Comparison:
        """With the file as it is called from the beginning on, and what is asked in one form.

        Raises:
            HeinzelError: If it can't be asked so.
        """
        if from_outside():
            raise HeinzelError(OUTSIDE)
        if unknown := sorted(set(each.spec) - _SAYS):
            msg = f"A file goes with {', '.join(sorted(_SAYS - {'file'}))}, not with {', '.join(unknown)[:80]}"
            raise HeinzelError(msg)
        said = each.spec["file"]
        if not isinstance(said, str) or not said.strip():
            msg = "file is the place of one file, like Files/todo.md"
            raise HeinzelError(msg)
        file = _found(look, said)
        if file.ending not in KINDS:
            msg = f"hz reads values from files that end in {', '.join(KINDS)}; this is none"
            raise HeinzelError(msg)
        _, kept = _asked(each.spec, markdown=file.ending in MARKDOWN)
        with contextlib.suppress(HeinzelError):  # it may come only later
            path = file.folder.written(file.path)
            file = replace(file, path=path, named=f"{file.named[: -len(file.path)]}{path}")
        return as_kept(each, {"file": file.named, **kept})

    @override
    def fits(self, look: Look, each: Comparison) -> None:
        """Whether it can be compared so.

        Raises:
            HeinzelError: If it can't.
            NothingThereError: If the file is there, and what is asked for is not in it.
        """
        if each.spec.keys() & {"has", "heading"} and not isinstance(each.value, bool):
            msg = "has and heading are true or false: compare them with is"
            raise HeinzelError(msg)
        refuse_a_clock(each)
        file = _found(look, str(each.spec["file"]))
        try:
            asks = _asked(each.spec, markdown=file.ending in MARKDOWN)[0]
            value = _value(_read(look, file), asks, theirs(look.now).date())
        except NothingThereError as exc:
            exc.strange = not _is_own(file, _read(look, file))
            raise
        except HeinzelError:  # not known now; the first look at the whole says why
            return
        refuse_unlike(value, each.value)

    # Looking ----------------------------------------------------------------------------------------------------------

    @override
    def now(self, look: Look, each: Comparison, keep: dict[str, Any]) -> Value:
        file = _found(look, str(each.spec["file"]))
        day = theirs(look.now).date()
        stamp = [*_stamp(look, file)[:3], day.isoformat()]
        if keep.get("stamp") == stamp and "value" in keep:
            return Value(keep["value"], outside=bool(keep["outside"]), shown=keep["shown"])
        read = _read(look, file)
        value = _value(read, _asked(each.spec, markdown=file.ending in MARKDOWN)[0], day)
        outside, shown = read.mark >= STRANGER or isinstance(value, str), "empty" if value == "" else ""
        keep.clear()
        keep.update(stamp=stamp, value=value, outside=outside, shown=shown)
        strange = read.mark >= STRANGER or (isinstance(value, str) and not _is_own(file, read))
        return Value(value, outside=outside, strange=strange, shown=shown)

    @override
    def entries(self, look: Look, each: Comparison) -> list[Entry]:
        """Its rows, or its lines with something in them; each keeps its id while its text stays the same.

        Raises:
            HeinzelError: If it can't be read now, or the way leads to nothing.
        """
        file = _found(look, str(each.spec["file"]))
        read, day = _read(look, file), theirs(look.now).date()
        asks = _asked(each.spec, markdown=file.ending in MARKDOWN)[0]
        data = _whole(read)
        if not isinstance(data, Markdown):
            return as_entries(texts_of(data, asks.wanted, day))
        part = data if not asks.under else data.under(asks.under)
        if part is None:
            return []
        if asks.wanted.way or asks.wanted.where:
            return as_entries(texts_of(_table(part), asks.wanted, day))
        return as_entries(part.written())

    # In words ---------------------------------------------------------------------------------------------------------

    @override
    def named(self, each: Comparison) -> str:
        return self.subject(each, "", "en")

    @override
    def subject(self, each: Comparison, place: str, language: "Language") -> str:
        del place
        spec = each.spec
        name = {"en": "“{}”", "de": "„{}“"}[language].format(spec["file"])
        under = _quoted(spec.get("under"), {"en": " under", "de": " unter"}[language], language)
        take = str(spec.get("take", ""))
        if take in _BOXES:
            box = _BOXES[take][language == "de"]
            what = {"en": f"the number of {box}", "de": f"die Zahl der {box}"}[language]
        elif take == "lines":
            what = {"en": "the number of lines", "de": "die Zahl der Zeilen"}[language]
        elif "has" in spec or "heading" in spec:
            what = _stands(spec, language)
        else:
            shown = {**spec, "way": spec["front"]} if "front" in spec else spec
            return in_a_phrase(shown, f"in {name}{under}", language)
        return f"{what} in {name}{under}"

    @override
    def clause(self, each: Comparison, place: str, language: "Language") -> str:
        if "has" not in each.spec and "heading" not in each.spec:
            return ""
        yes = each.value is (each.way == "is")
        name = {"en": "“{}”", "de": "„{}“"}[language].format(each.spec["file"])
        under = _quoted(each.spec.get("under"), {"en": " under", "de": " unter"}[language], language)
        what = _stands(each.spec, language)
        return {
            "en": f"{what} {'stands' if yes else 'does not stand'} in {name}{under}",
            "de": f"{what} {'' if yes else 'nicht '}in {name}{under} steht",
        }[language]


def _stands(spec: Mapping[str, Any], language: "Language") -> str:
    if "heading" in spec:
        return {"en": f"the heading “{spec['heading']}”", "de": f"die Überschrift „{spec['heading']}“"}[language]
    return {"en": f"“{spec['has']}”", "de": f"„{spec['has']}“"}[language]


def _quoted(word: object, before: str, language: "Language") -> str:
    if not word:
        return ""
    return f"{before} {{}}".format({"en": f"“{word}”", "de": f"„{word}“"}[language])


# What is asked --------------------------------------------------------------------------------------------------------


def _texts_in(spec: Mapping[str, Any]) -> dict[str, str]:
    """The heading and the words that are named.

    Raises:
        HeinzelError: If one is no short text.
    """
    texts = dict[str, str]()
    for name in ("under", "has", "heading"):
        if (said := spec.get(name)) is None:
            continue
        if not isinstance(said, str) or not said.strip() or len(said) > _WORDS:
            msg = f"{name} is a text of up to {_WORDS} letters"
            raise HeinzelError(msg)
        texts[name] = " ".join(said.split())
    return texts


def _asked(spec: Mapping[str, Any], *, markdown: bool) -> tuple[_Asks, dict[str, Any]]:
    """What a comparison asks of a file, and the same as hz keeps it.

    Raises:
        HeinzelError: If that does not go together.
    """
    texts, take, front = _texts_in(spec), spec.get("take"), spec.get("front")
    kept, own = cast("dict[str, Any]", dict(texts)), take in _OF_TEXTS
    if not markdown and (texts or front is not None or own):
        msg = "under, has, heading, front, open, done and lines are for Markdown; here it is way, where and take"
        raise HeinzelError(msg)
    ways = [name for name in ("has", "heading", "front") if spec.get(name)] + ["take"] * own
    ways += ["way"] * bool(spec.get("way") or spec.get("where"))
    if len(ways) > 1:
        msg = "Say one of these: has, heading, front, way with where, or take open, done or lines"
        raise HeinzelError(msg)
    if own:
        return _Asks(Wanted(), str(take), texts.get("under", "")), {**kept, "take": take}
    if texts.keys() & {"has", "heading"}:
        if take is not None:
            msg = "has and heading go without take"
            raise HeinzelError(msg)
        return _Asks(
            Wanted(), under=texts.get("under", ""), has=texts.get("has", ""), heading=texts.get("heading", "")
        ), kept
    if front is not None:
        if texts:
            msg = "front goes without under: it is the beginning of the file"
            raise HeinzelError(msg)
        ask, more = wanted({"way": front, "take": take})
        return _Asks(ask, front=True), {"front": more.pop("way", []), **more}
    ask, more = wanted(spec)
    return _Asks(ask, under=texts.get("under", "")), kept | more


def _whole(read: _Read) -> object:
    if read.why:
        raise HeinzelError(read.why)
    return read.data


def _value(read: _Read, asks: _Asks, today: date) -> "Literals":
    """What is asked for, out of what stands in the file."""
    data = _whole(read)
    return _in_a_text(data, asks, today) if isinstance(data, Markdown) else value_of(data, asks.wanted, today)


def _in_a_text(data: Markdown, asks: _Asks, today: date) -> "Literals":
    """What only a text has, or a value of its front matter or of a table in it.

    Raises:
        NothingThereError: If it isn't there.
    """
    if asks.heading:
        return data.under(asks.heading) is not None
    if asks.front:
        return value_of(data.front, asks.wanted, today)
    part = data.under(asks.under) if asks.under else data
    if asks.has:
        return part is not None and part.has(asks.has)
    if asks.take:
        there = part or Markdown([])
        return len(there.written()) if asks.take == "lines" else there.boxes(done=asks.take == "done")
    if part is None:
        msg = f"There is no heading “{asks.under}” in it"
        raise NothingThereError(msg)
    return value_of(_table(part), asks.wanted, today)


def _table(part: Markdown) -> object:
    if (table := part.table()) is None:
        msg = "There is no table there. Of a text, take is open, done or lines; or use has, heading or front"
        raise NothingThereError(msg)
    return table


def as_entries(texts: list[str]) -> list[Entry]:
    """Each text with an id that stays its own while it stays the same; the second of two alike has another one."""
    seen, entries = Counter[str](), list[Entry]()
    for text in texts:
        seen[text] += 1
        entries.append(Entry(hashlib.sha256(f"{seen[text]}\0{text}".encode()).hexdigest()[:16], text))
    return entries


# The file -------------------------------------------------------------------------------------------------------------


def _found(look: Look, said: str) -> _File:
    """The file this names, if this Heinzel may see it now.

    Raises:
        HeinzelError: If it may not, or two folders have this name.
    """
    said, shared = said.strip(), shared_folder(look.kernel.settings)
    given = folders_of(look.crud, look.session)
    if said.startswith(("/", "~")):
        at = _plain_path(said)
        inside = [each for each in given if at.is_relative_to(each.path)]
        if inside:
            top = max(inside, key=lambda each: len(each.path.parts))
            return _in_given(look, top.path, top.why, _parts(str(at.relative_to(top.path))))
        for name in (FILES, NOTES):
            if at.is_relative_to(shared / name):
                return _in_shared(look, shared, name, _parts(str(at.relative_to(shared / name))))
        msg = "You may not see that file: it is in none of the folders your person gave you, and not in Files or Notes"
        raise HeinzelError(msg)
    parts = _parts(said)
    first = parts[0] if parts else ""
    own = [name for name in (FILES, NOTES) if same_name(name, first)]
    if own and len(parts) > 1:
        return _in_shared(look, shared, own[0], parts[1:])
    named = [each for each in given if same_name(each.name, first)] if len(parts) > 1 else []
    if len(named) > 1:
        msg = f"Two folders are called “{first}”; name the file by its whole place, from ~ on"
        raise HeinzelError(msg)
    if named:
        return _in_given(look, named[0].path, named[0].why, parts[1:])
    return _in_shared(look, shared, FILES, parts)


def _plain_path(said: str) -> Path:
    try:
        at = Path(said).expanduser()
    except RuntimeError:
        at = Path(said)
    return Path(os.path.normpath(at))


def _parts(way: str) -> tuple[str, ...]:
    """The way in a folder.

    Raises:
        HeinzelError: If it is none, or leads to what stays closed.
    """
    parts = tuple(part for part in way.split("/") if part and part != ".")
    if not parts or any(is_hidden(part) or part == ".." for part in parts):
        msg = "hz opens no hidden file, and nothing outside the folders you may see"
        raise HeinzelError(msg)
    return parts


def _in_given(look: Look, folder: Path, why: str, parts: tuple[str, ...]) -> _File:
    if why:
        raise HeinzelError(why)
    top, before = way_to(str(folder))
    path, hands = "/".join(parts), Commands(look.kernel, look.crud, look.session)
    named = f"~/{'/'.join((*before, path))}"
    return _File(GivenFolder(str(folder)), top, before, path, named, lambda: hands.record(folder, copies=False))


def _in_shared(look: Look, shared: Path, name: str, parts: tuple[str, ...]) -> _File:
    if not Commands.its_owners(look.kernel, look.crud):
        msg = "The shared files are for the Heinzels of the owner of this hz"
        raise HeinzelError(msg)
    top, path = (shared / name).resolve(), "/".join(parts)
    if not top.is_dir():
        raise HeinzelError(_GONE)
    if name == NOTES:
        return _File(SharedFolder(top), top, (), path, f"{name}/{path}", lambda: None, is_note=True)
    hands = Commands(look.kernel, look.crud, look.session)
    return _File(SharedFolder(top), top, (), path, f"{name}/{path}", hands.record)


_GONE: Final = "there is no such file now"


def _refuse_closed(look: Look, file: _File, stamp: str) -> None:
    """Refuse a note that is closed to a Heinzel; asked anew when it changed, and every few minutes.

    Raises:
        HeinzelError: If it is one.
    """
    key = f"open\0{file.path}\0{stamp}"
    if (known := look.answers.get(key)) is not None and timedelta(0) <= look.now - known[0] < _KEPT:
        return
    at = file.top / file.folder.written(file.path)
    if any(at == closed or at.is_relative_to(closed) for closed in closed_notes(look.kernel)):
        msg = "This note is closed: it holds private data or words of somebody else"
        raise HeinzelError(msg)
    look.answers[key] = (look.now, None)


def _stamp(look: Look, file: _File) -> tuple[int, int, int, bool]:
    """Size, time and number of the file, and whether its content is on this Mac.

    Raises:
        HeinzelError: If there is no such plain file, it is too large, or a note that is closed.
    """
    *above, name = file.path.split("/")

    def seen() -> os.stat_result:
        with opened_below(file.top, (*file.before, *above)) as here:
            return os.stat(name, dir_fd=here, follow_symlinks=False)

    try:
        about = in_time(f"file {file.top} {file.named}", _WAIT, seen)
    except OSError:
        raise HeinzelError(_GONE) from None
    if not stat.S_ISREG(about.st_mode):
        raise HeinzelError(_GONE)
    if about.st_size > _MOST:
        msg = "the file is larger than 1 MB, and hz takes no value from it"
        raise HeinzelError(msg)
    if file.is_note:
        _refuse_closed(look, file, f"{about.st_size} {about.st_mtime_ns} {about.st_ino}")
    return about.st_size, about.st_mtime_ns, about.st_ino, is_here(about)


def _read(look: Look, file: _File) -> _Read:
    """What stands in the file, once for all rules that ask for something in it.

    Raises:
        HeinzelError: If it can't be read now.
    """
    size, changed, number, here = _stamp(look, file)
    key, moves = f"file\0{file.top}\0{file.named}\0{size} {changed} {number}", f"moves\0{file.top}\0{file.named}"
    for old in [name for name, (at, _) in look.answers.items() if not timedelta(0) <= look.now - at < _KEPT * 5]:
        del look.answers[old]
    if (known := look.answers.get(key)) is not None:
        look.answers[key] = (look.now, known[1])
        return cast("_Read", known[1])
    if not here:
        msg = "the file is only in iCloud now, and hz doesn't fetch it"
        raise HeinzelError(msg)
    at_once = look.trial or look.ended
    since = _moves_since(look, moves)
    if not at_once and 0 <= look.now.timestamp() - changed / 1e9 < _STILL.total_seconds():
        if look.now - since < _NEVER_STILL:
            msg = "something is writing into the file right now; hz looks again in half a minute"
            raise HeinzelError(msg)
    else:
        look.answers.pop(moves, None)
    marked = in_time(f"read {file.top} {file.named}", _WAIT, lambda: read_marked(file.folder, file.path, file.record))
    if _stamp(look, file)[:3] != (size, changed, number):
        msg = "the file changed while hz read it; hz looks again in half a minute"
        raise HeinzelError(msg)
    try:
        read = _Read(as_data(as_text(marked.raw, KINDS[file.ending]), file.ending), marked.mark)
    except HeinzelError as exc:
        read = _Read(None, marked.mark, str(exc))
    look.answers[key] = (look.now, read)
    return read


def _is_own(file: _File, read: _Read) -> bool:
    """Whether it is of the Heinzels' own files, and hz knows of nobody else's words in it."""
    return isinstance(file.folder, SharedFolder) and not read.mark


def _moves_since(look: Look, key: str) -> datetime:
    """Since when hz finds the file in motion at each look."""
    since = cast("datetime", look.answers.get(key, (look.now, look.now))[1])
    look.answers[key] = (look.now, since)
    return since


__all__ = ["OUTSIDE", "FileSource", "as_entries", "in_time"]
