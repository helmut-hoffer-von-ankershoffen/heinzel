"""The exact address of a web page as the person's yes names it (ADR 0204).

What a person types becomes one address, always written the same way: `larch.example` is `https://larch.example/`. HTTP
stays only where it was written out. A name in other letters stands in the letters of the internet (`xn--…`), so that a
card can't show one that only looks like another.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from collections.abc import Iterator
from typing import Annotated, Final
from urllib.parse import unquote, urlsplit

from pydantic import AfterValidator, Field

from heinzel.modules.heinzel._page_text import MOST_ADDRESS, host_name, host_of, plain_address
from heinzel.services.core._outside import special_use

MOST_PAGES: Final = 5
"""How many pages one Heinzel looks at."""
MOST_LINKS: Final = 5
"""How many links a run may open."""
OPEN_PAGE: Final = "open-page"
"""How the journal calls what a run heard: a page anybody can read, seen without a sign-in. The browser's is "page"."""
MOST_THOUGHTS: Final = 24
"""How often a day an AI thinks about pages hz watches by itself."""
_NAMED: Final = re.compile(
    r"(?<![\w@.-])(?:https?://)?(?:[\w-]+\.)+[\w-]+(?::\d{1,5})?(?:[/?][^\s<>\"“”„«»]*)?", re.IGNORECASE
)
"""What looks like an address in the words of a person."""
_AFTER: Final = ".,;:!?'\u2019"
"""What stands behind an address in a sentence and is no part of it."""


def page_address(text: str) -> str:
    """The address in its one form.

    Raises:
        ValueError: If it is no address of a page on the public internet; the text is for a person.
    """
    text = text.strip()
    if not re.match(r"[A-Za-z][A-Za-z0-9+.-]*://", text):
        text = f"https://{text}"
    try:
        parts = urlsplit(text)
        host, _ = parts.hostname or "", parts.port
    except ValueError as exc:
        msg = f"“{text[:80]}” is no web address"
        raise ValueError(msg) from exc
    if parts.scheme.lower() not in {"http", "https"} or re.search(r"\s", text):
        msg = "Name the address of a web page, like larch-garden.org"
        raise ValueError(msg)
    if parts.username is not None or parts.password is not None:
        msg = "Leave a name and a password out of the address: hz never signs in to a page"
        raise ValueError(msg)
    try:
        public = not special_use(host_name(host))
    except ValueError:
        public = False
    if not public:
        msg = f"hz looks only at pages on the public internet, and “{host[:80]}” is no name there"
        raise ValueError(msg)
    try:
        return plain_address(text)
    except ValueError as exc:
        msg = f"This address is longer than {MOST_ADDRESS} characters"
        raise ValueError(msg) from exc


def site_words(address: str) -> str:
    """The address as a person says it: `larch-garden.org`, or with its path where it has one."""
    words = address.split("://", 1)[-1].removesuffix("/")
    return words if address.startswith("https://") else address.removesuffix("/")


def named_in(words: str) -> Iterator[str]:
    """Every address in a person's own words.

    Yields:
        Each in its one form, but with the letters of its path as they wrote them.
    """
    for found in _NAMED.finditer(words):
        text = found[0].rstrip(_AFTER)
        if "(" not in text:
            text = text.rstrip(f"){_AFTER}")
        try:
            yield page_address(text)
        except ValueError:
            continue


def person_said(address: str, words: str) -> str | None:
    """The address in the person's own `words` that `address` means; None when they never named its site.

    It comes back as they spelled it, for in a page's path each letter, large or small, could be a sign of something
    else. If they wrote the site but no such path, it is the site alone. So nothing else gets into an address, neither
    a guess nor a word somebody put there.
    """
    site: str | None = None
    for mine in named_in(words):
        if host_of(mine) != host_of(address):
            continue
        if _where(mine) == _where(address):
            return mine
        parts = urlsplit(mine)
        site = site or f"{parts.scheme}://{parts.netloc}/"
    return site


def _where(address: str) -> str:
    parts = urlsplit(address)
    return unquote(f"{parts.path}?{parts.query}" if parts.query else parts.path).casefold().rstrip("/")


PageAddress = Annotated[str, AfterValidator(page_address), Field(min_length=3, max_length=MOST_ADDRESS)]
"""One exact address."""
