"""Whose the sums beside a table are: hz's own, or rows of the file that are called a total (ADR 0214).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from collections.abc import Sequence
from typing import Final

OWN_SUMS: Final = (
    "hz added these up itself: use them, but don't say that they stand in the file, or match what stands there, "
    "unless you see that there."
)
"""Told only what the columns come to, Haiku said “the totals match the file” of one without any."""
_NAMED: Final = 3
"""So many rows are named; the others are counted."""
_LONGEST: Final = 60
"""No name of a total is longer, in characters."""
_CURRENCY: Final = "eur|euros?|usd|dollars?|gbp|pounds?|chf|franken|francs?|jpy|yen|cny|sek|nok|dkk|pln|czk|huf|cad|aud"
_MORE: Final = (
    "amounts?|costs?|expenses?|spent|income|revenue|sales|price|due|net|gross|taxe?s?|vat|incl|including|excl|"
    "excluding|in|for|per|year|month|week|betrag|kosten|ausgaben|einnahmen|umsatz|preis|netto|brutto|mwst|ust|steuern?|"
    "inkl|inklusive|exkl|jahr|monat|woche|summe|sum|total"
)
_COUNTED: Final = (
    "hours?|hrs?|h|minutes?|mins?|days?|km|kilomet(?:er|re)s?|miles?|kg|items?|pieces?|pcs|"
    "stunden?|std|minuten?|tag(?:en|e)?|stück|posten|artikel"
)
_MONTHS: Final = (
    "jan(?:uary|uar)?|feb(?:ruary|ruar)?|mar(?:ch)?|märz?|apr(?:il)?|may|mai|jun[ei]?|jul[yi]?|aug(?:ust)?|"
    "sept?(?:ember)?|o[ck]t(?:ober)?|nov(?:ember)?|de[cz](?:ember)?"
)
"""Words behind “Total” with which it still is one; with any other, as in “Total Wine”, it is a name like the others."""
_TOTAL: Final = re.compile(
    r"(?:(?:grand[ -]|sub[ -]?|net[ -]|gross[ -])?totals?|sums?|overall|insgesamt|"
    r"(?:end|gesamt|zwischen|teil|netto|brutto)?summen?|gesamt(?:betrag|kosten|ausgaben|einnahmen|umsatz|preis)?|rechnungs(?:betrag|summe))"
    r"(?!\w)",  # “Summer” is no sum
    re.IGNORECASE,
)
_BEHIND: Final = re.compile(rf"(?:{_CURRENCY}|{_MORE}|{_COUNTED}|{_MONTHS}|\d+|q[1-4])", re.IGNORECASE)
_APART: Final = re.compile(r"[\s:;.,()\[\]/*=€$£¥–-]+")  # noqa: RUF001 - a dash between a name and its year


def own_total(row: Sequence[str]) -> str:
    """What a row of a table calls itself when that is a total, such as “Total EUR”; else empty."""
    first = next((cell for cell in row if cell), "")
    if len(first) > _LONGEST or not (begins := _TOTAL.match(first)):
        return ""
    behind = _APART.split(first[begins.end() :])
    return first if all(_BEHIND.fullmatch(word) for word in behind if word) else ""


def totals_said(rows: Sequence[list[str]]) -> str:
    """Which `rows` of a whole table hz left out of its sums, for they are called a total; empty if none is."""
    found = [(number, name) for number, row in enumerate(rows, 1) if (name := own_total(row))]
    if not found:
        return ""
    those = ", ".join(f"row {number} “{name}”" for number, name in found[:_NAMED])
    more = f" and {len(found) - _NAMED} more" if len(found) > _NAMED else ""
    return f" Not added in, for the file itself calls them a total: {those}{more}."


__all__ = ["OWN_SUMS", "own_total", "totals_said"]
