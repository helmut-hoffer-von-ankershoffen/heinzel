"""What counts as a sentence a person understands, and how the changelog keeps such sentences (docs/dev/WHAT_IS_NEW.md).

The release cut (`scripts/changelog_news.py`) and the installed hz (`_plain_notes`) share these rules. The cut loads
this file by its path, without hz: nothing but the standard library belongs here.
"""

import re
from collections.abc import Iterator, Mapping
from typing import NamedTuple

MOST = 8
"""Sentences for one version: what fits a phone's screen. The whole list is one press away."""
CARRIED = 9
"""How many versions before its own a section carries along."""
NEWS = "### What is new"
"""The heading of a section's own list. Under it, `#### X.Y.ZrcN - YYYY-MM-DD` carries the versions before it."""
LINE = "What is new:"
"""How a pull request's text begins the line with its sentence."""
NOTHING = "nothing"
"""What that line says when a person would notice nothing."""
SHORTEST, LONGEST = 12, 160
"""Characters of that sentence."""
_ENDLESS = 240
"""Characters above which an older text's sentence is left out: nobody reads it to its end."""
PLACES = frozenset(
    {
        *(
            "app",
            "calendar",
            "chat",
            "heinzel",
            "org",
            "plugin",
            "report",
            "security",
            "setup",
            "system",
            "team",
            "web",
        ),
        *("workflow", "atlassian", "clock", "github", "google", "zoom"),
    }
)
"""The scopes of a title that name a part of hz people use. A title without a scope counts as well."""
GROUPS = {"new": ("Breaking changes", "Security", "Features"), "again": ("Performance", "Bug fixes")}
"""The changelog's groups a person hears of: what is new, and what works better or again."""
KINDS = frozenset({"feat", "fix", "perf"})
"""The types of a pull request whose text says what is new."""
_AGAIN = 3
"""Lines kept free for `again` when there is more than enough of both."""
_ENTRY = re.compile(
    r"- (?:\*\*(?P<scope>[^*]+):\*\* )?(?P<title>.+?) "
    r"(?P<links>\((?:via )?\[(?:\x23\d+|[0-9a-f]{7})\]\(.*)"
)
_PULL = re.compile(r"(?P<via>via )?\[\x23(?P<number>\d+)\]\(")
_COMMENT = re.compile(r"<!--.*?(?:-->|$)", re.DOTALL)
_SAID = re.compile(rf"^[ \t]*(?:[-*>] )?(?:\*\*)?{LINE}(?:\*\*)?(?P<said>[^\r\n]*)", re.MULTILINE)
_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9“\"]|hz\b)")
_INSIDE = re.compile(
    r"[`<>{}]|https?://|\bedge candidate\b|\bbehaviou?r changes\b|\x23\d|--\w|\w_\w|\b[0-9a-f]{9,40}\b"
    r"|\b(?:ADR|CI|E2E|bead|commits?|coverage|daemon|kernel|lint|markers?|mutation|pytest|React|receipts?|refactor\w*"
    r"|release (?:candidates?|checks|names|source)|runners?|schema|shards?|SonarQube|startup state|stylesheets?"
    r"|tag policy|TestFlight|tests?|threads?|updater|writer's|attested|xdist)\b",
    re.IGNORECASE,
)
"""What only a programmer needs to know: a sentence with one of these is left out, never reworded."""


class Entry(NamedTuple):
    """One line of a changelog section."""

    heading: str
    scope: str | None
    title: str
    number: int | None
    """Its own pull request; None when it has none."""
    via: tuple[int, ...]
    """The pull requests that brought it along with others."""


def entries(section: str) -> Iterator[Entry]:
    """Read the entries of a changelog section.

    Yields:
        Each entry, in the section's order.
    """
    heading = ""
    for line in section.splitlines():
        if line.startswith("### "):
            heading = line.removeprefix("### ")
        elif match := _ENTRY.match(line):
            pulls = [(int(m["number"]), m["via"] is not None) for m in _PULL.finditer(match["links"])]
            own = next((number for number, via in pulls if not via), None)
            yield Entry(heading, match["scope"], match["title"], own, tuple(n for n, via in pulls if via))


def fresh(section: str, before: str = "") -> dict[str, list[Entry]]:
    """The features, speed-ups and fixes of `section` that `before` did not have, newest first: new and again.

    A candidate's section repeats everything since the last final release: what `before` had is no news.
    """
    known = {entry.title for entry in entries(before)}
    found = [entry for entry in entries(section) if entry.title not in known]
    return {
        name: [entry for group in groups for entry in reversed(found) if group in entry.heading]
        for name, groups in GROUPS.items()
    }


def chosen(new: list[str], again: list[str]) -> list[str]:
    """At most `MOST` sentences, what is new first, with room kept for what works again; none twice."""
    new, again = list(dict.fromkeys(new)), [line for line in dict.fromkeys(again) if line not in new]
    first = new[: MOST - min(len(again), _AGAIN)]
    return [*first, *again[: MOST - len(first)]]


def plain(text: str) -> bool:
    """Whether `text` is one sentence for a person: it names nothing of hz's inside."""
    return SHORTEST <= len(text) <= _ENDLESS and text.isprintable() and _INSIDE.search(text) is None


def words(text: str) -> str:
    """`text` on one line without Markdown's bold and links; code stays marked, so that `plain` sees it."""
    return " ".join(_LINK.sub(r"\1", text).replace("**", "").split())


def split(text: str) -> list[str]:
    """The sentences of a paragraph."""
    return _END.split(words(text))


def titled(entry: Entry) -> str | None:
    """An entry's title as a sentence; None when it is not for a person, or about a part of hz nobody uses."""
    if entry.scope is not None and entry.scope not in PLACES:
        return None
    text = re.sub(r"^Hz\b", "hz", words(entry.title))
    text = text if text.endswith((".", "!", "?")) else f"{text}."
    return text if plain(text) else None


def said(body: str) -> list[str] | None:
    """The sentences a pull request's text gives after `What is new:`; None without such a line, [] for "nothing"."""
    found = [words(line["said"]) for line in _SAID.finditer(_COMMENT.sub("", body))]
    given = [text for text in found if text]
    if not given:
        return None
    return [text for text in given if text.rstrip(".").lower() != NOTHING]


def told(section: str, before: str = "", hand: Mapping[int | None, list[str]] | None = None) -> list[str]:
    """What the titles of a release say that was cut before there were lists; `before` is the release before it.

    The sentences that `hand` has for a pull request count instead of its title.
    """

    def lines(entry: Entry) -> list[str]:
        if hand and entry.number in hand:
            return hand[entry.number]
        title = titled(entry)
        return [] if title is None else [title]

    new, again = ([line for entry in found for line in lines(entry)] for found in fresh(section, before).values())
    return chosen(new, again)


def problem(text: str) -> str | None:
    """What is wrong with a sentence written for a person; None when it may go out."""
    if not SHORTEST <= len(text) <= LONGEST:
        return f"it has {len(text)} characters; {SHORTEST} to {LONGEST} are allowed"
    if not text.endswith((".", "!", "?")):
        return "it does not end like a sentence"
    if not text.isprintable():
        return "it has a character that nobody sees"
    if found := _INSIDE.search(text):
        return f"it says {found[0]!r}, which only a programmer needs"
    return None
