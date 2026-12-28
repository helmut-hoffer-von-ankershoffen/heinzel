"""What is new for a person: plain sentences out of the changelog, for the installed version and the ones before it."""

import re

import pytest

from heinzel.modules.system._plain_notes import EARLIER, leads_to, notes_of, plain_notes, sentences
from heinzel.modules.system._plain_words import LONGEST, MOST, problem

pytestmark = pytest.mark.unit

PULL = "https://github.com/o/r/pull/"


def entry(title: str, number: int, scope: str | None = "web", via: int | None = None) -> str:
    """One line of a section, as git-cliff and `changelog_combines.py` write it."""
    carried = f", via [#{via}]({PULL}{via})" if via else ""
    place = f"**{scope}:** " if scope else ""
    commit = f"{via or number:07x}"  # what lands together shares its commit
    return (
        f"- {place}{title} ([#{number}]({PULL}{number}){carried}) ([{commit}](https://github.com/o/r/commit/{commit}))"
    )


def told(notes) -> tuple[str, list[str], list[str]]:
    """A version with its sentences and the titles of its changes."""
    return notes.version, notes.sentences, [change.title for change in notes.changes]


def release(version: str, text: str, day: str = "2026-12-25") -> str:
    """One release's section with its heading."""
    return f"## [{version}](https://github.com/o/r/releases/tag/v{version}) - {day} 12:00 UTC\n\n{text}\n\n"


CUT = "Release candidate 0.9.99rc3, cut from main at 1c0a1d107."


def test_the_titles_a_person_understands_stand_in_for_a_missing_list():
    section = "\n".join(
        [
            CUT,
            "",
            "### ✨ Features",
            "",
            entry("A Heinzel reads your data after you pressed yes", 1, "heinzel", via=9),
            entry("Cut RCs on release branches (dry run)", 2, "release"),
            entry("Point at anything in hz and ask for a change", 3),
            "",
            "### 🐛 Bug fixes",
            "",
            entry("Hz stays quick with many pages", 4, None),
            entry("Two Mac tests hold on a crowded Mac", 5, None),
            "",
            "### 📚 Documentation",
            "",
            entry("Say how the updater works", 6, None),
            "",
            "### 🧪 Testing",
            "",
            entry("A test waits for the app", 7),
        ]
    )
    assert sentences(section) == [
        "Point at anything in hz and ask for a change.",
        "A Heinzel reads your data after you pressed yes.",
        "hz stays quick with many pages.",
    ]


def test_at_most_eight_lines_with_room_for_what_works_again():
    new = "\n".join(entry(f"New thing number {n} for you", n) for n in range(1, 13))
    fixed = "\n".join(entry(f"Old thing number {n} works again", n) for n in range(20, 32))
    found = sentences(f"{CUT}\n\n### ✨ Features\n\n{new}\n\n### 🐛 Bug fixes\n\n{fixed}")
    assert len(found) == MOST
    assert found[0] == "New thing number 12 for you."
    assert found[-3:] == [f"Old thing number {n} works again." for n in (31, 30, 29)]


def test_a_maintainers_introduction_counts_before_the_titles_and_loses_what_is_for_programmers():
    text = (
        "Chat no longer jumps under another tab. Faster CI: the coverage job runs in three parts.\n\n"
        "### ✨ Features\n\n" + entry("Something else entirely new", 1)
    )
    assert sentences(text) == ["Chat no longer jumps under another tab."]


@pytest.mark.parametrize(
    "intro",
    ["The player hides; Stop the button spinning; and 9 more.", "The player hides; Stop the button spinning."],
)
def test_an_introduction_made_of_titles_is_none(intro):
    listed = "\n".join([entry("The player hides", 1), entry("Stop the button spinning", 2)])
    assert sentences(f"{intro}\n\n### 🐛 Bug fixes\n\n{listed}") == ["Stop the button spinning.", "The player hides."]


def test_a_candidate_names_only_what_the_one_before_it_did_not_have():
    old = entry("The first thing you can do", 1)
    new = entry("The second thing you can do", 2)
    changelog = "# Changelog\n\n" + release("0.9.99rc3", f"{CUT}\n\n### ✨ Features\n\n{old}\n{new}")
    changelog += release("0.9.99rc2", f"{CUT}\n\n### ✨ Features\n\n{old}", "2026-12-24")
    found = plain_notes(changelog, "0.9.99rc3")
    # Without a sentence of its own, a title stands with the changes, once.
    assert [told(notes) for notes in found] == [
        ("0.9.99rc3", [], ["The second thing you can do"]),
        ("0.9.99rc2", [], ["The first thing you can do"]),
    ]
    assert str(found[1].day) == "2026-12-24"


def test_the_list_the_cut_wrote_counts_alone_and_brings_the_versions_before_it():
    text = (
        f"{CUT}\n\n### What is new\n\n- You can ask for a change.\n\n"
        "#### 0.9.99rc2 - 2026-12-24\n\n- The clock is back.\n\n"
        "#### 0.9.98rc1\n\n- Of another number.\n\n### ✨ Features\n\n" + entry("A title of a change", 1)
    )
    changelog = release("0.9.99rc3", text) + release("0.9.98", "It counts too.", "2026-12-16")
    assert [(notes.version, notes.sentences) for notes in plain_notes(changelog, "0.9.99rc3")] == [
        ("0.9.99rc3", ["You can ask for a change."]),
        ("0.9.99rc2", ["The clock is back."]),
        ("0.9.98", ["It counts too."]),
    ]


def test_each_version_has_the_changes_whose_commits_the_cut_named_for_it():
    """What the owner missed: 0.9.99rc90 said "Small repairs", though its changelog had an entry."""
    text = (
        f"{CUT}\n\n### What is new\n\nChanges: 0000005\n\n"
        "#### 0.9.99rc2 - 2026-12-24\n\n- The clock is back.\n\nChanges: 0000009, 0000003\n\n"
        "#### 0.9.99rc1 - 2026-12-23\n\nSmall repairs, nothing you need to know.\n\n### ✨ Features\n\n"
        + "\n".join([entry("The `clock` is a **big** one", 1, "clock", via=9), entry("One more thing", 3, None)])
        + "\n\n### 🐛 Bug fixes\n\n"
        + "\n".join([entry("Replies that were lost", 5, "chat"), entry("The second hand moves", 2, "clock", via=9)])
    )
    found = plain_notes(release("0.9.99rc3", text), "0.9.99rc3")
    assert [told(notes) for notes in found] == [
        ("0.9.99rc3", [], ["Replies that were lost"]),
        ("0.9.99rc2", ["The clock is back."], ["The clock is a big one", "One more thing", "The second hand moves"]),
        ("0.9.99rc1", [], []),
    ]
    assert found[0].changes[0].model_dump() == {
        "kind": "Bug fixes",
        "place": "chat",
        "title": "Replies that were lost",
        "number": 5,
        "url": f"{PULL}5",
    }


def test_changes_of_every_kind_are_there_with_the_link_of_their_own_pull_request_only():
    revert = f"- Bump it ([#7]({PULL}7)) ([#8]({PULL}8)) ([0000008](https://github.com/o/r/commit/0000008))"
    joined = f"- 2 changes to build (via [#9]({PULL}9)) ([0000009](https://github.com/o/r/commit/0000009))"
    odd = "- Look here ([#6](https://github.com.evil.example/o/r/pull/6)) ([0000006](https://github.com/o/r/commit/0000006))"
    text = f"### ⏪ Reverts\n\n{revert}\n\n### 🏗️ Build and CI\n\n{joined}\n{odd}"
    found = notes_of("0.9.99rc3", None, text).changes
    assert [(change.kind, change.number, change.url) for change in found] == [
        ("Reverts", 8, f"{PULL}8"),
        ("Build and CI", 9, f"{PULL}9"),
        ("Build and CI", 6, None),
    ]


def test_a_list_without_a_line_says_nothing_instead_of_the_titles():
    text = f"{CUT}\n\n### What is new\n\nNothing for a person.\n\n### ✨ Features\n\n" + entry("Never shown at all", 1)
    assert sentences(text) == []


def test_every_version_is_there_with_its_changes_also_without_a_sentence():
    changelog = release("0.9.98", "### 🧪 Testing\n\n" + entry("A test waits", 1))
    changelog += release("0.9.97", "### 🧪 Testing\n\n" + entry("Another test waits", 2))
    changelog += release("0.9.96", "The clock is back.")
    found = plain_notes(changelog, "0.9.98")
    assert [told(notes) for notes in found] == [
        ("0.9.98", [], ["A test waits"]),
        ("0.9.97", [], ["Another test waits"]),
        ("0.9.96", ["The clock is back."], []),
    ]
    assert [told(notes) for notes in plain_notes("", "0.9.98")] == [("0.9.98", [], [])]


def test_whoever_has_a_final_version_hears_nothing_of_test_versions_or_newer_ones():
    changelog = "".join(
        release(version, f"Something about {version.replace('.', '-')} for you.")
        for version in ("0.9.101", "0.9.100", "0.9.100rc2", "0.9.99rc9", "0.9.99")
    )
    assert [notes.version for notes in plain_notes(changelog, "0.9.100")] == ["0.9.100", "0.9.99"]
    assert [notes.version for notes in plain_notes(changelog, "0.9.100rc2")] == ["0.9.100rc2", "0.9.99"]


def test_a_test_version_has_all_of_its_own_number_before_it_and_then_a_few_others():
    others = "".join(release(f"0.9.{n}", f"Something about number {n} for you.") for n in range(60, 20, -1))
    assert len(plain_notes(others, "0.9.60")) == 1 + EARLIER
    line = "".join(release(f"0.9.61rc{n}", f"Something about number {n} for you.") for n in range(40, 0, -1))
    found = [notes.version for notes in plain_notes(line + others, "0.9.61rc40")]
    assert found[:40] == [f"0.9.61rc{n}" for n in range(40, 0, -1)]
    assert found[40:] == [f"0.9.{n}" for n in range(60, 60 - EARLIER, -1)]


@pytest.mark.parametrize(
    ("version", "found"),
    [("0.9.99rc75", ("0.9.99", 75)), ("0.9.99", None), ("0.9.100.dev31", None), ("nonsense", None)],
)
def test_a_test_version_names_the_version_it_leads_to(version, found):
    assert leads_to(version) == found


@pytest.mark.parametrize(
    ("line", "why"),
    [
        ("On a phone every page now has the full width.", None),
        ("Too short.", "characters"),
        ("x" * LONGEST + ".", "characters"),
        ("It has no full stop at its end", "end"),
        ("The setting `suggest.tracker` names the tracker.", "'`'"),
        ("ADR 0193 lets a Heinzel read your data.", "'ADR'"),
        ("The mutation marker is archived now.", "'mutation'"),
        ("This text runs \u202ebackwards for whoever reads it.", "nobody sees"),
    ],
)
def test_a_sentence_for_a_person_is_short_whole_and_free_of_hzs_inside(line, why):
    found = problem(line)
    assert (found is None) if why is None else (found is not None and why in found)


def test_real_notes_never_show_code_or_numbers_of_pull_requests():
    """The published file itself: whatever it says, no line on the first screen is one for programmers."""
    from heinzel.modules.system.changelog import _read_changelog

    lines = [
        line
        for v in ("0.9.99rc29", "0.9.98")
        for notes in plain_notes(_read_changelog(), v)
        for line in notes.sentences
    ]
    assert len(lines) > MOST
    assert not [line for line in lines if re.search(r"`|\x23\d|https?:|\bCI\b|\bADR\b", line)]
