# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Expand combine commits in one release section of CHANGELOG.md into one entry per member pull request.

A combine pull request lands several member pull requests as one squash commit. git-cliff sees only its subject
("feat(web): combine of 7 web changes (#679)"), so the changelog would not say what was released. The squash body
lists the members, one line each, as `hz-combine` writes them:

    Combines #659 feat(web): links standard, no text links in chrome

A line can wrap (GitHub and editors wrap long bodies): the lines that follow, up to a blank line or the next
`Combines`, continue the title. This replaces each combine entry with the members' entries, each under the group of
its own conventional type, linking the member pull request and the combine as `(#659 as a link, via #679 as a link)`.
An introduction that only says "combine of" is rewritten from the members' feature and fix titles.

An integration pull request (a release assembled on an `integrate/*` branch) lands the same way. Its squash body
lists each change as `scripts/integration_changelog.py` writes it, optionally as a list item, with the change's own
pull request number when it had one:

    - Integrates fix(web): keep closed browser tabs closed (#1003)

Its entries link the change's pull request if any and the integration as `via #997`. A written introduction is kept.
The block's closing `Maintenance: N changes ...` line becomes one entry under "Maintenance".
`--body SHA=FILE` reads a commit's message from FILE instead of git: that corrects a published section whose squash
body predates the list.

A `Combines #N` line without a title (optionally ending in a period) is read the same way, from the member's
pull request.

A combine whose body has no `Combines` lines (a hand-written "Members:" list, or only the title "fix: 0.9.78 combine of
1125, 1126 and 1131") is expanded from its member numbers: the "Members:" bullets `- #N ...`, else the numbers in the
title. Each member's own pull request title, read with `gh api`, gives its type and title. A member that is a combine
itself is expanded the same way, so `#1117` landed in `#1125` that landed in `#1132` reads `(#1117, via #1125, #1132)`.
A member title that is no conventional commit, or a combine that names no members, fails loudly; a section that would
still hold a "combine of" line fails too, so the notes never show a combine instead of its changes.

Usage: uv run --script scripts/changelog_combines.py CHANGELOG.md --version X.Y.Z [--repo DIR] [--body SHA=FILE]
(`gh` must be signed in, or GH_TOKEN set, when a combine does not list its members as `Combines #N type: title`.)
"""

import argparse
import functools
import importlib.util
import json
import re
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

MEMBER = re.compile(r"^Combines #(?P<number>\d+) (?P<subject>\S.*)$")
# A member named without its title (`Combines #1378.`): its title is read from the pull request.
BARE_MEMBER = re.compile(r"^Combines #(?P<number>\d+)\.?$")
# Only a conventional subject starts an integrated change, so a wrapped title that begins with "Integrates" continues.
INTEGRATED = re.compile(r"^(?:[-*] )?Integrates (?P<subject>[a-z]+(?:\([^)]+\))?!?: \S.*)$")
SUBJECT = re.compile(
    r"^(?P<type>[a-z]+)(?:\((?P<scope>[^)]+)\))?(?P<breaking>!)?: (?P<title>\S.*?)(?: \(#(?P<number>\d+)\))?$"
)
# What `integration_changelog.py` appends for the record and the changelog leaves out: `[bead abc12]`.
REFS = re.compile(r"(?: \[bead [^\]]+\])+$")


class BodyOf(Protocol):
    """Read a commit's full message by its SHA."""

    def __call__(self, sha: str) -> str:
        """Return the message of commit `sha`."""
        ...


class PullOf(Protocol):
    """Read a pull request's title and body by the repository's web URL and its number."""

    def __call__(self, repository: str, number: int) -> tuple[str, str]:
        """Return the title and body of pull request `number` of `repository` (https://github.com/OWNER/REPO)."""
        ...


ENTRY = re.compile(
    r"^- .*\(\x5b[0-9a-f]{7}\]\((?P<url>(?P<repo>[^)]*)/commit/(?P<sha>[0-9a-f]{7,40}))\)\)\s*$",
)
COMBINE_PR = re.compile(r"\[\x23(\d+)\]\(")
INTRO_SAYS_COMBINE = re.compile(r"\bcombine of\b", re.IGNORECASE)
COMBINE = INTRO_SAYS_COMBINE
# The members a combine names in its title: "combine of 1125, 1126 and 1131", "combine of #1117, #1118".
# One character class, so the match is linear; `listed_numbers` wants at least two numbers ("combine of 4" is a count).
TITLE_LIST = re.compile(r"\bcombine of (?P<list>[\d#, and]+)", re.IGNORECASE)
# A hand-written "Members:" block lists one member per bullet: "- #1125 combine of ...".
LISTED = re.compile(r"^[-*] #(?P<number>\d+)\b")
SQUASH_SUFFIX = re.compile(r"\s*\(#\d+\)\s*$")
# A pull request's own entry links its number first; an entry landed by a combine says "via" before the combine's.
OWN_PR = re.compile(r"\(\[\x23(\d+)\]\(")
MAX_DEPTH = 5
# An entry this script wrote: it links the combine or integration that landed it. Expanding is idempotent.
ALREADY = re.compile(r"\(via \[\x23\d+\]\(|, via \[\x23\d+\]\(")
# The groups of git-cliff's commit_parsers in pyproject.toml, in their order.
GROUPS = {
    "breaking": "💥 Breaking changes",
    "security": "🛡️ Security",
    "feat": "✨ Features",
    "fix": "🐛 Bug fixes",
    "perf": "⚡ Performance",
    "docs": "📚 Documentation",
    "doc": "📚 Documentation",
    "refactor": "♻️ Refactoring",
    "test": "🧪 Testing",
    "build": "🏗️ Build and CI",
    "ci": "🏗️ Build and CI",
    "revert": "⏪ Reverts",
    "chore": "🧹 Miscellaneous",
    "style": "🧹 Miscellaneous",
}
MAINTENANCE_GROUP = "🧹 Maintenance"
ORDER = [*dict.fromkeys(GROUPS.values()), MAINTENANCE_GROUP]
# The count `integration_changelog.py` ends its block with: build, CI and test changes are counted, not listed.
MAINTENANCE = re.compile(r"(?m)^Maintenance: (?P<count>\d+) changes?\b")
INTRO_ITEMS = 4


@dataclass(frozen=True)
class Member:
    """One member of a combine (`Combines #N type(scope): title`) or of an integration (`Integrates type: title`).

    An integrated change has a number only when it landed through a pull request of its own.
    """

    number: int | None
    type: str
    scope: str | None
    breaking: bool
    title: str

    @property
    def group(self) -> str:
        """The changelog group git-cliff would have put the member's own commit in."""
        if self.breaking:
            return GROUPS["breaking"]
        if self.scope == "security":
            return GROUPS["security"]
        return GROUPS.get(self.type, GROUPS["chore"])


def members(body: str) -> list[Member]:
    """The members a combine or integration commit's body lists; lines that are no conventional subject are skipped."""
    found: list[Member] = []
    pending: list[str] | None = None

    def flush() -> None:
        if pending is None:
            return
        number, subject = pending[0], REFS.sub("", " ".join(pending[1:]))
        if match := SUBJECT.match(subject):
            own = number or match["number"]
            found.append(
                Member(
                    int(own) if own else None,
                    match["type"],
                    match["scope"],
                    bool(match["breaking"]),
                    match["title"].strip(),
                )
            )

    for raw in body.splitlines():
        line = raw.strip()
        if match := MEMBER.match(line):
            flush()
            pending = [match["number"], match["subject"].strip()]
        elif match := INTEGRATED.match(line):
            flush()
            pending = ["", match["subject"].strip()]
        elif pending is not None and line and not line.startswith(("<!--", "Combines", "- ", "* ")):
            pending.append(line)
        else:
            flush()
            pending = None
    flush()
    return found


def listed_numbers(title: str, body: str) -> list[int]:
    """The member numbers a combine names: `Combines #N` lines, else "Members:" bullets, else its title's list."""
    lines = [raw.strip() for raw in body.splitlines()]
    found = [int(m["number"]) for line in lines if (m := MEMBER.match(line) or BARE_MEMBER.match(line))]
    if not found and "Members:" in lines:
        for line in lines[lines.index("Members:") + 1 :]:
            if not line:
                break
            if match := LISTED.match(line):
                found.append(int(match["number"]))
    if not found and (match := TITLE_LIST.search(SQUASH_SUFFIX.sub("", title))):
        numbers = [int(n) for n in re.findall(r"\d+", match["list"])]
        found = numbers if len(numbers) > 1 else []
    return list(dict.fromkeys(found))


@dataclass(frozen=True)
class Landed:
    """A combine member and the combines that landed it, innermost first."""

    member: Member
    via: tuple[int, ...]


def resolve(
    repository: str, number: int, pull: tuple[str, str], *, pull_of: PullOf | None, via: tuple[int, ...] = ()
) -> list[Landed]:
    """The members of combine `number` (its `pull` title and body), each by its own title; nested ones expanded.

    Raises:
        ValueError: If the combine names no members, a member has no conventional title, the combines nest too deep or
            a title must be read and there is no way to read it.
    """
    title, body = pull
    chain = (number, *via)
    if len(chain) > MAX_DEPTH or number in via:
        msg = f"combine #{number} nests too deep: {' in '.join(f'#{n}' for n in chain)}"
        raise ValueError(msg)
    numbers = listed_numbers(title, body)
    if not numbers:
        msg = f"combine #{number} ({title.strip()!r}) names no members; list them as `Combines #N type: title`"
        raise ValueError(msg)
    given = {m.number: m for m in members(body) if m.number is not None}
    found: list[Landed] = []
    for member in numbers:
        if member in given and not COMBINE.search(given[member].title):
            found.append(Landed(given[member], chain))
            continue
        if member in chain:
            msg = f"combine #{number} nests too deep: it names #{member}, which landed it"
            raise ValueError(msg)
        if pull_of is None:
            msg = f"combine #{number}: member #{member} needs its pull request title; give a pull request reader"
            raise ValueError(msg)
        own_title, own_body = pull_of(repository, member)
        if COMBINE.search(own_title):
            found += resolve(repository, member, (own_title, own_body), pull_of=pull_of, via=chain)
            continue
        match = SUBJECT.match(SQUASH_SUFFIX.sub("", own_title.strip()))
        if match is None:
            msg = f"member #{member} of combine #{number} has no conventional title: {own_title.strip()!r}"
            raise ValueError(msg)
        found.append(
            Landed(
                Member(member, match["type"], match["scope"], bool(match["breaking"]), match["title"].strip()), chain
            )
        )
    return found


def entry(member: Member, combine: str | Sequence[str | int] | None, commit_url: str, sha: str) -> str:
    """One changelog entry for a member, linking its pull request and the combines that landed it, innermost first."""
    pull = commit_url.rsplit("/commit/", 1)[0] + "/pull/"
    scope = f"**{member.scope}:** " if member.scope else ""
    links = [f"[\x23{member.number}]({pull}{member.number})"] if member.number is not None else []
    chain = [combine] if isinstance(combine, str) else list(combine or [])
    if chain:
        links.append("via " + ", ".join(f"[\x23{n}]({pull}{n})" for n in chain))
    title = member.title[:1].upper() + member.title[1:]
    refs = f" ({', '.join(links)})" if links else ""
    return f"- {scope}{title}{refs} ([{sha[:7]}]({commit_url}))"


def maintenance_entry(count: int, combine: str | None, commit_url: str) -> str:
    """The one entry that counts an integration's build, CI, test and tooling changes."""
    pull = commit_url.rsplit("/commit/", 1)[0] + "/pull/"
    sha = commit_url.rsplit("/", 1)[1]
    via = f" (via [\x23{combine}]({pull}{combine}))" if combine else ""
    noun = "change" if count == 1 else "changes"
    return f"- {count} {noun} to build, CI, tests and tooling{via} ([{sha[:7]}]({commit_url}))"


def intro(combines: list[list[Member]]) -> str:
    """A sentence naming the first features, then fixes, taking turns between the combines.

    For example "Links standard; install the plugins a plugin requires; ...; and 8 more.".
    """
    found = [m for members_of in combines for m in members_of]
    ranked = [
        m
        for kind in ("feat", "fix")
        for row in range(max(map(len, combines), default=0))
        for members_of in combines
        if row < len(members_of) and (m := members_of[row]).type == kind
    ]
    ranked = ranked or found
    titles = [m.title for m in ranked[:INTRO_ITEMS]]
    if not titles:
        return ""
    text = "; ".join(titles)
    text = text[:1].upper() + text[1:]
    rest = len(found) - len(titles)
    return f"{text}; and {rest} more." if rest > 0 else f"{text}."


def expand(changelog: str, version: str, body_of: BodyOf, pull_of: PullOf | None = None) -> str:
    """`changelog` with the combine entries of `version`'s section expanded; other sections are kept byte for byte.

    Raises:
        ValueError: If the changelog has no section for `version`, a combine can't be expanded (see `resolve`), or the
            section would still show a "combine of" line.
    """
    version = version.removeprefix("v")
    heading = re.search(rf"(?m)^## \[{re.escape(version)}\].*\n", changelog)
    if heading is None:
        msg = f"CHANGELOG.md has no section for {version}"
        raise ValueError(msg)
    end_match = re.compile(r"(?m)^## \[").search(changelog, heading.end())
    end = end_match.start() if end_match else len(changelog)
    section = changelog[heading.end() : end]
    lines = section.split("\n")
    first = next((i for i, line in enumerate(lines) if line.startswith("### ")), len(lines))
    text = "\n".join(lines[:first]).strip()
    groups, expanded = _grouped(_rows(lines[first:], body_of, pull_of))
    if not expanded:
        _refuse_combine_lines(section, version)
        return changelog
    if not text or INTRO_SAYS_COMBINE.search(text):
        text = intro(expanded)
    names = [g for g in ORDER if groups.get(g)] + [g for g in groups if g not in ORDER and groups[g]]
    parts = [text] if text else []
    parts += ["### " + name + "\n\n" + "\n".join(groups[name]) for name in names]
    tail = "\n" if end_match else ""
    rebuilt = "\n" + "\n\n".join(parts) + "\n" + tail
    _refuse_combine_lines(rebuilt, version)
    return changelog[: heading.end()] + rebuilt + changelog[end:]


Row = tuple[str, str, list["Landed"] | None, int | None]


def _rows(lines: list[str], body_of: BodyOf, pull_of: PullOf | None) -> list[Row]:
    """Each group heading (with an empty line) and each entry, with what it expands to (see `_expansion`)."""
    rows: list[Row] = []
    current = None
    for line in lines:
        if line.startswith("### "):
            current = line[4:].strip()
            rows.append((current, "", None, None))
        elif line.strip() and current is not None:
            rows.append((current, line, *_expansion(line, body_of, pull_of)))
    return rows


def _kept(rows: list[Row]) -> set[int]:
    """The pull requests that have an entry of their own, so a combine that also carried one does not repeat it."""
    own = set()
    for _, line, landed, counted in rows:
        m = OWN_PR.search(line) if landed is None and counted is None else None
        if m and not line[: m.start()].rstrip().endswith("via"):
            own.add(int(m.group(1)))
    return own


def _add_members(groups: dict[str, list[str]], kept: set[int], landed: list[Landed], match: re.Match[str]) -> None:
    """Add one entry per member to its group; a pull request carried twice, or merged on its own too, once."""
    for item in landed:
        number = item.member.number
        if number in kept:
            continue
        if number is not None:
            kept.add(number)
        groups.setdefault(item.member.group, []).append(entry(item.member, item.via, match["url"], match["sha"]))


def _grouped(rows: list[Row]) -> tuple[dict[str, list[str]], list[list[Member]]]:
    """The entries by group, each combine or integration replaced by its members; and the members of each one."""
    kept = _kept(rows)
    groups: dict[str, list[str]] = {}
    expanded: list[list[Member]] = []
    for group, line, landed, counted in rows:
        groups.setdefault(group, [])
        match = ENTRY.match(line)
        if match is None or (landed is None and counted is None):
            if line:
                groups[group].append(line)
            continue
        _add_members(groups, kept, landed or [], match)
        if counted is not None:
            combine = COMBINE_PR.search(line)
            pr = combine.group(1) if combine else None
            groups.setdefault(MAINTENANCE_GROUP, []).append(maintenance_entry(counted, pr, match["url"]))
        expanded.append([item.member for item in landed or []])
    return groups, expanded


def _expansion(line: str, body_of: BodyOf, pull_of: PullOf | None) -> tuple[list[Landed] | None, int | None]:
    """What one entry becomes: its combine members, an integration's members and maintenance count, or (None, None).

    Raises:
        ValueError: If the entry is a combine that can't be expanded.
    """
    match = ENTRY.match(line)
    if match is None or ALREADY.search(line):
        return None, None
    message = body_of(match["sha"])
    subject = message.split("\n", 1)[0]
    combine = COMBINE_PR.search(line)
    if COMBINE.search(subject) or any(
        MEMBER.match(raw.strip()) or BARE_MEMBER.match(raw.strip()) for raw in message.splitlines()
    ):
        if combine is None:
            msg = f"combine entry links no pull request of its own: {line}"
            raise ValueError(msg)
        return resolve(match["repo"], int(combine.group(1)), (subject, message), pull_of=pull_of), None
    found = members(message)
    counted = MAINTENANCE.search(message)
    if not (found or counted):
        return None, None
    via = (int(combine.group(1)),) if combine else ()
    return [Landed(m, via) for m in found], int(counted["count"]) if counted else None


def _refuse_combine_lines(section: str, version: str) -> None:
    """Fail when the notes of `version` would show a combine instead of its changes.

    Raises:
        ValueError: If a line of `section` says "combine of".
    """
    if bad := [line for line in section.splitlines() if COMBINE.search(line)]:
        msg = f"the notes of {version} still show a combine instead of its members: {bad[0]}"
        raise ValueError(msg)


def git_body(repo: Path) -> BodyOf:
    """Read a commit's full message with git in `repo`."""

    def body(sha: str) -> str:
        return subprocess.run(  # noqa: S603
            ["git", "-C", str(repo), "log", "-1", "--format=%B", sha],  # noqa: S607
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        ).stdout

    return body


def gh_pull() -> PullOf:
    """Read pull request titles and bodies with `gh api` (GH_TOKEN in CI), each once."""
    seen: dict[tuple[str, int], tuple[str, str]] = {}

    def pull(repository: str, number: int) -> tuple[str, str]:
        key = (repository, number)
        if key not in seen:
            slug = repository.removeprefix("https://github.com/").strip("/")
            done = subprocess.run(  # noqa: S603
                ["gh", "api", f"repos/{slug}/pulls/{number}", "--jq", '{title: .title, body: (.body // "")}'],  # noqa: S607
                capture_output=True,
                text=True,
                check=True,
                timeout=60,
            )
            data = json.loads(done.stdout)
            seen[key] = (str(data["title"]), str(data["body"]))
        return seen[key]

    return pull


def with_bodies(files: list[str], fallback: BodyOf) -> BodyOf:
    """Read the messages of the commits named by `SHA=FILE` from their files and every other one from `fallback`.

    A SHA may be abbreviated; it names every commit whose full SHA starts with it.

    Raises:
        ValueError: If an item is not `SHA=FILE`.
    """
    given: dict[str, str] = {}
    for item in files:
        sha, sep, path = item.partition("=")
        if not sep or not re.fullmatch(r"[0-9a-f]{7,40}", sha):
            msg = f"--body takes SHA=FILE, not {item!r}"
            raise ValueError(msg)
        given[sha] = Path(path).read_text(encoding="utf-8")

    def body(sha: str) -> str:
        found = [text for prefix, text in given.items() if sha.startswith(prefix) or prefix.startswith(sha)]
        return found[0] if found else fallback(sha)

    return body


def with_news(changelog: str, version: str, repo: Path, pull_of: PullOf) -> str:
    """`changelog` with "What is new" for a person in the section of `version` (`changelog_news.py`).

    Plugins have no such script, and theirs stays as it is. Whatever goes wrong is said and never holds a release up:
    without the list, hz takes the sentences from the titles.
    """
    path = Path(__file__).with_name("changelog_news.py")
    if not path.is_file():
        return changelog
    found = re.search(r"\[\x23\d+\]\((?P<repo>https://github\.com/[^/)]+/[^/)]+)/pull/", changelog)

    @functools.cache
    def pull(number: int) -> tuple[str, str | None]:
        try:
            return pull_of(found["repo"], number) if found else ("", "")
        except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
            print(f"The text of #{number} can't be read, so no sentence of it counts: {exc}", file=sys.stderr)
            return "", None  # unlike a text without the line: its title must not stand in

    try:
        spec = importlib.util.spec_from_file_location("changelog_news", path)
        news = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
        spec.loader.exec_module(news)  # type: ignore[union-attr]
        written: str = news.write(changelog, version, news.published(repo, version.removeprefix("v")), pull)
    except (ImportError, OSError, ValueError, LookupError, subprocess.SubprocessError) as exc:
        print(f'"What is new" is left out: {exc}', file=sys.stderr)
        return changelog
    return written


def main(argv: list[str] | None = None) -> int:
    """Rewrite the changelog in place."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("changelog", type=Path)
    parser.add_argument("--version", required=True)
    parser.add_argument("--repo", type=Path, default=Path())
    parser.add_argument("--body", action="append", default=[], metavar="SHA=FILE")
    args = parser.parse_args(argv)
    try:
        body_of, pull_of = with_bodies(args.body, git_body(args.repo)), gh_pull()
        text = expand(args.changelog.read_text(encoding="utf-8"), args.version, body_of, pull_of)
    except (OSError, ValueError, KeyError, subprocess.CalledProcessError) as exc:
        detail = exc.stderr.strip() if isinstance(exc, subprocess.CalledProcessError) and exc.stderr else ""
        print(f"{exc} {detail}".strip(), file=sys.stderr)
        return 1
    args.changelog.write_text(
        text if args.body else with_news(text, args.version, args.repo, pull_of), encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
