import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

from heinzel.testing import process_hang, scaled
from tests._git import TEMPLATE

pytestmark = pytest.mark.unit

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "release_notes.py"
spec = importlib.util.spec_from_file_location("release_notes", SCRIPT)
assert spec
assert spec.loader
release_notes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_notes)

CHANGELOG = """# Changelog

Intro.

## [0.2.0](https://example.com/v0.2.0) - 2026-11-01

### ✨ Features

- New thing

## [0.1.0](https://example.com/v0.1.0) - 2026-10-23

### 🐛 Bug fixes

- Old fix
"""


def test_extracts_the_section_of_a_version():
    assert release_notes.section(CHANGELOG, "v0.2.0") == "### ✨ Features\n\n- New thing\n"
    assert release_notes.section(CHANGELOG, "0.1.0") == "### 🐛 Bug fixes\n\n- Old fix\n"


def test_unknown_versions_fail():
    with pytest.raises(ValueError, match=r"no section for v9\.9\.9"):
        release_notes.section(CHANGELOG, "v9.9.9")


def test_commits_of_the_tag_missing_from_the_section_are_listed():
    notes = release_notes.section(CHANGELOG, "v0.2.0") + "- Merged during review (#885)\n"
    subjects = [
        "fix: late change (#886)",
        "feat: Merged during review (#885)",
        "chore(release): v0.2.0",
        "docs: no number",
    ]
    text = release_notes.with_missing(notes, subjects)
    assert text.endswith("- fix: late change (#886)\n- docs: no number\n")
    assert "### Also in this release" in text
    assert text.count("#885") == 1


def test_notes_that_show_a_combine_are_refused():
    notes = "### 🐛 Bug fixes\n\n- **web:** Name the menu bar error (#1130, via #1132)\n"
    assert release_notes.refuse_combines(notes) == notes
    combined = notes + "- 0.9.78 combine of 1125, 1126 and 1131 ([#1132](u))\n"
    with pytest.raises(ValueError, match="combine instead of one entry per change"):
        release_notes.refuse_combines(combined)
    with pytest.raises(ValueError, match="combine"):
        release_notes.with_missing(notes, ["fix: 0.9.79 Combine of 1140 and 1141 (#1142)"])


def test_nothing_missing_leaves_the_notes_unchanged():
    notes = "- one (#1)\n"
    assert release_notes.with_missing(notes, ["feat: one (#1)"]) == notes


def test_every_commit_between_the_previous_tag_and_the_tag_is_listed(tmp_path, monkeypatch):
    import subprocess

    # A git hook sets GIT_DIR: the test repo must be its own.
    for name in [n for n in os.environ if n.startswith("GIT_") and n not in TEMPLATE]:
        monkeypatch.delenv(name)

    def git(*args):
        subprocess.run(
            [
                "git",
                "-c",
                "user.name=t",
                "-c",
                "user.email=t@example.com",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "tag.gpgsign=false",
                *args,
            ],
            cwd=tmp_path,
            check=True,
            capture_output=True,
            timeout=scaled(60),
        )

    git("init", "-q")
    for subject, tag in (
        ("feat: first (#1)", "v0.1.0"),
        ("fix: in the candidate (#886)", None),
        ("chore(release): v0.2.0", "v0.2.0"),
    ):
        git("commit", "-q", "--allow-empty", "-m", subject)
        if tag:
            git("tag", tag)
    monkeypatch.chdir(tmp_path)
    assert release_notes.tag_subjects("v0.2.0") == ["chore(release): v0.2.0", "fix: in the candidate (#886)"]
    git("tag", "v0.2.0-rc1", "HEAD~1")  # a prerelease tag between the releases is not the previous release
    git("tag", "moving", "HEAD~1")
    assert release_notes.tag_subjects("v0.2.0") == ["chore(release): v0.2.0", "fix: in the candidate (#886)"]
    assert release_notes.tag_subjects("v0.1.0") == []  # no earlier tag: nothing to add
    git("tag", "v0.2.0rc1", "HEAD~1")  # a candidate: the final's section spans it, so the net does too
    assert release_notes.tag_subjects("v0.2.0") == ["chore(release): v0.2.0", "fix: in the candidate (#886)"]
    assert release_notes.tag_subjects("v0.2.0rc1") == ["fix: in the candidate (#886)"]
    assert "- fix: in the candidate (#886)" in release_notes.with_missing(
        "- other\n", release_notes.tag_subjects("v0.2.0")
    )


def test_a_build_of_dev_is_no_previous_release(tmp_path, monkeypatch):
    """Builds are tagged on main itself, so they lie between two releases."""
    monkeypatch.chdir(tmp_path)

    def git(*arguments):
        names = ("-c", "user.name=F", "-c", "user.email=f@example.invalid", "-c", "tag.gpgSign=false")
        subprocess.run(["git", *names, "-c", "commit.gpgSign=false", *arguments], check=True, timeout=process_hang())

    git("init", "--quiet")
    for subject, tag in (("a", "v0.9.99"), ("fix: b (#2)", "v0.9.100.dev7"), ("chore(release): v0.9.100", "v0.9.100")):
        git("commit", "--quiet", "--allow-empty", "-m", subject)
        git("tag", tag)
    assert release_notes.tag_subjects("v0.9.100") == ["chore(release): v0.9.100", "fix: b (#2)"]


def test_a_heading_with_the_cut_time_still_yields_its_section():
    timed = CHANGELOG.replace("- 2026-11-01", "- 2026-11-01 07:41 UTC")
    assert release_notes.section(timed, "v0.2.0") == "### ✨ Features\n\n- New thing\n"
    assert release_notes.section(timed, "0.1.0") == "### 🐛 Bug fixes\n\n- Old fix\n"


HOME = "https://github.com/org/app"
CANDIDATES = f"""# Changelog

## [0.3.0]({HOME}/releases/tag/v0.3.0) - 2026-11-05

Final.

### ✨ Features

- One ([#1](u))
- Two ([#2](u), via [#9](u))

## [0.3.0rc10]({HOME}/releases/tag/v0.3.0rc10) - 2026-11-04

Faster.

### ✨ Features

- One, renamed in review ([#1](u))
- Two ([#2](u), via [#9](u))
  with a second line

### 🐛 Bug fixes

- Old fix ([#3](u))

## [0.3.0rc9]({HOME}/releases/tag/v0.3.0rc9) - 2026-11-03

### ✨ Features

- One ([#1](u))

### 🐛 Bug fixes

- Old fix ([#3](u))

## [0.3.0rc2]({HOME}/releases/tag/v0.3.0rc2) - 2026-11-02

### ✨ Features

- One ([#1](u))

## [0.2.0]({HOME}/releases/tag/v0.2.0) - 2026-11-01

- Two ([#2](u))
"""


def candidate_notes(version, changelog=CANDIDATES):
    return release_notes.since_previous_candidate(changelog, version, release_notes.section(changelog, version))


def test_a_candidate_lists_only_what_the_candidate_before_it_did_not_and_links_to_the_full_list():
    assert candidate_notes("v0.3.0rc10") == (
        "Faster.\n\n### ✨ Features\n\n- Two ([#2](u), via [#9](u))\n  with a second line\n\n### Full list\n\n"
        "These notes list what is new since v0.3.0rc9. Everything since the last final release is in "
        f"[CHANGELOG.md]({HOME}/blob/v0.3.0rc10/CHANGELOG.md).\n"
    )


def test_the_lists_of_earlier_versions_are_not_told_as_new():
    """The cut carries what is new in each earlier version, also sentences the earlier section did not have yet."""
    lists = """### What is new

- You see it at once.

Changes: aaaaaaa

#### 0.3.0rc9 2026-11-03

- An older sentence, written by hand later.

"""
    changelog = CANDIDATES.replace("Faster.\n\n", f"Faster.\n\n{lists}", 1)
    notes = candidate_notes("v0.3.0rc10", changelog)
    assert "- You see it at once." in notes
    assert "- Two ([#2](u)" in notes
    assert "older sentence" not in notes


@pytest.mark.parametrize("version", ["v0.3.0", "0.3.0rc2", "v0.2.0"])
def test_a_final_and_the_first_candidate_keep_the_complete_notes(version):
    assert candidate_notes(version) == release_notes.section(CANDIDATES, version)


def long_changelog(count):
    listed = "\n".join(
        f"- Change number {n} with some words about it ([#{1000 + n}](u))\n  and a second line" for n in range(count)
    )
    return f"## [0.3.0rc1]({HOME}/releases/tag/v0.3.0rc1) - x\n\nIntro.\n\n### ✨ Features\n\n{listed}\n\n" + CANDIDATES


@pytest.mark.parametrize("version", ["v0.3.0rc1", "v0.3.0rc3"])
def test_a_candidates_notes_stay_short_with_whole_entries_and_a_link_to_all(version):
    """v0.9.99rc21 to rc23 carried 28 KB each, on a page that installed versions read only up to 1,000,000 bytes."""
    changelog = long_changelog(300).replace("0.3.0rc1", version[1:])
    notes = candidate_notes(version, changelog)
    assert 3900 < len(notes.encode()) <= release_notes.CANDIDATE_BYTES
    kept = notes.count("- Change number")
    assert notes.count("  and a second line\n") == kept
    since = "v0.3.0rc2" if version == "v0.3.0rc3" else "the last final release"
    assert f"These notes list {kept} of 300 changes since {since}. Everything since the last final" in notes
    assert f"[CHANGELOG.md]({HOME}/blob/{version}/CHANGELOG.md)" in notes
    assert notes.startswith("Intro.\n\n### ✨ Features\n\n- Change number 0 ")


def test_a_final_keeps_its_long_notes():
    changelog = long_changelog(300).replace("0.3.0rc1", "0.4.0")
    assert candidate_notes("v0.4.0", changelog) == release_notes.section(changelog, "v0.4.0")


def test_a_candidate_with_nothing_new_still_has_notes():
    same = CANDIDATES.replace("- One ([#1](u))\n\n## [0.2.0]", "- One ([#1](u))\n- Old fix ([#3](u))\n\n## [0.2.0]")
    notes = candidate_notes("v0.3.0rc9", same)
    assert notes.startswith("### Full list\n\nNothing else is new since v0.3.0rc2.")


def test_a_candidate_lists_the_revert_of_a_change_from_the_candidate_before_it():
    reverted = CANDIDATES.replace("- Two ([#2](u), via [#9](u))", "- Take back one ([#1](u)) ([#11](u))")
    notes = candidate_notes("v0.3.0rc10", reverted)
    assert "- Take back one ([#1](u)) ([#11](u))" in notes
    assert "renamed in review" not in notes


def test_the_printed_candidate_notes_keep_a_commit_the_changelog_lacks(tmp_path, monkeypatch, capsys):
    path = tmp_path / "CHANGELOG.md"
    path.write_text(CANDIDATES, encoding="utf-8")
    monkeypatch.setattr(release_notes, "tag_subjects", lambda _tag: ["fix: late (#7)", "feat: two (#2)"])
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("sys.argv", ["release_notes.py", "v0.3.0rc10"])
    assert release_notes.main() == 0
    printed = capsys.readouterr().out
    assert "### Also in this release\n\n- fix: late (#7)\n" in printed
    assert "Old fix" not in printed
