# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Print the "Integrated changes" block for an integration pull request's body, one line per change.

A release assembled on an integration branch (`integrate/059`) merges many feature and fix branches and lands on main
as one squash commit, whose message is the pull request's title and body. git-cliff sees only the title, so without
this block the changelog shows one line for the whole release. The release script expands each line into its own
changelog entry (`scripts/changelog_combines.py`):

    - Integrates feat(web): show the track picker from the album cover (#1003) [bead 7joh7]

The lines come from the conventional commits between BASE and HEAD, merges left out. Only what a user can notice is
listed: features, fixes, performance, documentation, reverts and breaking changes; chores, styling, tests,
refactorings, build and CI changes are left out, and so is integration glue ("fix: integrate the reviewed repairs",
"chore: reconcile ..."). The same change picked onto several branches is listed once. A trailing `(#N)` is kept, and
`Bead:` footers are appended as `[bead ID]`. `--changelog` leaves out changes an earlier release already lists.

Open the integration pull request with the block under the release summary:

    { cat summary.md; echo; uv run --script scripts/integration_changelog.py --head integrate/059; } > body.md
    gh pr create --base main --head integrate/059 --title "feat: integrate Heinzel 0.9.59" --body-file body.md

Usage: uv run --script scripts/integration_changelog.py [--base REF] [--head REF] [--repo DIR] [--changelog FILE]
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
BEAD = re.compile(r"(?mi)^Bead:\s*(?P<id>[A-Za-z0-9][\w.-]*)\s*$")
BREAKING = re.compile(r"(?m)^BREAKING[ -]CHANGE:")
# Commits that only carry other commits onto the branch; the carried commits are listed themselves.
GLUE = re.compile(
    r"^(?:integrate|merge)\b|^(?:reconcile|bind|compose|assemble)\b.*(?:\b\d+\.\d+(?:\.\d+)?\b|candidate|integration)",
    re.IGNORECASE,
)
# Listed types in changelog order: what a user of a release can notice.
KINDS = ("feat", "fix", "perf", "docs", "doc", "revert")
LEADER = "Integrated changes:"
ENTRY_TITLE = re.compile(r"^- (?:\*\*[^*]+:\*\* )?(?P<title>.+?)(?: \(\[#\d+\].*)?(?: \(\[[0-9a-f]{7}\].*)$")


@dataclass
class Change:
    """One listed change: its conventional subject and the bead references of the commits that made it."""

    type: str
    scope: str | None
    breaking: bool
    title: str
    number: str | None
    beads: list[str] = field(default_factory=list[str])

    @property
    def key(self) -> tuple[str, str]:
        """What makes two commits the same change: the type and the title, case and spacing ignored."""
        return self.type, normalized(self.title)

    def line(self) -> str:
        """The body line, as `changelog_combines.py` reads it."""
        scope = f"({self.scope})" if self.scope else ""
        bang = "!" if self.breaking else ""
        number = f" (#{self.number})" if self.number else ""
        beads = "".join(f" [bead {bead}]" for bead in self.beads)
        return f"- Integrates {self.type}{scope}{bang}: {self.title}{number}{beads}"


def normalized(title: str) -> str:
    """A title compared without case, spacing and a trailing full stop."""
    return " ".join(title.lower().split()).rstrip(".")


def parse(message: str) -> Change | None:
    """The change a commit message makes, or None if it is not listed (unconventional, noise or glue)."""
    subject, _, body = message.strip().partition("\n")
    match = SUBJECT.match(subject.strip())
    if match is None:
        return None
    breaking = bool(match["breaking"]) or bool(BREAKING.search(body))
    kind = match["type"]
    if (kind not in KINDS and not breaking) or GLUE.match(match["title"]):
        return None
    kind = "docs" if kind == "doc" else kind
    beads = list(dict.fromkeys(m["id"] for m in BEAD.finditer(body)))
    return Change(kind, match["scope"], breaking, match["title"].strip(), match["number"], beads)


def released_titles(changelog: str) -> set[str]:
    """The normalized titles of every entry in a changelog, to leave out what an earlier release lists."""
    return {normalized(m["title"]) for line in changelog.splitlines() if (m := ENTRY_TITLE.match(line.strip()))}


def changes(messages: list[str], released: set[str] | None = None) -> list[Change]:
    """The listed changes of `messages` (oldest first), once each, grouped by type in changelog order."""
    found: dict[tuple[str, str], Change] = {}
    for message in messages:
        change = parse(message)
        if change is None or normalized(change.title) in (released or set()):
            continue
        if (seen := found.get(change.key)) is None:
            found[change.key] = change
            continue
        seen.number = seen.number or change.number
        seen.breaking = seen.breaking or change.breaking
        seen.beads += [b for b in change.beads if b not in seen.beads]
    order = {kind: index for index, kind in enumerate(KINDS)}
    return sorted(found.values(), key=lambda c: (not c.breaking, order.get(c.type, -1)))


def block(listed: list[Change]) -> str:
    """The body block: a leader line, then one list item per change; empty if nothing is listed."""
    if not listed:
        return ""
    return LEADER + "\n\n" + "\n".join(change.line() for change in listed) + "\n"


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
    args = parser.parse_args(argv)
    try:
        messages = git_messages(args.repo, args.base, args.head)
        released = released_titles(args.changelog.read_text(encoding="utf-8")) if args.changelog else None
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        print(getattr(exc, "stderr", "") or exc, file=sys.stderr)
        return 1
    sys.stdout.write(block(changes(messages, released)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
