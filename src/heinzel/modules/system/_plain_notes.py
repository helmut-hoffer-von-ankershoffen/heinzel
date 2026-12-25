"""What a release brings in a person's words, read from its changelog section: nothing asked for, nothing made up.

Three sources, the first there is: the section's own "What is new" list, which the release cut writes from the pull
requests (`scripts/changelog_news.py`); the introduction a maintainer wrote; the titles of its features, speed-ups and
fixes in a part of hz that people use. What only a programmer needs is left out (`_plain_words`).
"""

import datetime as dt
import re
from collections.abc import Iterator
from itertools import zip_longest

from packaging.version import InvalidVersion, Version

from heinzel.modules.system import _plain_words
from heinzel.modules.system._models import PlainNotes

VERSIONS = _plain_words.CARRIED + 1
"""Versions shown, the installed one first."""
_SECTION = re.compile(r"^## \[(?P<version>[^\]]+)\](?P<rest>.*)$", re.MULTILINE)
_EARLIER = re.compile(r"^#### (?P<version>\S+)(?P<rest>.*)$", re.MULTILINE)
_DAY = re.compile(r"\b\d{4}-\d\d-\d\d\b")
_CUT = re.compile(r"\bcut from main at [0-9a-f]{7,40}\.$|; and \d+ more\.$")

type _Release = tuple[Version, dt.date | None, str]


def plain_notes(changelog: str, installed: str) -> list[PlainNotes]:
    """What the installed version and the ones before it bring, newest first: at most `VERSIONS`.

    The installed version always comes first, also when there is nothing to say. An earlier one without a word counts
    only when the release cut wrote so.
    A test version counts among those of its own number, and no more once that number is out.
    """
    current = Version(installed)
    found: dict[Version, PlainNotes] = {current: PlainNotes(version=str(current))}
    releases = [release for release in _releases(_SECTION, changelog) if _counts(release[0], current)]
    for (version, day, text), older in zip_longest(releases, releases[1:]):
        if len(found) >= VERSIONS and version != current:
            break
        own, carried = _own(text)
        lines = sentences(text, older[2] if older else "") if own is None else own
        listed = own is not None
        for name, moment, said in [(version, day, lines), *((v, d, _bullets(t)) for v, d, t in carried)]:
            if name == current or ((said or listed) and _counts(name, current) and name not in found):
                found[name] = PlainNotes(version=str(name), day=moment, sentences=said[: _plain_words.MOST])
    return [found[name] for name in sorted(found, reverse=True)][:VERSIONS]


def sentences(section: str, before: str = "") -> list[str]:
    """What one release's changelog `section` says to a person; `before` is the section of the release before it."""
    own, _ = _own(section)
    if own is not None:
        return own[: _plain_words.MOST]
    intro = _plain_words.words(section.partition("### ")[0])
    if intro and not _is_automatic(intro, section):
        return [line for line in _plain_words.split(intro) if _plain_words.plain(line)][: _plain_words.MOST]
    return _plain_words.told(section, before)


def leads_to(version: str) -> tuple[str, int] | None:
    """Of `X.Y.ZrcN` the version it leads to and its count N; None for any other version."""
    found = re.fullmatch(r"(\d+\.\d+\.\d+)rc(\d+)", version)
    return (found[1], int(found[2])) if found else None


def _counts(version: Version, current: Version) -> bool:
    if version > current:
        return False
    return not version.is_prerelease or (current.is_prerelease and version.base_version == current.base_version)


def _releases(heading: re.Pattern[str], text: str) -> Iterator[_Release]:
    """Read what stands under each `heading`; one that names no version is skipped.

    Yields:
        Each version, its day and its text, in the file's order.
    """
    headings = list(heading.finditer(text))
    for found, following in zip_longest(headings, headings[1:]):
        try:
            version = Version(found["version"])
        except InvalidVersion:  # `Unreleased`
            continue
        day = _DAY.search(found["rest"])
        moment = dt.date.fromisoformat(day[0]) if day else None
        yield version, moment, text[found.end() : following.start() if following else None].strip()


def _own(section: str) -> tuple[list[str] | None, list[_Release]]:
    """A section's own list, None without one, and the versions before it whose lists it carries."""
    _, found, rest = f"\n{section}".partition(f"\n{_plain_words.NEWS}\n")
    if not found:
        return None, []
    news = rest.partition("\n### ")[0]
    return _bullets(news.partition("\n#### ")[0]), list(_releases(_EARLIER, news))


def _bullets(text: str) -> list[str]:
    return [_plain_words.words(line.removeprefix("- ")) for line in text.splitlines() if line.startswith("- ")]


def _is_automatic(intro: str, section: str) -> bool:
    """Whether a script wrote the introduction: where the release was cut from, or its first titles in a row."""
    titles = {_plain_words.words(entry.title) for entry in _plain_words.entries(section)}
    return _CUT.search(intro) is not None or all(part in titles for part in intro.removesuffix(".").split("; "))
