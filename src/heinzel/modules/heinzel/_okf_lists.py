"""The lists in the folder of the notes, which make it a bundle of the Open Knowledge Format (ADR 0218).

`index.md` at the top says what this folder is and which workspaces write in it. Each workspace keeps the list of its
own notes and what changed on which day beside them, `larch/index.md` and `larch/log.md`. hz writes only between two
lines of its own: whatever a person adds above or below stays letter for letter, and in a file they began with words of
their own hz writes nothing. Both are made from the index of the notes, so a note that was deleted or got a mark since
stands in neither.

A note that may hold a stranger's words or repeat private data is counted there and never named: a command of a Heinzel
may read these lists in a turn that is not marked for it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._okf_write",
]

from collections import Counter
from datetime import date
from typing import TYPE_CHECKING, Final

from pydantic import JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel._okf_head import INDEX, LOG, VERSION, taken_apart
from heinzel.modules.heinzel._okf_write import entry, in_a_line, new_file, with_head

if TYPE_CHECKING:
    from collections.abc import Sequence

    from heinzel.modules.heinzel._note_folder import NoteFolder
    from heinzel.modules.heinzel._note_index import Indexed

BEGINS: Final = "<!-- hz keeps this part up to date. What you write above or below it stays. -->"
ENDS: Final = "<!-- Up to here. -->"
MOST_LISTED: Final = 2_000
"""So many notes are listed, the newest ones; whoever has more searches."""
_DAYS: Final = 30
_ON_A_DAY: Final = 100
_SAID: Final = 120
_LOG: Final = "# Log"
_TITLE: Final = "Notes"
_ABOUT: Final = "What a person and their Heinzels keep in mind: people, places, things and dates. One file for each."
_HEAD: Final[dict[str, JsonValue]] = {"okf_version": VERSION, "title": _TITLE, "description": _ABOUT}


def write_lists(folder: "NoteFolder", notes: "Sequence[Indexed]", kept: int) -> None:
    """Write the three lists where they say something else by now; `notes`: those of this workspace, the newest first.

    `kept`: how many there are in all. A file that can't be read, or has a head that can't, is left alone.

    Raises:
        HeinzelError: If one can't be written.
    """
    named = [note for note in notes if not note.mark]
    marked, more = len(notes) - len(named), kept - len(notes)
    _keep(folder, f"{folder.own}/{INDEX}", _list(folder.own, named, marked, more))
    _keep(folder, f"{folder.own}/{LOG}", _log(folder, notes), first=_LOG)
    _keep(folder, INDEX, _top(folder))


def take_lists_back(folder: "NoteFolder") -> None:
    """Take hz's part out of the lists again; a file with nothing else in it goes.

    Raises:
        HeinzelError: If one can't be written.
    """
    for path in (INDEX, f"{folder.own}/{INDEX}", f"{folder.own}/{LOG}"):
        if (raw := _raw(folder, path)) and BEGINS in raw:
            rest = _with_part(raw, "")
            if rest.strip() in {"", _LOG, new_file(_HEAD, "").strip()}:  # not a letter in it is anybody else's
                (folder.root / path).unlink(missing_ok=True)
            else:
                folder.write_list(path, rest)


def is_theirs(text: str) -> bool:
    """Whether somebody wrote this text without a list of hz in it: hz then begins none below their words."""
    return BEGINS not in text and text.strip() not in {"", _LOG}


def _raw(folder: "NoteFolder", path: str) -> str | None:
    """The list as it is, empty for one that is not there; None if hz leaves the file alone."""
    try:
        if not folder.free_for_a_list(path):
            return None
        return folder.read(path) if folder.there(path) else ""
    except HeinzelError:
        return None


def _keep(folder: "NoteFolder", path: str, part: str, first: str = "") -> None:
    if (raw := _raw(folder, path)) is None or is_theirs(taken_apart(raw).body):
        return
    now = _with_part(raw or first, part)
    if path == INDEX:
        head = taken_apart(now)
        if head.wrong:
            return
        if head.fields is None:
            now = new_file(_HEAD, now)
        elif not head.fields.get("okf_version"):
            try:
                now = with_head(now, {"okf_version": VERSION})
            except HeinzelError:
                return
    if now != raw:
        folder.write_list(path, now)


def _with_part(raw: str, part: str) -> str:
    """The file with hz's own part anew, where it stands, at the end if there is none yet; without `part` it goes."""
    lines, whole = raw.split("\n"), f"{BEGINS}\n\n{part}\n\n{ENDS}" if part else ""
    bare = [line.rstrip() for line in lines]
    if BEGINS in bare:
        begin = bare.index(BEGINS)
        end = bare.index(ENDS, begin) if ENDS in bare[begin:] else begin
        return "\n".join([*lines[:begin], whole, *lines[end + 1 :]])
    above = raw.rstrip()
    return f"{above}\n\n{whole}\n" if above else f"{whole}\n"


def _top(folder: "NoteFolder") -> str:
    lines = ["# Workspaces", ""]
    lines += [entry(name, f"{name}/", f"the notes of the workspace {name}") for name in folder.workspaces()]
    return "\n".join(lines)


def _list(own: str, notes: "Sequence[Indexed]", marked: int, more: int) -> str:
    """The notes below a heading for each folder, and those that hold no longer at the end."""
    parts: dict[str, list[Indexed]] = {}
    for note in sorted(notes, key=lambda each: each.title.casefold()):
        below = note.folder[len(own) + 1 :]
        parts.setdefault("No longer current" if not note.standing.current else below or _TITLE, []).append(note)
    order = sorted(parts, key=lambda each: (each != _TITLE, each == "No longer current", each.casefold()))
    lines = list[str]()
    for heading in order or [_TITLE]:
        lines += [f"# {heading}", ""]
        for note in parts.get(heading, ()):
            says = note.standing.description or note.begins
            says = says if len(says) <= _SAID else f"{says[:_SAID].rpartition(' ')[0]} …"
            lines.append(entry(note.title, note.path, says, own))
        lines.append("")
    if marked:
        lines += [f"{_so_many(marked)} not named here: words of others or private data may be in there.", ""]
    if more > 0:
        lines += [f"{_so_many(more)} older and not listed.", ""]
    return "\n".join(lines).rstrip()


def _so_many(count: int) -> str:
    return "1 note is" if count == 1 else f"{count:,} notes are"


def _log(folder: "NoteFolder", notes: "Sequence[Indexed]") -> str:
    """What changed by day, the newest first: each note on the day of its last change, a deleted one without a name."""
    days, unnamed = dict[date, list[str]](), Counter[date]()
    for note in notes:
        if note.about:  # hz writes on the page of a Heinzel all the time
            continue
        day = note.at.astimezone().date()
        if note.mark:
            unnamed[day] += 1
        elif len(there := days.setdefault(day, [])) < _ON_A_DAY:
            what = "Creation" if note.standing.version == 1 else "Update"
            line = entry(note.title, note.path, "", folder.own).removeprefix("* ")
            there.append(f"* **{what}**: {line}, by {in_a_line(note.by.name or 'you')}.")
    gone = Counter(at.astimezone().date() for at in folder.thrown_away())
    lines = list[str]()
    for day in sorted({*days, *unnamed, *gone}, reverse=True)[:_DAYS]:
        lines += [f"## {day}", "", *days.get(day, ())]
        if count := unnamed[day]:
            lines.append(f"* **Update**: {_so_many(count)} not named here.")
        if count := gone[day]:
            lines.append(f"* **Deletion**: {'1 note' if count == 1 else f'{count:,} notes'} went into the trash.")
        lines.append("")
    return "\n".join(lines).rstrip() or "Nothing yet."


__all__ = ["BEGINS", "ENDS", "MOST_LISTED", "is_theirs", "take_lists_back", "write_lists"]
