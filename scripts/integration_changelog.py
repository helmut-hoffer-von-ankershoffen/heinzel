# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Print the "Integrated changes" block for an integration pull request's body, one line per change.

A release assembled on an integration branch (`integrate/059`) merges many feature and fix branches and lands on main
as one squash commit, whose message is the pull request's title and body. git-cliff sees only the title, so without
this block the changelog shows one line for the whole release. The release script expands each line into its own
changelog entry (`scripts/changelog_combines.py`):

    - Integrates feat(web): show the track picker from the album cover (#1003)

The lines come from the conventional commits between BASE and HEAD, merges left out. Only what a user can notice is
listed: features, fixes, performance, documentation, reverts and breaking changes. Integration glue ("fix: integrate
the reviewed repairs", "feat: prepare 0.9.59 on the 0.9.58 merge") is left out. Maintenance is counted, not listed:
chores, styling, tests, refactorings, build and CI changes, the `ci`, `test`, `build`, `release`, `dx`, `deps` and
`template` scopes, and type-checker, linter and spelling fixes. The block ends with `Maintenance: N changes`.

Titles lose the tracker codes commits carry, which mean nothing to a reader: a leading code with a digit ("rx0d send
agenda writable", "c2s.6 restart ...") and trailing ones in parentheses ("(25i3)", "(c2s.1)", "(xccg5, ylm0k)");
a leading code without a digit only when the same code ends another title, is a `Bead:` footer or is given with
`--code`. Footers are not copied. The same change picked onto several branches is listed once. A trailing `(#N)` is
kept. `--changelog` leaves out changes an earlier release already lists. Entries that only file an ADR number
somewhere ("name ADR 0173 in the Chrome import sources", "renumber ... to 0168") count as maintenance.

A change undone later on the branch is neither listed nor counted, and neither is the change that undid it. A
`git revert` (`Revert "fix: x"`, or `revert: fix: x`) is found by its subject. A later commit that restores the old
code by hand cannot be told apart reliably from one that builds on it, so such pairs are named with `--drop TITLE`
(the title with or without its `type(scope): `). The block records every dropped change as a `- Drops ...` line, so
the reviewed list lives in the pull request body; `--body FILE` reads those lines back from the current body
(`gh pr view N --json body --jq .body > body.md`). A drop that matches nothing is reported on stderr.

Open the integration pull request with the block under the release summary:

    { cat summary.md; echo; uv run --script scripts/integration_changelog.py --head integrate/059; } > body.md
    gh pr create --base main --head integrate/059 --title "feat: integrate Heinzel 0.9.59" --body-file body.md

Usage: uv run --script scripts/integration_changelog.py [--base REF] [--head REF] [--repo DIR] [--changelog FILE]
       [--code CODE ...] [--drop TITLE ...] [--body FILE]
"""

import argparse
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

SUBJECT = re.compile(
    r"^(?P<type>[a-z]+)(?:\((?P<scope>[^)]+)\))?(?P<breaking>!)?: (?P<title>\S.*?)(?: \(#(?P<number>\d+)\))?$"
)
CODE = r"[a-z0-9]{2,6}(?:\.\d+)?"
TRAILING_CODES = re.compile(rf"\s*\((?P<codes>{CODE}(?:, {CODE})*)\)$")
LEADING_CODE = re.compile(rf"^(?P<code>{CODE}) (?=\S)")
BEAD = re.compile(r"(?mi)^Bead:\s*(?:[\w-]*-)?(?P<id>[a-z0-9]{2,6}(?:\.\d+)?)\s*$")
BREAKING = re.compile(r"(?m)^BREAKING[ -]CHANGE:")
# Commits that only carry other commits onto the branch; the carried commits are listed themselves.
GLUE = re.compile(
    r"^(?:integrate|merge)\b"
    r"|^(?:prepare|reconcile|bind|compose|assemble)\b.*(?:\b\d+\.\d+(?:\.\d+)?\b|candidate|integration)",
    re.IGNORECASE,
)
# Listed types in changelog order: what a user of a release can notice.
KINDS = ("feat", "fix", "perf", "docs", "doc", "revert")
# Scopes and titles of the development process, counted as maintenance even as a feature or fix.
MAINTENANCE_SCOPES = frozenset({"ci", "test", "tests", "build", "release", "dx", "deps", "template"})
MAINTENANCE_TITLE = re.compile(
    r"\b(?:pyright|mypy|ruff|typos|lint|linter|ratchets?|fixtures?|in tests|integration changelog)\b|^regenerate\b"
    # ADR bookkeeping: an ADR number filed in sources, renumbered, or an amendment fitted to the template.
    r"|^(?:name|cite|mention|renumber)\b.*\b(?:ADR\b|\d{4}\b)|\b(?:in|to) (?:the )?template(?: shape)?$"
    r"|\bADR \d{4} in (?:the )?template shape\b"
    # Spelling allowlists: "carry the allowed French word into the plugin template".
    r"|\ballowed (?:\w+ )?words?\b",
    re.IGNORECASE,
)
# A revert by git (`Revert "fix: x"`) or as a conventional commit (`revert: fix: x`).
REVERT = re.compile(r'^(?:Revert "(?P<quoted>.+)"|revert(?:\([^)]+\))?: (?P<plain>.+))$')
DROPS_LEADER = "Undone on this branch, not listed:"
DROP_LINE = re.compile(r"^- Drops (?P<title>\S.*)$")
LEADER = "Integrated changes:"
MAINTENANCE = "Maintenance: {count} {noun} to build, CI, tests and tooling, not listed one by one."
ENTRY_TITLE = re.compile(r"^- (?:\*\*[^*]+:\*\* )?(?P<title>.+?)(?: \(\[#\d+\].*)?(?: \(\[[0-9a-f]{7}\].*)$")


@dataclass
class Change:
    """One listed change: its conventional subject, its title without tracker codes."""

    type: str
    scope: str | None
    breaking: bool
    title: str
    number: str | None

    @property
    def key(self) -> tuple[str, str]:
        """What makes two commits the same change: the type and the title, case and spacing ignored."""
        return self.type, normalized(self.title)

    def line(self) -> str:
        """The body line, as `changelog_combines.py` reads it."""
        scope = f"({self.scope})" if self.scope else ""
        bang = "!" if self.breaking else ""
        number = f" (#{self.number})" if self.number else ""
        return f"- Integrates {self.type}{scope}{bang}: {self.title}{number}"


def normalized(title: str) -> str:
    """A title compared without case, spacing and a trailing full stop."""
    return " ".join(title.lower().split()).rstrip(".")


def trailing_codes(title: str) -> list[str]:
    """The tracker codes in parentheses at the end of `title`: `(25i3)`, `(xccg5, ylm0k)`."""
    match = TRAILING_CODES.search(title)
    return match["codes"].split(", ") if match else []


def _mixed(code: str) -> bool:
    """Whether a token has both a letter and a digit, as tracker codes do and words and numbers ("0176") do not."""
    return any(c.isdigit() for c in code) and any(c.isalpha() for c in code)


def clean(title: str, known: frozenset[str] = frozenset()) -> str:
    """`title` without tracker codes: trailing ones in parentheses, a leading one of letters and digits or `known`."""
    title = TRAILING_CODES.sub("", title.strip())
    if (match := LEADING_CODE.match(title)) and (_mixed(match["code"]) or match["code"] in known):
        title = title[match.end() :]
    return title.strip()


def parse(message: str, known: frozenset[str] = frozenset()) -> Change | None:
    """The change a commit message makes, or None if it is not listed (unconventional, maintenance or glue)."""
    change = _conventional(message, known)
    return None if change is None or maintenance(change) else change


def _conventional(message: str, known: frozenset[str]) -> Change | None:
    """Any conventional change but integration glue; None for an unconventional message or glue."""
    subject, _, body = message.strip().partition("\n")
    match = SUBJECT.match(subject.strip())
    if match is None:
        return None
    title = clean(match["title"], known)
    if not title or GLUE.match(title) or subject.startswith("chore(release)"):
        return None
    breaking = bool(match["breaking"]) or bool(BREAKING.search(body))
    kind = "docs" if match["type"] == "doc" else match["type"]
    return Change(kind, match["scope"], breaking, title, match["number"])


def maintenance(change: Change) -> bool:
    """Whether a change belongs to the development process: counted, not listed. A breaking change is listed."""
    if change.breaking:
        return False
    return (
        change.type not in KINDS
        or (change.scope or "") in MAINTENANCE_SCOPES
        or bool(MAINTENANCE_TITLE.search(change.title))
    )


def released_titles(changelog: str) -> set[str]:
    """The normalized titles of every entry in a changelog, to leave out what an earlier release lists."""
    return {normalized(m["title"]) for line in changelog.splitlines() if (m := ENTRY_TITLE.match(line.strip()))}


def known_codes(messages: list[str]) -> frozenset[str]:
    """Every tracker code that ends a subject or is a `Bead:` footer in `messages`.

    A leading token equal to one of them is a code too.
    """
    found: set[str] = set()
    for message in messages:
        if match := SUBJECT.match(message.strip().partition("\n")[0].strip()):
            found.update(trailing_codes(match["title"]))
        found.update(m["id"] for m in BEAD.finditer(message))
    return frozenset(found)


@dataclass
class Changes:
    """What an integration branch changes: the listed changes, the maintenance count and the dropped subjects."""

    listed: list[Change] = field(default_factory=list[Change])
    maintenance: int = 0
    dropped: list[str] = field(default_factory=list[str])
    unmatched: list[str] = field(default_factory=list[str])


def _subject(message: str) -> str:
    return message.strip().partition("\n")[0].strip()


def without_reverts(messages: list[str]) -> tuple[list[str], list[str]]:
    """`messages` without reverted commits and their reverts, and the subjects of both, oldest first.

    A revert of a revert brings the change back: each revert undoes the latest still-standing commit it names.
    """
    undone: set[int] = set()
    undid: dict[int, int] = {}  # a revert's index -> the index of the commit it undid
    for index, message in enumerate(messages):
        match = REVERT.match(_subject(message))
        if match is None:
            continue
        target = normalized(match["quoted"] or match["plain"])
        named = [i for i in range(index) if normalized(_subject(messages[i])) == target]
        if standing := [i for i in named if i not in undone]:
            undone.update((standing[-1], index))
            undid[index] = standing[-1]
        elif reverts := [i for i in named if i in undid]:
            # Reverting a revert: the change it undid stands again; both reverts are left out.
            undone.discard(undid.pop(reverts[-1]))
            undone.add(index)
    kept = [m for i, m in enumerate(messages) if i not in undone]
    return kept, [_subject(messages[i]) for i in sorted(undone)]


def drops_in(body: str) -> list[str]:
    """The titles a pull request body's `- Drops ...` lines name."""
    return [m["title"].strip() for line in body.splitlines() if (m := DROP_LINE.match(line.strip()))]


def collect(
    messages: list[str],
    released: set[str] | None = None,
    codes: frozenset[str] = frozenset(),
    drops: list[str] | None = None,
) -> Changes:
    """The changes of `messages` (oldest first), each once: listed ones grouped by type, maintenance counted.

    Reverted commits, their reverts and the changes `drops` names are left out and recorded in `dropped`; a drop that
    names no change is recorded in `unmatched`.
    """
    known = known_codes(messages) | codes
    messages, dropped = without_reverts(messages)
    # A drop read back from a body may name a revert pair found again here: that is no stale drop.
    reverted = {normalized(subject) for subject in dropped}
    wanted = {normalized(clean(d, known)): d for d in drops or [] if normalized(d) not in reverted}
    used: set[str] = set()
    found: dict[tuple[str, str], Change] = {}
    counted: set[tuple[str, str]] = set()
    for message in messages:
        change = _conventional(message, known)
        if change is None or normalized(change.title) in (released or set()):
            continue
        hit = {normalized(change.title), normalized(change.line().removeprefix("- Integrates "))} & wanted.keys()
        if hit:
            used |= hit
            dropped.append(change.line().removeprefix("- Integrates "))
            continue
        if maintenance(change):
            counted.add(change.key)
        elif (seen := found.get(change.key)) is None:
            found[change.key] = change
        else:
            seen.number = seen.number or change.number
            seen.breaking = seen.breaking or change.breaking
    order = {kind: index for index, kind in enumerate(KINDS)}
    listed = sorted(found.values(), key=lambda c: (not c.breaking, order.get(c.type, -1)))
    unmatched = [title for key, title in wanted.items() if key not in used]
    return Changes(listed, len(counted - found.keys()), list(dict.fromkeys(dropped)), unmatched)


def changes(messages: list[str], released: set[str] | None = None) -> list[Change]:
    """The listed changes of `messages` (oldest first), once each, grouped by type in changelog order."""
    return collect(messages, released).listed


def block(listed: list[Change], maintained: int = 0, dropped: list[str] | None = None) -> str:
    """The body block: a leader line, one list item per change, the maintenance count and the dropped changes.

    Empty if there is nothing to say.
    """
    if not listed and not maintained and not dropped:
        return ""
    parts = ["\n".join(change.line() for change in listed)] if listed else []
    if maintained:
        parts.append(MAINTENANCE.format(count=maintained, noun="change" if maintained == 1 else "changes"))
    if dropped:
        parts.append(DROPS_LEADER + "\n\n" + "\n".join(f"- Drops {subject}" for subject in dropped))
    return LEADER + "\n\n" + "\n\n".join(parts) + "\n"


def git_messages(repo: Path, base: str, head: str) -> list[str]:
    """The full messages of the commits in `base..head` without merges, oldest first.

    Raises:
        ValueError: If a revision is empty or starts with `-`, so git could read it as an option.
        OSError: If git is not installed.
    """
    for name, revision in (("--base", base), ("--head", head)):
        if not revision or revision.startswith("-"):
            msg = f"{name} takes a revision, not an option or nothing: {revision!r}"
            raise ValueError(msg)
    executable = shutil.which("git")
    if executable is None:
        msg = "git is required to read the integration branch"
        raise OSError(msg)
    log = ["log", "--no-merges", "--reverse", "--format=%B%x1e", "--end-of-options", f"{base}..{head}", "--"]
    out = subprocess.run(  # noqa: S603 - revisions refused above and after --end-of-options
        [executable, "-C", str(repo), *log],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout
    return [entry.strip() for entry in out.split("\x1e") if entry.strip()]


def main(argv: list[str] | None = None) -> int:
    """Print the block for the integration branch."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--base", default="origin/main", help="what the branch lands on (default origin/main)")
    parser.add_argument("--head", default="HEAD", help="the integration branch (default HEAD)")
    parser.add_argument("--repo", type=Path, default=Path())
    parser.add_argument("--changelog", type=Path, help="leave out changes this changelog already lists")
    parser.add_argument("--code", action="append", default=[], help="a tracker code to strip where it leads a title")
    parser.add_argument("--drop", action="append", default=[], help="a change undone on the branch, by its title")
    parser.add_argument("--body", type=Path, help="read the reviewed `- Drops ...` lines from this pull request body")
    args = parser.parse_args(argv)
    try:
        messages = git_messages(args.repo, args.base, args.head)
        released = released_titles(args.changelog.read_text(encoding="utf-8")) if args.changelog else None
        drops = [*args.drop, *(drops_in(args.body.read_text(encoding="utf-8")) if args.body else [])]
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(getattr(exc, "stderr", "") or exc, file=sys.stderr)
        return 1
    found = collect(messages, released, frozenset(args.code), drops)
    for title in found.unmatched:
        print(f"--drop names no change on the branch: {title}", file=sys.stderr)
    sys.stdout.write(block(found.listed, found.maintenance, found.dropped))
    return 0


if __name__ == "__main__":
    sys.exit(main())
