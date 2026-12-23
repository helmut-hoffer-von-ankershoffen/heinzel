#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Write the digests of every published version of the agent skills into `_earlier_skills.py`.

`hz system agent install` replaces a skill folder without hz's mark only if it is a copy of a version hz published.
Run this after a change to `agent-skills/skills`: the version before the change becomes an earlier version.
"""

import hashlib
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILLS = "agent-skills/skills"
TARGET = ROOT / "src/heinzel/modules/system/agent/_earlier_skills.py"
IGNORED = {".heinzel-skill", ".DS_Store"}


def git(*args: str) -> bytes:
    """Run git in the checkout and return its output."""
    return subprocess.run(["git", "-C", str(ROOT), *args], check=True, capture_output=True, timeout=60).stdout  # noqa: S603, S607


def digest_of(files: dict[str, bytes]) -> str:
    """The digest of a skill folder: its relative paths and bytes (the same rule as `skill_digest` in hz)."""
    whole = hashlib.sha256()
    for name in sorted(files):
        whole.update(name.encode() + b"\0" + hashlib.sha256(files[name]).digest())
    return whole.hexdigest()


def at(commit: str) -> dict[str, dict[str, bytes]]:
    """The skill folders at a commit, by skill name."""
    skills: dict[str, dict[str, bytes]] = {}
    for line in git("ls-tree", "-r", "--name-only", commit, "--", SKILLS).decode().splitlines():
        skill, _, rest = line[len(SKILLS) + 1 :].partition("/")
        if rest and Path(rest).name not in IGNORED:
            skills.setdefault(skill, {})[rest] = git("show", f"{commit}:{line}")
    return skills


def main() -> None:
    """Collect the digests of the skills at every commit that touched them, and write the module."""
    found: dict[str, set[str]] = {}
    for commit in git("log", "--format=%H", "--", SKILLS).decode().split():
        for skill, files in at(commit).items():
            found.setdefault(skill, set()).add(digest_of(files))
    lines = [
        '"""Digests of the skill folders of every published hz version, made by scripts/skill_digests.py."""',
        "",
        "EARLIER: dict[str, frozenset[str]] = {",
    ]
    for skill in sorted(found):
        lines.append(f'    "{skill}": frozenset(')
        lines.append("        {")
        lines.extend(f'            "{d}",' for d in sorted(found[skill]))
        lines.extend(["        }", "    ),"])
    lines.extend(["}", ""])
    TARGET.write_text("\n".join(lines), encoding="utf-8")
    sys.stdout.write(f"{sum(map(len, found.values()))} digests of {len(found)} skills\n")


if __name__ == "__main__":
    main()
