"""What hz says when a rule of a page holds: one sentence for a person, in the language they asked in (ADR 0238).

“No PRs of hz merged from 17:00 to 18:00.” The Heinzel gives only what the number counts, a few plain words that stand
after a number; the rest is said here. The name of a tool, a value or a column is never shown: without those words the
sentence speaks of the number alone, below the title of its page.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
import unicodedata
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Final

from heinzel.modules.heinzel._artifact_models import Page, Rule
from heinzel.modules.heinzel._artifact_rules import Last, another_number

GERMAN: Final = "German"
_INNER: Final = re.compile(r"\b[a-z]{2,}[A-Z]")
"""What a name in a program looks like: “mergedBy”, but not “GitHub” or “iPhone”."""
_MARKS: Final = " -'\u2019/"
_DIGITS: Final = 3
"""How many digits a name may have: enough for a floor or a size, and for no number to call and no amount to pay."""
_MONTHS: Final = (
    ("January", "Januar"),
    ("February", "Februar"),
    ("March", "März"),
    ("April", "April"),
    ("May", "Mai"),
    ("June", "Juni"),
    ("July", "Juli"),
    ("August", "August"),
    ("September", "September"),
    ("October", "Oktober"),
    ("November", "November"),
    ("December", "Dezember"),
)
_WAYS: Final = {"below": ("below", "unter"), "above": ("above", "über"), "equals": ("at", "bei")}


def is_plain(words: str) -> bool:
    """Whether these can be words for a person on a locked screen: a short name, never a sentence, address or number."""
    return (
        any(each.isalpha() for each in words)
        and all(
            each.isalpha() or each.isdecimal() or unicodedata.category(each)[0] == "M" or each in _MARKS
            for each in words
        )
        and sum(each.isdecimal() for each in words) <= _DIGITS
        and not _INNER.search(words)
    )


def ask_back(page: Page, before: Page | None, told: Iterable[Rule], message: str) -> str:
    """What to ask a Heinzel once about its new rules: which number is meant, or what to call it; empty when all fits.

    `told`: the rules its person asks for in `message`.
    """
    if why := another_number(page, before, message):
        return why
    told = list(told)
    for rule in page.rules:
        if not rule.one and any(map(rule.is_like, told)):
            return (
                f"What does your person call the number in {rule.value}? hz says it to them when the rule holds. Say "
                "this again with one and many in the rule: what stands after a number, in their language, like "
                "one=“PR of hz merged”, many=“PRs of hz merged”. If it is no count, like a price, give only one, its "
                "name. No name of a tool or a column"
            )
    return ""


def _day(at: datetime, *, german: bool) -> str:
    month = _MONTHS[at.month - 1][german]
    return f"{at.day}. {month}" if german else f"{at.day} {month}"


def when(last: Last, *, german: bool) -> str:
    """Of which time the number is; empty when it has none."""
    if last.start is None or last.end is None:
        return ""
    start, end = last.start.astimezone(), last.end.astimezone()
    if last.per == "month":
        return f"{'im' if german else 'in'} {_MONTHS[start.month - 1][german]}"
    if last.per == "day":
        return f"{'am' if german else 'on'} {_day(start, german=german)}"
    if last.per == "week":
        until = end - timedelta(days=1)
        first, final = _day(start, german=german), _day(until, german=german)
        return f"vom {first} bis {final}" if german else f"from {first} to {final}"
    if last.end - last.start >= timedelta(days=1):
        return ""
    return f"von {start:%H:%M} bis {end:%H:%M} Uhr" if german else f"from {start:%H:%M} to {end:%H:%M}"


def _figure(number: float, *, german: bool) -> str:
    said = f"{number:,.10g}" if abs(number) < 10**9 else f"{number:g}"
    return said.translate(str.maketrans(",.", ".,")) if german else said


def happened(rule: Rule, last: Last, *, timed: bool = True) -> str:
    """What was counted, as a sentence like “Only 1 PR of hz merged from 17:00 to 18:00”."""
    german, number = rule.language == GERMAN, last.number
    figure, time = _figure(number, german=german), when(last, german=german) if timed else ""
    if not rule.many:  # no count, or nobody said what it is
        name = (
            f"{rule.one[0].upper()}{rule.one[1:]}: " if rule.one else "Die Zahl war " if german else "The number was "
        )
        return f"{name}{' '.join(filter(None, [figure, time]))}."
    if number == 0:
        counted = f"{'Keine' if german else 'No'} {rule.many}"
    else:
        only = ("Nur " if german else "Only ") if rule.way == "below" else ""
        counted = f"{only}{figure} {rule.one if number == 1 else rule.many}"
    return f"{' '.join(filter(None, [counted, time]))}."


def wanted(rule: Rule, last: Last) -> str:
    """The sentence of what they asked for; empty when the first one says it all."""
    if rule.way == "equals" and last.number == 0:
        return ""
    german = rule.language == GERMAN
    way, limit = _WAYS[rule.way][german], _figure(rule.limit, german=german)
    return f"Du wolltest es {way} {limit} wissen." if german else f"You wanted to know {way} {limit}."


def private(rule: Rule, last: Last) -> str:
    """What may stand on a locked phone of a private number: that there is something, and never what."""
    german = rule.language == GERMAN
    said = "Es ist so, wie du es wissen wolltest" if german else "It is as you wanted to know"
    return f"{' '.join(filter(None, [said, when(last, german=german)]))}."


def blind(rule: Rule | None, since: datetime, *, private: bool) -> str:
    """That hz can't look any more."""
    what = rule.many or rule.one if rule is not None and not private else ""
    name = f"{what[0].upper()}{what[1:]}: " if what else ""
    if rule is not None and rule.language == GERMAN:
        return f"{name}Ich konnte seit {since:%H:%M} Uhr nicht nachsehen."
    return f"{name}I could not look since {since:%H:%M}."


_ONE: Final = {
    "hour": ("an hour", "eine Stunde"),
    "day": ("a day", "einen Tag"),
    "week": ("a week", "eine Woche"),
    "month": ("a month", "einen Monat"),
}
_ALL: Final = {
    "hour": ("whole hours", "ganze Stunden"),
    "day": ("whole days", "ganze Tage"),
    "week": ("whole weeks", "ganze Wochen"),
    "month": ("whole months", "ganze Monate"),
}


def stopped(rule: Rule, span: str | None, *, private: bool) -> str:
    """That a rule ended, because it looked at another time than they meant. `span`: the time of the rows."""
    german = rule.language == GERMAN
    name, limit = rule.many or rule.one, f"{_WAYS[rule.way][german]} {_figure(rule.limit, german=german)}"
    begins = "" if private else " ".join(filter(None, [name, limit]))
    begins = f"{begins[0].upper()}{begins[1:]}: " if begins else ""
    sees = _ALL[span][german] if span in _ALL else ""
    if german:
        meant = _ONE[rule.per][german] if rule.per else "vielleicht eine andere Zeit"
        but = f", ich sehe aber {sees}" if sees else ""
        return f"{begins}Du meintest {meant}{but}. Darum habe ich aufgehört. Sag es im Chat noch einmal."
    you = f"ou meant {_ONE[rule.per][german]}" if rule.per else "ou may have meant another time"
    but = f", but I see {sees}" if sees else ""
    return f"{begins}{'y' if begins else 'Y'}{you}{but}, so I stopped. Say it again in the chat."


def limits_in_words(rules: Iterable[Rule]) -> str:
    """What they are told of, below the title of the page: “Notice below 2 an hour, alert at 0.”; empty for no rule.

    A name stands there only when the page has more than one number that is watched.
    """
    rules = [rule for rule in rules if not rule.asks]
    many, per, said = len({(rule.value, rule.column) for rule in rules}) > 1, None, list[str]()
    for do in ("notice", "alert"):
        for rule in (each for each in rules if each.do == do):
            of = f" for {rule.many or rule.one or ' '.join(rule.value.split('_'))}" if many else ""
            time = f" {_ONE[rule.per][0]}" if rule.per and (many or rule.per != per) else ""
            said.append(f"{do}{of} {_WAYS[rule.way][0]} {_figure(rule.limit, german=False)}{time}")
            per = rule.per
    text = ", ".join(said)
    return f"{text[0].upper()}{text[1:]}." if text else ""


def heard_of_rules(page: Page, reworded: Iterable[Rule]) -> list[str]:
    """What a Heinzel hears of the rules after its change. `reworded`: other words nobody asked for."""
    by = sorted({rule.per for rule in page.rules if rule.per and not rule.asks})
    said = [f"It checks the last full {' and the last full '.join(by)}: say so to your person."] if by else []
    if any(new.one != old.one for new in reworded for old in page.rules if old.is_like(new)):
        said.append("What a number is called stayed as it was: other words need your person's own wish for that limit.")
    return said


__all__ = [
    "GERMAN",
    "ask_back",
    "blind",
    "happened",
    "heard_of_rules",
    "is_plain",
    "limits_in_words",
    "private",
    "stopped",
    "wanted",
    "when",
]
