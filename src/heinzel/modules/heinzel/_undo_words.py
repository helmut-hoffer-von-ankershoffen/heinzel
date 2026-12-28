"""What stands on the Undo button under an answer: hz's own sentences, in English and in German (ADR 0220).

What was changed and when, what a press brings back, and what is so again after it. Of a look only what hz can draw, and
nothing a model wrote. The Heinzel of this chat is spoken of plainly; another one's name comes first.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._crew_words"]

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._crew_words import part_words

if TYPE_CHECKING:
    from collections.abc import Sequence

    from heinzel.modules.heinzel._change_models import ChangePart, What
    from heinzel.modules.heinzel._crew_undo import Last

WORDS: Final["dict[What, tuple[str, str]]"] = {
    "role": ("what {who} is there for", "wofür {who} da i\x73t"),
    "name": ("the name", "der Name"),
    "look": ("the look", "das Aussehen"),
    "title": ("a job's name", "der Name einer Aufgabe"),
    "task": ("what a job does", "was eine Aufgabe tut"),
    "tell": ("when a job tells you", "wann sich eine Aufgabe meldet"),
    "today": ("a job on Today", "eine Aufgabe auf Heute"),
}
"""What may be put back with this button, and how it is called there. A job's times and how deep it thinks are not
among it: they may be more than now. Its pause is, one way."""
_WORN: Final = {"hat": ("eine", "die"), "shirt": ("e\x69n", "das"), "trousers": ("eine", "die"), "boots": ("", "die")}
"""What a Heinzel wears, with its German articles for one and for the one that comes back."""
_MANY: Final = {"trousers": ("are", "i\x73t"), "boots": ("are", "sind")}


@dataclass(frozen=True, slots=True)
class Says:
    """What the button says: before the press, what the press does, and what is so after it; that may be empty."""

    label: str
    will_be: str
    done: str = ""


@dataclass(frozen=True, slots=True)
class _Part:
    """One part of a look, in English and in German; no words where hz can't draw it."""

    name: str
    words: tuple[str, str]

    def one(self, at: int) -> str:
        """With the article for something it wears now."""
        return " ".join(filter(None, [_WORN[self.name][0], self.words[1]])) if self._bare(at) else self.words[at]

    def the(self, at: int) -> str:
        """With the article for what comes back."""
        if at == 0:
            return "the " + re.sub(r"^(?:an?|the) ", "", self.words[0])
        return f"{_WORN[self.name][1]} {self.words[1]}" if self._bare(at) else self.words[1]

    def _bare(self, at: int) -> bool:
        return at == 1 and not self.words[1].startswith(("die ", "das "))


def _at(when: datetime, german: int) -> str:
    here = when.astimezone()
    if here.date() == datetime.now(UTC).astimezone().date():
        return f"um {here:%H:%M}" if german else f"at {here:%H:%M}"
    return f"am {here:%d.%m.%Y} um {here:%H:%M}" if german else f"on {here:%Y-%m-%d} at {here:%H:%M}"


def _parts(parts: "Sequence[ChangePart]", side: str) -> list[_Part]:
    """A look in hz's words; nothing when one part of it is none that hz can draw."""
    said = [each for part in parts for each in re.split(r", (?=[a-z ]+: )", getattr(part, side))]
    found = [
        _Part(name, (part_words(name, value), part_words(name, value, "German")))
        for name, value in (each.split(": ", 1) for each in said if ": " in each)
    ]
    return found if all(all(each.words) for each in found) else []


def _looks(parts: "Sequence[ChangePart]", who: str, at: int) -> Says | None:
    """The sentences for a change of its look alone; None when hz has no words for how it is now.

    `who`: its name and a space, or empty where the name came first already.
    """
    now, then = _parts(parts, "was"), _parts(parts, "now")
    if not now:
        return None
    if len(now) == 1 and now[0].name in _WORN:
        label = f"{who}{('wears', 'trägt')[at]} {now[0].one(at)}"
    else:
        label = f"{who}{('looks like this', 'sieht so aus')[at]}: {', '.join(each.words[at] for each in now)}"
    if len(then) == 1 and then[0].name in _WORN:
        back, (are, sind) = then[0].the(at), _MANY.get(then[0].name, ("is", "i\x73t"))
        first = back[0].upper() + back[1:]
        if at:
            return Says(label, f"Undo bringt {back} zurück.", f"Rückgängig gemacht. {first} {sind} wieder da.")
        return Says(label, f"Undo brings back {back}.", f"Undone. {first} {are} back.")
    if not then:
        return Says(label, ("Undo brings back the look before.", "Undo bringt das Aussehen von vorher zurück.")[at])
    those = ", ".join(each.words[at] for each in then)
    if at:
        return Says(label, f"Undo bringt zurück: {those}.", f"Rückgängig gemacht. Wieder da: {those}.")
    return Says(label, f"Undo brings back: {those}.", f"Undone. Back again: {those}.")


def says(last: "Last", who: str, *, own: bool, language: str) -> Says:
    """What the button says of one change. `own`: it is the Heinzel of this chat; else its name comes first."""
    at, change = int(language == "German"), last.change

    def head(english: str, german: str) -> str:
        did = f"{(english, german)[at]} {_at(last.at, at)}"
        return f"{did[0].upper()}{did[1:]}: " if own else f"{who}, {did}: "

    def pick(label: tuple[str, str], will_be: tuple[str, str]) -> Says:
        return Says(label[at], will_be[at], ("", "Rückgängig gemacht.")[at])

    if change is None:
        when = _at(last.at, at)
        return pick(
            (f"{who}, made {when}", f"{who}, gemacht {when}"),
            ("Undo retires it, and you can bring it back.", f"Undo schickt {who} in den Ruhestand, nicht für immer."),
        )
    if change.kind == "made":
        begun = head("set", "gestellt") if change.entry_id is not None else head("given", "bekommen")
        if change.entry_id is not None:
            return pick(
                (f"{begun}a time to wake itself", f"{begun}eine Zeit, um selbst aufzuwachen"),
                ("Undo takes that time away.", "Undo nimmt diese Zeit wieder weg."),
            )
        return pick(
            (f"{begun}a new job", f"{begun}eine neue Aufgabe"),
            ("Undo takes that job away.", "Undo nimmt diese Aufgabe wieder weg."),
        )
    result = change.undo.result if change.undo is not None else []
    if any(part.what == "state" for part in result):
        begun = head("started again", "wieder gestartet")
        return pick(
            (f"{begun}a job", f"{begun}eine Aufgabe"),
            ("Undo pauses that job again.", "Undo pausiert diese Aufgabe wieder."),
        )
    begun = head("changed", "geändert")
    if all(part.what == "look" for part in result) and (look := _looks(result, f"{who} " if own else "", at)):
        return Says(begun + look.label, look.will_be, look.done or ("", "Rückgängig gemacht.")[at])
    whats = (" and ", " und ")[at].join(dict.fromkeys(WORDS[part.what][at].format(who=who) for part in result))
    return pick(
        (begun + whats, begun + whats), ("Undo brings back what was before.", "Undo bringt zurück, was vorher war.")
    )


__all__ = ["WORDS", "Says", "says"]
