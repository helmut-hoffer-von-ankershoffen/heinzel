"""Plain email addresses: what a draft, an invitation or a free/busy question may name (ADR 0028).

The functions of `heinzel.kernel._protocols`, which stays their published path: they keep it as their `__module__`, and
they read `_ADDRESS`, `MAX_ATTENDEES` and `plain_addresses` there at call time when that module is loaded, so setting
one of them on the published path (a test's `monkeypatch`, a resident provider) still changes what they accept.
"""

import re
import sys
from collections.abc import Iterable
from typing import cast

_PUBLISHED_MODULE = "heinzel.kernel._protocols"

ADDRESS = re.compile(
    r"^[^@\s<>,;:\"()\[\]\\\x00-\x1f\x7f]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63}){0,8}\.[A-Za-z]{2,24}$"
)
"""A plain email address: no display name, nothing that could end or extend a header line."""
MAX_ATTENDEES = 100
"""Most people one event or one free/busy question names."""


def _published[T](name: str, default: T) -> T:
    """`name` on the published path when that module is loaded, else `default`: read on every call."""
    published = sys.modules.get(_PUBLISHED_MODULE)
    return default if published is None else cast("T", vars(published).get(name, default))


def plain_addresses(values: Iterable[str], what: str = "Addresses") -> list[str]:
    """`values` as plain, lower-case email addresses, each once, in order, blanks skipped.

    Plain means nothing that could end or extend a header line: every address a draft or a free/busy question names
    passes this, in the core and in adapters.

    Raises:
        ValueError: If one is no plain address (`ada@example.com`), or there are more than `MAX_ATTENDEES`.
    """
    pattern, most = _published("_ADDRESS", ADDRESS), _published("MAX_ATTENDEES", MAX_ATTENDEES)
    found: list[str] = []
    for value in values:
        address = value.strip().lower()
        if not address:
            continue
        if not pattern.fullmatch(address):
            msg = f"{what}: {value[:100]!r} is not an email address such as ada@example.com"
            raise ValueError(msg)
        if address not in found:
            found.append(address)
    if len(found) > most:
        msg = f"{what}: at most {most} addresses"
        raise ValueError(msg)
    return found


def free_busy_people(people: str) -> list[str]:
    """The addresses of `Calendar.free_busy`'s `people`: comma-separated plain addresses, checked like a draft's.

    Raises:
        ValueError: If one is no plain address, or there are more than `MAX_ATTENDEES`.
    """
    return _published("plain_addresses", plain_addresses)(people.split(","), "People")


plain_addresses.__module__ = _PUBLISHED_MODULE
free_busy_people.__module__ = _PUBLISHED_MODULE
