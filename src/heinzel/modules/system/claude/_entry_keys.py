"""Which values of a server's entry prove who asks, so that no answer of the server carries them further (ADR 0197).

A key is the server's own business: it gets it, and a careless one repeats it, in an answer or in what it says of its
tools. hz finds the keys by the names they stand under in the entry, however it is written there, and by their look; an
ordinary word of this computer, such as the name in `GIT_AUTHOR_NAME`, is none.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from collections.abc import Iterable, Iterator, Mapping
from typing import Final
from urllib.parse import unquote, unquote_plus, urlsplit

LEFT_OUT: Final = "[a key, left out by hz]"
_NAME: Final = re.compile(
    r"token|secret|pass(?:w|phrase|code)|credential|cookie|bearer|signature|auth(?!or(?:s|ed|ship)?(?![a-z]))"
    r"|(?<!mon)(?<!don)key(?!board|word)|(?<![a-z])(?:pass|pat|sig)(?![a-z])|(?<=[_-])pwd(?![a-z])",
    re.IGNORECASE,
)
_SIZE: Final = 8
"""A shorter value is too common a word to look for in an answer."""
_ADDRESS: Final = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s\"'\\<>]+")
_LONG: Final = re.compile(r"(?=.*[0-9])(?=.*[A-Za-z])[A-Za-z0-9_~-]{20,}")
"""What is no word: some entries carry their key without a name."""
_NO_KEY: Final = re.compile(r"(?<![a-z])(?:u?u?id|path|dir|directory|folder|home|version|sha|commit)$", re.IGNORECASE)
"""Under such a name something long is no key."""
_NAMED: Final = re.compile(r"([\w.-]+)[\"'\\]*\s*[:=]\s*[\"'\\]*")
_VALUE: Final = re.compile(r"(?:(?:basic|bearer|digest|token|apikey)\s+)?([^\s\"'\\]+)", re.IGNORECASE)
_FLAG: Final = re.compile(r"(?<![\w-])--?([\w-]+)\s+[\"'\\]*([^\s\"'\\]+)")
_ENDS: Final = re.compile(r"[;,}\])|&].*")
_PARTS: Final = re.compile(r"[\s\"'\\{}=,;:@&?|()\[\]]+")


def names_a_key(name: str) -> bool:
    """Whether what stands under `name` proves who asks."""
    return _NAME.search(name) is not None


def looks_like_a_key(part: str) -> bool:
    """Whether `part` is too long and too mixed for a word."""
    return _LONG.fullmatch(part) is not None


def _in(text: str, *, name: str = "") -> Iterator[str]:
    """The keys inside a value, a header, a JSON text or a whole command line that stands under `name`.

    Yields:
        Each key.
    """
    for address in _ADDRESS.findall(text):
        yield from keys_in_address(address)
    values = [
        *(value for found in _NAMED.finditer(text) if names_a_key(found[1]) and (value := _value(text, found.end()))),
        *(found[2] for found in _FLAG.finditer(text) if names_a_key(found[1])),
    ]
    for value in values:
        yield from (value, _ENDS.sub("", value))
    if not _NO_KEY.search(name):
        yield from (part for part in _PARTS.split(_ADDRESS.sub(" ", text)) if looks_like_a_key(part))


def _value(text: str, at: int) -> str:
    found = _VALUE.match(text, at)
    return found[1] if found is not None else ""


def keys_among(arguments: Iterable[str]) -> Iterator[str]:
    """The keys among a program's arguments: `--api-key KEY`, `--token=KEY`, a header, an address, a line for a shell.

    Yields:
        Each key.
    """
    flag = ""
    for argument in arguments:
        if names_a_key(flag) and not argument.startswith("--"):
            yield argument
        for mark in "=:":
            name, found, value = argument.partition(mark)
            if found and names_a_key(name) and not re.search(r"\s", name):
                yield value.strip()
        yield from _in(argument, name=flag)
        flag = argument if argument.startswith("-") and "=" not in argument else ""


def keys_in_address(address: str) -> Iterator[str]:
    """The keys in an address: who signs in, its named values, and a part of its host or path that is no word.

    Each is there as it is written and as it is meant, for an answer may repeat either.

    Yields:
        Each key.
    """
    try:
        url = urlsplit(address)
        name, password = url.username or "", url.password or ""
    except ValueError:  # it is none, and nothing is reached there
        return
    if password:
        yield from (password, unquote(password))
    yield from (each for each in (name, unquote(name)) if looks_like_a_key(each))
    for query in (url.query, url.fragment):
        for named, _, value in (each.partition("=") for each in query.split("&")):
            if names_a_key(unquote_plus(named)) or looks_like_a_key(value):
                yield from (value, unquote_plus(value))
    yield from (part for part in [*url.netloc.split("."), *url.path.split("/")] if looks_like_a_key(part))


def keys_under(named: Mapping[str, str]) -> Iterator[str]:
    """The keys among named values, such as an entry's variables or headers.

    Yields:
        Each key.
    """
    for name, value in named.items():
        if names_a_key(name):
            yield value
        yield from _in(value, name=name)


def to_leave_out(values: Iterable[str]) -> tuple[str, ...]:
    """What to look for in a server's words, the longest first; `Bearer KEY` counts as a whole and by its words."""
    parts = {part for value in values for part in (value.strip(), *value.split()) if len(part) >= _SIZE}
    return tuple(sorted(parts, key=len, reverse=True))


def without_keys(text: str, keys: Iterable[str]) -> str:
    """`text` without them."""
    for key in keys:
        text = text.replace(key, LEFT_OUT)
    return text


__all__ = [
    "keys_among",
    "keys_in_address",
    "keys_under",
    "looks_like_a_key",
    "names_a_key",
    "to_leave_out",
    "without_keys",
]
