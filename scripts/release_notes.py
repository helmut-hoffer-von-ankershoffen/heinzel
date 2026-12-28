# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Print one release's section of CHANGELOG.md, for the GitHub release notes.

The notes come from the changelog as merged in the release pull request, so edits made during review are published.
Changes that merged after the changelog was written (during the candidate) are in the tag but not in that section, so
every commit between the previous tag and this tag that the section does not mention is listed under "Also in this
release". The tag is the truth, not the release pull request's view.

Notes that show a combine ("fix: 0.9.78 combine of 1125, ...") instead of one entry per change are refused (exit 1):
`scripts/changelog_combines.py` lists the members, so such a line means it did not run or a combine merged late.

A release candidate's section in CHANGELOG.md holds everything since the last final. Its notes list only the entries the
candidate before it did not have, in at most CANDIDATE_BYTES, and link to that full list; a final's notes are complete.

Usage: uv run --script scripts/release_notes.py v1.2.3
"""

import re
import subprocess
import sys
from pathlib import Path


def section(changelog: str, version: str) -> str:
    """The body of `## [version]` up to the next release heading.

    Raises:
        ValueError: If the changelog has no section for `version`.
    """
    number = re.escape(version.removeprefix("v"))
    match = re.search(rf"^## \[{number}\].*?$(.*?)(?=^## \[|\Z)", changelog, flags=re.MULTILINE | re.DOTALL)
    if match is None:
        msg = f"CHANGELOG.md has no section for {version}"
        raise ValueError(msg)
    return match.group(1).strip() + "\n"


def missing(notes: str, subjects: list[str]) -> list[str]:
    """The commit subjects the notes do not mention, by pull request number `(#N)` or else by the subject text."""
    out = []
    for subject in subjects:
        if subject.startswith("chore(release)"):
            continue
        pulls = re.findall(r"\(#(\d+)\)\s*$", subject)
        seen = bool(pulls) and re.search(rf"#{pulls[0]}\b", notes) is not None
        if not seen and subject not in notes:
            out.append(subject)
    return out


def tag_subjects(tag: str) -> list[str]:
    """Subjects of every commit in `previous tag..tag`, newest first; the previous is the nearest earlier tag.

    A final's previous tag is the previous final, as in its changelog section (git-cliff skips candidate tags).
    """
    skipped = ["--exclude", "*.dev*", *([] if "rc" in tag else ["--exclude", "*rc*"])]  # builds of Dev lie on main
    previous = subprocess.run(  # noqa: S603 - fixed git argv, the tag comes from the workflow's own ref
        ["git", "describe", "--tags", "--abbrev=0", "--match", "v[0-9]*", "--exclude", "*-*", *skipped, f"{tag}^"],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    if previous.returncode != 0:
        return []
    log = subprocess.run(  # noqa: S603
        ["git", "log", "--format=%s", f"{previous.stdout.strip()}..{tag}"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    return [line for line in log.stdout.splitlines() if line.strip()]


def with_missing(notes: str, subjects: list[str]) -> str:
    """The notes plus a list of the commits of the tag they do not mention (unchanged when none).

    Raises:
        ValueError: If a line shows a combine instead of its members (see `refuse_combines`).
    """
    extra = missing(notes, subjects)
    if not extra:
        return refuse_combines(notes)
    return refuse_combines(notes + "\n### Also in this release\n\n" + "".join(f"- {subject}\n" for subject in extra))


CANDIDATE = re.compile(r"v?(\d+\.\d+\.\d+)rc(\d+)")
CANDIDATE_BYTES = 4096  # installed versions read 30 releases with all their notes in one answer (release_page.py)


def previous_candidate(changelog: str, version: str) -> str | None:
    """The nearest earlier candidate of the same final with a changelog section; None for a final or the first."""
    match = CANDIDATE.fullmatch(version)
    if match is None:
        return None
    numbers = re.findall(rf"^## \[{re.escape(match[1])}rc(\d+)\]", changelog, flags=re.MULTILINE)
    earlier = [int(number) for number in numbers if int(number) < int(match[2])]
    return f"{match[1]}rc{max(earlier)}" if earlier else None


def with_previous_candidate(changelog: str, version: str) -> str:
    """`changelog` plus the section of the candidate tagged before `version`, read from that tag when it is not here.

    A candidate's section is in the stamp on its own release branch, never on main, so the next one's tree lacks it.

    Raises:
        ValueError: If the earlier tag's changelog has no section for it.
    """
    match = CANDIDATE.fullmatch(version)
    if match is None:
        return changelog
    tags = subprocess.run(  # noqa: S603 - fixed git argv, the version matched CANDIDATE
        ["git", "tag", "--list", f"v{match[1]}rc*"],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    ).stdout.split()
    numbers = [int(found[2]) for tag in tags if (found := CANDIDATE.fullmatch(tag))]
    earlier = [number for number in numbers if number < int(match[2])]
    if not earlier:
        return changelog
    previous = f"{match[1]}rc{max(earlier)}"
    if re.search(rf"^## \[{re.escape(previous)}\]", changelog, flags=re.MULTILINE):
        return changelog
    tagged = subprocess.run(  # noqa: S603
        ["git", "show", f"v{previous}:CHANGELOG.md"],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout
    return f"{changelog.rstrip()}\n\n## [{previous}]\n\n{section(tagged, previous)}"


def entry_key(entry: str) -> str:
    """What makes an entry the same in two sections: its own pull request, the last it names, or else its text.

    A revert names the pull request it takes back first and its own last.
    """
    pulls: list[str] = re.findall(r"\(\[?#(\d+)\b", entry)
    return f"#{pulls[-1]}" if pulls else entry.strip()


def entries(notes: str) -> list[tuple[str, str]]:
    """Each top-level list entry of the notes with its heading; indented lines below an entry belong to it.

    The lists of earlier versions under "What is new" (`#### X.Y.ZrcN`) are not new in this one and are left out.
    """
    found: list[tuple[str, str]] = []
    heading, earlier = "", False
    for line in notes.splitlines():
        if line.startswith("### "):
            heading, earlier = line, False
        elif earlier or line.startswith("#### "):
            earlier = True
        elif line.startswith("- "):
            found.append((heading, line))
        elif found and line.startswith("  "):
            found[-1] = (found[-1][0], f"{found[-1][1]}\n{line}")
    return found


def since_previous_candidate(changelog: str, version: str, notes: str) -> str:
    """A candidate's `notes` with only what the candidate before it did not list, and a link to the full list.

    Unchanged for a final, and for the first candidate while its notes are short. What does not fit in CANDIDATE_BYTES
    is left out from the end, whole entries only. The link stands under a heading of its own: the text before the first
    heading is the introduction, which a recut of the candidate takes over.
    """
    previous = previous_candidate(changelog, version)
    if previous is None and (CANDIDATE.fullmatch(version) is None or len(notes.encode()) <= CANDIDATE_BYTES):
        return notes
    known = {entry_key(entry) for _, entry in entries(section(changelog, previous))} if previous else set[str]()
    new = [(heading, entry) for heading, entry in entries(notes) if entry_key(entry) not in known]
    intro = re.split(r"^(?:### |- )", notes, maxsplit=1, flags=re.MULTILINE)[0].strip()
    tag = f"v{version.removeprefix('v')}"
    home = re.search(rf"^## \[{re.escape(tag[1:])}\]\((\S+)/releases/tag/", changelog, flags=re.MULTILINE)
    full = f"[CHANGELOG.md]({home[1]}/blob/{tag}/CHANGELOG.md)" if home else "CHANGELOG.md"
    since = f"since v{previous}" if previous else "since the last final release"
    short = ""
    for count in range(len(new), -1, -1):
        groups: dict[str, list[str]] = {}
        for heading, entry in new[:count]:
            groups.setdefault(heading, []).append(entry)
        parts = [intro] if intro else []
        for heading, listed in groups.items():
            parts += [heading, "\n".join(listed)] if heading else ["\n".join(listed)]
        if count < len(new):
            what = f"These notes list {count} of {len(new)} changes"
        else:
            what = "These notes list what is new" if new else "Nothing else is new"
        parts += ["### Full list", f"{what} {since}. Everything since the last final release is in {full}."]
        short = "\n\n".join(parts) + "\n"
        if len(short.encode()) <= CANDIDATE_BYTES:
            break
    return short


COMBINE = re.compile(r"\bcombine of\b", re.IGNORECASE)


def refuse_combines(notes: str) -> str:
    """`notes` unchanged, if no line shows a combine instead of its members.

    Raises:
        ValueError: If a line says "combine of".
    """
    if combined := [line for line in notes.splitlines() if COMBINE.search(line)]:
        msg = f"the release notes show a combine instead of one entry per change: {combined[0]}"
        raise ValueError(msg)
    return notes


def main() -> int:
    """Print the section, or explain why it is missing."""
    version = sys.argv[1]
    try:
        changelog = Path("CHANGELOG.md").read_text(encoding="utf-8")
        notes = with_missing(section(changelog, version), tag_subjects(version))
        print(since_previous_candidate(with_previous_candidate(changelog, version), version, notes), end="")
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
