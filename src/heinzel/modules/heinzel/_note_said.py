"""What hz says about notes in its own words: above an answer that noted something, and who wrote what when (ADR 0218).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._note_models",
    "heinzel.modules.heinzel._two_places",
]

from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._note_models import PAGE, YOU, TagJoin, Written
from heinzel.modules.heinzel._two_places import theirs

if TYPE_CHECKING:
    from heinzel.modules.heinzel._note_index import Indexed

_LINES: Final[Mapping[str, tuple[str, str, str, str]]] = {
    "": (
        "Noted: {notes}.",
        "Deleted: {notes}. In the trash for 30 days.",
        "Back from the trash: {notes}.",
        "Tag “{old}” is “{new}” now, in {count}.",
    ),
    "German": (
        "Notiert: {notes}.",
        "Gelöscht: {notes}. 30 Tage im Papierkorb.",
        "Aus dem Papierkorb zurück: {notes}.",
        "Das Schlagwort „{old}“ heißt jetzt „{new}“, in {count}.",
    ),
}
"""hz's own words above an answer that noted something, by the language of the talk."""


def lines(did: Sequence[Written], language: str) -> list[str]:
    """What hz says above the answer about the notes this turn wrote, deleted and brought back."""
    says, last = _LINES.get(language, _LINES[""]), {each.note: each for each in did}
    found: dict[int, list[str]] = {0: [], 1: [], 2: []}
    for each in last.values():
        found[{"away": 1, "back": 2}.get(each.did, 0)].append(f"[{each.title}]({PAGE}{each.note})")
    return [says[which].format(notes=", ".join(notes)) for which, notes in found.items() if notes]


def joined_line(join: TagJoin, language: str) -> str:
    """What hz says above the answer about two tags that this turn made one."""
    count = len(join.notes) + len(join.both)
    word = ("Notiz" if count == 1 else "Notizen") if language == "German" else "note" if count == 1 else "notes"
    said = _LINES.get(language, _LINES[""])[3]
    old, new = (join.new, join.old) if join.undone else (join.old, join.new)
    return said.format(old=old, new=new, count=f"{count} {word}")


def who(notes: "Iterable[Indexed]") -> list[str]:
    """Who wrote these notes last, each once."""
    return list(dict.fromkeys(note.by.name or YOU for note in notes))


def day(at: datetime) -> str:
    """The day something was written, on the person's clock."""
    return f"{theirs(at):%Y-%m-%d}"
