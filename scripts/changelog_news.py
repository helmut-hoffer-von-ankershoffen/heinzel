# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Write "What is new" into a release's changelog section: at most eight sentences a person understands.

The rule is in docs/dev/WHAT_IS_NEW.md. A pull request's text has the line `What is new: <one sentence>`, or
`What is new: nothing`; `--check` misses it in a `feat`, `fix` or `perf`. The release cut (`changelog_combines.py`)
collects those sentences, and those that `what_is_new.toml` has for a merged pull request. When a version has none at
all, the titles of its features and fixes stand in for the texts without that line. Nothing is reworded, and no model
is asked.

Under the section's own list stand those of the versions before it that this changelog does not have: a candidate's
section repeats the entries since the last final release, but each version was installed by somebody. A line `Changes:`
names the commits each version brought, so that the installed hz can say which of those entries came with which.

Usage: BODY=... uv run --script scripts/changelog_news.py --check "feat(web): title"
"""

import argparse
import functools
import importlib.util
import itertools
import os
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable, Iterator
from pathlib import Path
from types import ModuleType
from typing import Protocol

ROOT = Path(__file__).resolve().parents[1]
RULE = ROOT / "src/heinzel/modules/system/_plain_words.py"
"""The words both this script and the installed hz go by."""
BY_HAND = ROOT / "scripts/what_is_new.toml"
"""Sentences for merged pull requests, written by hand."""
VERSION = re.compile(r"v?(?P<core>\d+\.\d+\.\d+)(?:rc(?P<rc>\d+))?")
SUBJECT = re.compile(r"(?P<type>[a-z]+)(?:\([^)]+\))?!?: ")
BROUGHT = re.compile(r"(?m)^\s*(?:[-*] )?Combines \x23\d+")
PAGE = "docs/dev/WHAT_IS_NEW.md"


class Entry(Protocol):
    """One line of a changelog section, as the shared rule reads it (`_plain_words.Entry`)."""

    @property
    def number(self) -> int | None:
        """Its own pull request; None when it has none."""
        ...

    @property
    def commit(self) -> str | None:
        """The commit it landed with."""
        ...

    @property
    def via(self) -> tuple[int, ...]:
        """The pull requests that brought it along with others."""
        ...


type Pull = Callable[[int], tuple[str, str | None]]
"""A pull request's title and text by its number; no text when it can't be read."""
type Section = tuple[str, str]
"""A release heading's rest of the line, and the text under it."""


@functools.cache
def rule() -> ModuleType:
    """The shared rule, loaded by its path: a release cut has no hz installed.

    Raises:
        ImportError: It cannot be loaded.
    """
    spec = importlib.util.spec_from_file_location("_heinzel_plain_words", RULE)
    if spec is None or spec.loader is None:  # pragma: no cover - a file path always has a source loader
        msg = f"{RULE} cannot be loaded"
        raise ImportError(msg)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@functools.cache
def by_hand() -> dict[int, list[str]]:
    """The sentences written by hand, by the number of their pull request."""
    return {int(number): lines for number, lines in tomllib.loads(BY_HAND.read_text(encoding="utf-8")).items()}


def _key(version: str) -> tuple[int, int, int, float]:
    """How versions follow each other: every candidate comes before its final version.

    Raises:
        ValueError: If `version` is neither.
    """
    if (match := VERSION.fullmatch(version)) is None:
        msg = f"{version} is no release version"
        raise ValueError(msg)
    major, minor, patch = (int(part) for part in match["core"].split("."))
    return major, minor, patch, float(match["rc"] or "inf")


def _numbered_rc(version: str) -> bool:
    """Whether the number is `X.Y.ZrcN`. Whether a plain number is a candidate is another question (`release_stage`)."""
    match = VERSION.fullmatch(version)
    return match is not None and match["rc"] is not None


def section(changelog: str, version: str) -> Section | None:
    """What `changelog` has under the heading of `version`; None without one."""
    found = re.search(rf"(?m)^## \[{re.escape(version)}\](?P<rest>.*)\n", changelog)
    if found is None:
        return None
    end = re.compile(r"(?m)^## \[").search(changelog, found.end())
    return found["rest"], changelog[found.end() : end.start() if end else len(changelog)]


def published(repo: Path, version: str) -> Iterator[tuple[str, Section]]:
    """Read the releases before `version`, newest first, each with its own section as its tag has it.

    A plain number follows the plain number before it: whoever has only those never had an `X.Y.ZrcN`.

    Yields:
        Each version and its section.
    """
    tags = _git(repo, "tag", "--list", "v*").split()
    known = [tag.removeprefix("v") for tag in tags if VERSION.fullmatch(tag)]
    for before in sorted((v for v in known if _key(v) < _key(version)), key=_key, reverse=True):
        if _numbered_rc(before) and not _numbered_rc(version):
            continue
        own = section(_git(repo, "show", f"v{before}:CHANGELOG.md"), before)
        if own is not None:
            yield before, own


def _git(repo: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True, timeout=60)  # noqa: S603, S607
    return done.stdout


def news(text: str, before: str, pull: Pull) -> list[str]:
    """What the section `text` has for a person that `before` did not have; `pull` reads a pull request.

    Without any sentence, the titles of the features and fixes whose texts say neither one nor "nothing".
    """
    words, hand = rule(), by_hand()
    used: set[int] = set()
    silent: set[Entry] = set()

    def lines(entry: Entry) -> list[str]:
        unread = False
        for number in (entry.number, *entry.via):
            if number is None:
                continue
            body = "" if number in hand else pull(number)[1]
            unread = unread or body is None  # it may say "nothing", so its title does not stand in
            given = hand[number] if number in hand else words.said(body or "")
            good = [line for line in given or [] if words.problem(line) is None]
            if given is None or (given and not good):
                continue
            first = number not in used
            used.add(number)
            return good if first else []
        if not unread:
            silent.add(entry)
        return []

    fresh = words.fresh(text, before)
    found = {name: [line for one in some for line in lines(one)] for name, some in fresh.items()}
    if not any(found.values()):
        found = {
            name: [title for one in some if one in silent and (title := words.titled(one)) is not None]
            for name, some in fresh.items()
        }
    return words.chosen(found["new"], found["again"])


def write(changelog: str, version: str, earlier: Iterator[tuple[str, Section]], pull: Pull) -> str:
    """`changelog` with "What is new" in the section of `version`, above its entries; unchanged when it is there.

    Raises:
        ValueError: If it has no section for `version`.
    """
    words = rule()
    version = version.removeprefix("v")
    mine = section(changelog, version)
    if mine is None:
        msg = f"CHANGELOG.md has no section for {version}"
        raise ValueError(msg)
    rest, text = mine
    if f"\n{words.NEWS}\n" in text:
        return changelog
    before: list[tuple[str, Section]] = []
    for one in earlier:
        before.append(one)
        if section(changelog, one[0]) is not None:  # it stands below with its own section, like all before it
            break
    older = before[0][1][1] if before else ""
    own = _told(news(text, older, pull), words.brought(text, older), text)
    parts = [words.NEWS, *own, *_carried(changelog, text, before, pull)]
    head, found, entries = f"\n{text}".partition("\n### ")
    intro = [head.strip()] if head.strip() else []
    rebuilt = "\n" + "\n\n".join([*intro, *parts]) + (f"\n\n### {entries}" if found else "\n\n")
    return changelog.replace(f"## [{version}]{rest}\n{text}", f"## [{version}]{rest}\n{rebuilt}", 1)


def _told(lines: list[str], changes: list[Entry], text: str) -> Iterator[str]:
    """Write what a version brought: its sentences, and which entries of the section `text` came with it.

    Yields:
        The list, then the line with the commits; without a sentence and a change, that there is nothing to know.
    """
    words = rule()
    here = {entry.commit for entry in words.entries(text)}
    if lines:
        yield "\n".join(f"- {line}" for line in lines)
    if (landed := words.landed(entry.commit for entry in changes if entry.commit in here)) is not None:
        yield landed
    if not lines and not changes:
        yield words.NONE


def _carried(changelog: str, text: str, before: list[tuple[str, Section]], pull: Pull) -> Iterator[str]:
    """Read the lists of the versions `before` that `changelog` does not have, newest first; `text` has their entries.

    Yields:
        A version's heading, then its lines.
    """
    words = rule()
    for place, ((name, (rest, said)), older) in enumerate(itertools.pairwise([*before, None])):
        if section(changelog, name) is not None:  # it stands below with its own section, like all before it
            return
        prior = older[1][1] if older else ""
        listed = f"\n{said}".partition(f"\n{words.NEWS}\n")[2].partition("\n### ")[0].partition("\n#### ")[0]
        lines = [line.removeprefix("- ") for line in listed.splitlines() if line.startswith("- ")]
        if not listed:  # cut before there were such lists: its titles say it, and for older ones the changes alone
            lines = words.told(said, prior, by_hand()) if place < words.CARRIED else []
        elif not lines:  # a sentence written by hand since then counts, else its titles
            lines = news(said, prior, pull)
        day = re.search(r"\d{4}-\d\d-\d\d", rest)
        yield f"#### {name} - {day[0]}" if day else f"#### {name}"
        yield from _told(lines, words.brought(said, prior), text)


def check(title: str, body: str) -> list[str]:
    """What is wrong with the text of a pull request; nothing when it may go out."""
    words = rule()
    kind = SUBJECT.match(title)
    given = words.said(body)
    if given is None:
        if kind is None or kind["type"] not in words.KINDS or BROUGHT.search(body):  # a combine: its members say it
            return []
        return [
            (
                f'The text needs a line of its own: "{words.LINE} <one sentence for the person who uses hz>", '
                f'or "{words.LINE} {words.NOTHING}".'
            )
        ]
    return [f'"{line}": {why}.' for line in given if (why := words.problem(line)) is not None]


def main(argv: list[str] | None = None) -> int:
    """Check the text in $BODY of a pull request with this title."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--check", required=True, metavar="TITLE", help="the pull request's title; its text is $BODY")
    parser.add_argument("--warn", action="store_true", help="only say it, as a notice of the GitHub run, and pass")
    args = parser.parse_args(argv)
    problems = check(args.check, os.environ.get("BODY", ""))
    for line in problems:
        if args.warn:
            text = f"{line} Without it, people read nothing about this change. See {PAGE}."
            print(f"::notice title=What is new::{text.replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A')}")
        else:
            print(line, file=sys.stderr)
    if problems and not args.warn:
        print(f"What is new for whom: {PAGE}", file=sys.stderr)
    return 1 if problems and not args.warn else 0


if __name__ == "__main__":
    sys.exit(main())
