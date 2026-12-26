import importlib.util
import os
import shutil
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

from heinzel.testing import scaled
from tests._git import TEMPLATE

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


combines = _load("changelog_combines")

URL = "https://github.com/o/r"
SHA = "f31a181b450d517b41f9028b494981a39991f5e9"
OTHER = "8c618334fdd7a3ceef087fa29ec312cf6e57ba55"
# A combine body as merged: hand-written prose, wrapped member lines, a summary line and hz-combine's metadata.
BODY = """feat(web): combine of 3 web changes (#679)

Combine of 3 web member PRs, one squash commit per member.

Combines #659 feat(web): links standard, no text links in chrome
Combines #673 fix(web): name plugin settings pages properly, sort the
sidebar
Combines #668 feat(web)!: bring back Today widgets you hid

Combines #659 / #673 / #668

<!-- hz-combine area=web members=659:abc,673:def,668:123 -->
"""
SECTION = f"""# Changelog

## [0.9.33]({URL}/releases/tag/v0.9.33) - 2026-11-08

Combine of 3 web changes.

### ✨ Features

- **web:** Combine of 3 web changes ([#679]({URL}/pull/679)) ([f31a181]({URL}/commit/{SHA}))
- **chat:** Search conversations ([#645]({URL}/pull/645)) ([8c61833]({URL}/commit/{OTHER}))

## [0.9.32]({URL}/releases/tag/v0.9.32) - 2026-11-07

Combine of 2 older changes.

### ✨ Features

- **web:** Combine of 2 older changes ([#600]({URL}/pull/600)) ([f31a181]({URL}/commit/{SHA}))
"""


def test_members_join_wrapped_lines_and_skip_lines_without_a_type():
    assert combines.members(BODY) == [
        combines.Member(659, "feat", "web", breaking=False, title="links standard, no text links in chrome"),
        combines.Member(
            673, "fix", "web", breaking=False, title="name plugin settings pages properly, sort the sidebar"
        ),
        combines.Member(668, "feat", "web", breaking=True, title="bring back Today widgets you hid"),
    ]


def test_a_combine_entry_becomes_one_entry_per_member_under_its_own_type():
    bodies = {SHA: BODY, OTHER: "feat(chat): search conversations (#645)\n"}
    out = combines.expand(SECTION, "v0.9.33", bodies.__getitem__)
    released, older = out.split("## [0.9.32]")
    assert "Combine of" not in released
    assert released.index("### 💥 Breaking changes") < released.index("### ✨ Features")
    assert released.index("### ✨ Features") < released.index("### 🐛 Bug fixes")
    links = f"([#659]({URL}/pull/659), via [#679]({URL}/pull/679)) ([f31a181]({URL}/commit/{SHA}))"
    assert f"- **web:** Links standard, no text links in chrome {links}" in released
    assert "- **web:** Name plugin settings pages properly, sort the sidebar ([#673]" in released
    assert "- **web:** Bring back Today widgets you hid ([#668]" in released
    assert f"- **chat:** Search conversations ([#645]({URL}/pull/645))" in released
    assert "\nLinks standard, no text links in chrome; bring back Today widgets you hid; name plugin" in released
    assert older == SECTION.split("## [0.9.32]")[1], "other releases stay byte for byte"


def test_the_intro_takes_turns_between_combines_and_counts_the_rest():
    first = [
        combines.Member(1, "fix", None, breaking=False, title="a fix"),
        combines.Member(2, "feat", None, breaking=False, title="one"),
    ]
    second = [
        combines.Member(3, "feat", None, breaking=False, title="two"),
        combines.Member(4, "feat", None, breaking=False, title="three"),
    ]
    third = [
        combines.Member(5, "docs", None, breaking=False, title="d"),
        combines.Member(6, "feat", None, breaking=False, title="four"),
    ]
    assert combines.intro([first, second, third]) == "Two; one; three; four; and 2 more."


def test_a_written_intro_is_kept_and_a_section_without_combines_is_untouched():
    written = SECTION.replace("Combine of 3 web changes.", "Clearer links.")
    out = combines.expand(written, "0.9.33", {SHA: BODY, OTHER: "feat(chat): x\n"}.__getitem__)
    assert "\nClearer links.\n" in out
    plain = SECTION.replace(SHA, OTHER).replace("Combine of 3 web changes", "Search history")
    assert combines.expand(plain, "0.9.33", lambda _: "feat(chat): search conversations\n") == plain
    shown = SECTION.replace(SHA, OTHER)
    with pytest.raises(ValueError, match="still show a combine"):
        combines.expand(shown, "0.9.33", lambda _: "feat(chat): search conversations\n")
    with pytest.raises(ValueError, match=r"no section for 1\.0\.0"):
        combines.expand(SECTION, "1.0.0", lambda _: "")


INTEGRATION = """feat: integrate Heinzel 0.9.59 (#997)

Find and switch workspaces from one list.

Integrated changes:

- Integrates feat: select and recover workspaces across Apple and
Electron clients [bead otcz4]
- Integrates fix(web): keep explicitly closed browser tabs closed (#1003)
- Integrates perf(ci): reuse identical selector inputs
- Integrates refactor!: drop the old session store
"""
INTEGRATED_SECTION = f"""## [0.9.59]({URL}/releases/tag/v0.9.59) - 2026-11-29

Find and switch workspaces from one list.

### ✨ Features

- Integrate Heinzel 0.9.59 ([#997]({URL}/pull/997)) ([f31a181]({URL}/commit/{SHA}))
"""


def test_integration_members_join_wrapped_lines_drop_bead_refs_and_keep_their_own_number():
    assert combines.members(INTEGRATION) == [
        combines.Member(
            None, "feat", None, breaking=False, title="select and recover workspaces across Apple and Electron clients"
        ),
        combines.Member(1003, "fix", "web", breaking=False, title="keep explicitly closed browser tabs closed"),
        combines.Member(None, "perf", "ci", breaking=False, title="reuse identical selector inputs"),
        combines.Member(None, "refactor", None, breaking=True, title="drop the old session store"),
    ]


def test_an_integration_entry_becomes_one_entry_per_change_and_keeps_the_written_intro():
    out = combines.expand(INTEGRATED_SECTION, "0.9.59", {SHA: INTEGRATION}.__getitem__)
    commit = f"([f31a181]({URL}/commit/{SHA}))"
    via = f"via [#997]({URL}/pull/997)"
    assert "Integrate Heinzel" not in out
    assert "\nFind and switch workspaces from one list.\n" in out
    assert f"- Select and recover workspaces across Apple and Electron clients ({via}) {commit}" in out
    assert f"- **web:** Keep explicitly closed browser tabs closed ([#1003]({URL}/pull/1003), {via}) {commit}" in out
    assert "bead" not in out
    order = ["### 💥 Breaking changes", "### ✨ Features", "### 🐛 Bug fixes", "### ⚡ Performance"]
    assert [out.index(heading) for heading in order] == sorted(out.index(heading) for heading in order)


def test_a_body_file_corrects_a_published_integration_entry(tmp_path):
    body = tmp_path / "997.md"
    body.write_text(INTEGRATION, encoding="utf-8")
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text(INTEGRATED_SECTION, encoding="utf-8")

    def no_git(sha: str) -> str:
        raise AssertionError(sha)

    assert combines.with_bodies([f"{SHA[:9]}={body}"], no_git)(SHA) == INTEGRATION
    assert combines.with_bodies([f"{SHA[:9]}={body}"], lambda _: "x")(OTHER) == "x"
    with pytest.raises(ValueError, match="SHA=FILE"):
        combines.with_bodies(["not-a-sha"], no_git)
    assert combines.main([str(changelog), "--version", "0.9.59", "--body", f"{SHA[:9]}={body}"]) == 0
    assert "- **web:** Keep explicitly closed browser tabs closed ([#1003](" in changelog.read_text(encoding="utf-8")
    assert combines.main([str(changelog), "--version", "0.9.59", "--body", "bad"]) == 1


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_the_script_reads_commit_bodies_from_the_repository(tmp_path, monkeypatch):
    # A git hook exports GIT_DIR and friends; they would point git at the repository the hook runs in.
    for name in [n for n in os.environ if n.startswith("GIT_") and n not in TEMPLATE]:
        monkeypatch.delenv(name)
    for name, value in {"GIT_AUTHOR_NAME": "a", "GIT_AUTHOR_EMAIL": "a@b", "GIT_COMMITTER_NAME": "a"}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "a@b")

    def git(*args: str) -> str:
        done = subprocess.run(
            ["git", "-C", str(tmp_path), *args], check=True, capture_output=True, text=True, timeout=scaled(30)
        )
        return done.stdout.strip()

    git("init", "-q")
    git("commit", "-q", "--allow-empty", "-m", BODY)
    sha = git("rev-parse", "HEAD")
    changelog = tmp_path / "CHANGELOG.md"
    entry = f"- **web:** Combine of 3 web changes ([#679]({URL}/pull/679)) ([{sha[:7]}]({URL}/commit/{sha}))"
    changelog.write_text(f"## [0.9.33]({URL}) - 2026-11-08\n\nCombine of 3.\n\n### ✨ Features\n\n{entry}\n")
    monkeypatch.setattr(combines, "gh_pull", lambda: lambda _repository, _number: ("", ""))
    assert combines.main([str(changelog), "--version", "0.9.33", "--repo", str(tmp_path)]) == 0
    text = changelog.read_text()
    assert "- **web:** Links standard, no text links in chrome ([#659](" in text
    assert "Combine of" not in text


# A combine as merged in 0.9.78: the title lists the members, the body a hand-written "Members:" block (wrapped, with
# a nested combine) and other bullets that name members too. No `Combines #N` lines: the titles come from the PRs.
NESTED_SHA = "76a53758426ff7c6408246e2482d7a9cf5f2fc50"
NESTED = """fix: 0.9.78 combine of 1125, 1126 and 1131 (#1132)

One combine of the Core 0.9.78 PRs, so main moves once.

Members:
- #1125 combine of #1117 (load the daemon on install, restart and
update; bead 7evts), #1118 (widgets show whole names)
- #1126 cover the empty calendar state
- #1131 on extend, tell the next meeting on Slack (bead
tujwn)

Conflicts resolved:
- #1999 vs #1125: not a member, only a conflict note.
"""
NESTED_SECTION = f"""## [0.9.78]({URL}/releases/tag/v0.9.78) - 2026-12-09

### 🐛 Bug fixes

- 0.9.78 combine of 1125, 1126 and 1131 ([#1132]({URL}/pull/1132)) ([76a5375]({URL}/commit/{NESTED_SHA}))
- **ci:** Let e2e steps outlast the budget ([#1134]({URL}/pull/1134)) ([09f4776]({URL}/commit/{OTHER}))
"""
PULLS = {
    1125: ("fix: 0.9.78 combine of 1117, 1118 and 1126", "Merges the members' heads.\n"),
    1117: ("fix(system): load the daemon on install, restart and update", ""),
    1118: ("feat(web): widgets show whole names and open their detail page", ""),
    1126: ("test: cover the empty calendar state", ""),
    1131: ("feat(org): on extend, tell the next meeting on Slack and move own ones", ""),
}


def _pulls(table: dict[int, tuple[str, str]]):
    asked: list[int] = []

    def pull(repository: str, number: int) -> tuple[str, str]:
        assert repository == URL
        asked.append(number)
        return table[number]

    return pull, asked


def test_a_nested_combine_without_member_lines_lists_each_member_once_by_its_own_title():
    bodies = {NESTED_SHA: NESTED, OTHER: "fix(ci): let e2e steps outlast the budget (#1134)\n"}
    pull, asked = _pulls(PULLS)
    out = combines.expand(NESTED_SECTION, "0.9.78", bodies.__getitem__, pull)
    assert "combine of" not in out.lower()
    assert 1999 not in asked, "a conflict note is no member"
    features, fixes, testing = (out.split(f"### {name}")[1].split("###")[0] for name in ("✨", "🐛", "🧪"))
    commit = f"([76a5375]({URL}/commit/{NESTED_SHA}))"
    via = f"via [#1125]({URL}/pull/1125), [#1132]({URL}/pull/1132)"
    assert (
        f"- **web:** Widgets show whole names and open their detail page ([#1118]({URL}/pull/1118), {via}) {commit}"
        in features
    )
    assert (
        f"- **org:** On extend, tell the next meeting on Slack and move own ones ([#1131]({URL}/pull/1131), "
        f"via [#1132]({URL}/pull/1132)) {commit}" in features
    )
    assert (
        f"- **system:** Load the daemon on install, restart and update ([#1117]({URL}/pull/1117), {via}) {commit}"
        in fixes
    )
    assert "- **ci:** Let e2e steps outlast the budget ([#1134]" in fixes
    assert "- Cover the empty calendar state ([#1126]" in testing
    for number in (1117, 1118, 1126, 1131, 1134):
        assert out.count(f"([#{number}]") == 1, f"#{number} is listed once, though #1132 and #1125 both name #1126"
    for combine in (1125, 1132):
        assert f"([#{combine}]" not in out, "a combine is never an entry of its own"
    assert out.index("### ✨ Features") < out.index("### 🐛 Bug fixes") < out.index("### 🧪 Testing")
    assert out.startswith(NESTED_SECTION.split("\n", 1)[0] + "\n\nWidgets show whole names"), (
        "the intro names the changes"
    )


def test_expanding_twice_changes_nothing():
    bodies = {NESTED_SHA: NESTED, OTHER: "fix(ci): let e2e steps outlast the budget (#1134)\n"}
    once = combines.expand(NESTED_SECTION, "0.9.78", bodies.__getitem__, _pulls(PULLS)[0])
    assert combines.expand(once, "0.9.78", bodies.__getitem__, _pulls({})[0]) == once
    integrated = combines.expand(INTEGRATED_SECTION, "0.9.59", {SHA: INTEGRATION}.__getitem__)
    assert combines.expand(integrated, "0.9.59", {SHA: INTEGRATION}.__getitem__) == integrated


def test_a_member_already_listed_on_its_own_is_not_repeated():
    section = NESTED_SECTION.replace(
        f"- **ci:** Let e2e steps outlast the budget ([#1134]({URL}/pull/1134))",
        f"- **org:** Extend tells Slack ([#1131]({URL}/pull/1131))",
    )
    bodies = {NESTED_SHA: NESTED, OTHER: "feat(org): extend tells Slack (#1131)\n"}
    out = combines.expand(section, "0.9.78", bodies.__getitem__, _pulls(PULLS)[0])
    assert out.count("[#1131](") == 1
    assert "Extend tells Slack" in out


@pytest.mark.parametrize(
    ("table", "match"),
    [
        ({**PULLS, 1126: ("cover the empty calendar", "")}, r"member #1126 of combine #1125 has no conventional title"),
        ({**PULLS, 1125: ("fix: combine of the open fixes", "")}, r"combine #1125 .* names no members"),
        ({**PULLS, 1125: ("fix: combine of 1132 and 1117", "")}, "nests too deep"),
    ],
)
def test_a_combine_that_cannot_be_expanded_fails_loudly(table, match):
    bodies = {NESTED_SHA: NESTED, OTHER: "fix(ci): let e2e steps outlast the budget (#1134)\n"}
    with pytest.raises(ValueError, match=match):
        combines.expand(NESTED_SECTION, "0.9.78", bodies.__getitem__, _pulls(table)[0])


def test_a_combine_whose_members_need_their_titles_fails_without_a_reader():
    bodies = {NESTED_SHA: NESTED, OTHER: "fix(ci): let e2e steps outlast the budget (#1134)\n"}
    with pytest.raises(ValueError, match="pull request reader"):
        combines.expand(NESTED_SECTION, "0.9.78", bodies.__getitem__)


def test_the_member_numbers_come_from_combines_lines_then_the_members_block_then_the_title():
    assert combines.listed_numbers("x", BODY) == [659, 673, 668]
    assert combines.listed_numbers(NESTED.split("\n", 1)[0], NESTED) == [1125, 1126, 1131]
    assert combines.listed_numbers("fix: 0.9.77 combine of 1108, 1110 and 1114 (#1115)", "Bead none.") == [
        1108,
        1110,
        1114,
    ]
    assert combines.listed_numbers("fix(web): calendar fixes (combine of 4) (#631)", "") == []


BARE_SHA = "12c54d09" + "0" * 32
BARE_PULLS = {
    1378: ("fix(web): keep tabs closed (#1378)", ""),
    1386: ("feat(chat): search history", ""),
    1396: ("docs: explain combines", ""),
}


def _bare_section(body: str):
    section = SECTION.replace("f31a181b450d517b41f9028b494981a39991f5e9", BARE_SHA)
    return section, {BARE_SHA: body, OTHER: "feat(chat): search conversations (#645)\n"}


@pytest.mark.parametrize(
    "body",
    [
        "feat(web): combine of 3 web changes (#679)\n\nCombines #1378.\nCombines #1386.\nCombines #1396.",
        "feat(web): combine of 3 web changes (#679)\n\nCombines #1378\nCombines #1386\nCombines #1396\n",
        (
            "feat(web): combine of 3 web changes (#679)\n\nCombines #1378.\n"
            "Combines #1386 feat(chat): search history\nCombines #1396"
        ),
    ],
    ids=["period", "no-period", "mixed-with-full-line"],
)
def test_bare_combines_lines_read_the_member_title_from_its_pull_request(body):
    section, bodies = _bare_section(body)
    pull, asked = _pulls(BARE_PULLS)
    out = combines.expand(section, "0.9.33", bodies.__getitem__, pull)
    for number in (1378, 1386, 1396):
        assert out.count(f"([#{number}](") == 1
    assert "combine of" not in out.split("## [0.9.32]")[0].lower()
    assert "- **web:** Keep tabs closed" in out
    assert 1378 in asked
    assert (1386 in asked) == ("Combines #1386 feat" not in body)


def test_a_bare_combines_member_without_a_conventional_title_fails_loudly():
    section, bodies = _bare_section("feat(web): combine of 2 changes (#679)\n\nCombines #1378.\nCombines #1386.")
    pull, _ = _pulls({**BARE_PULLS, 1386: ("search history", "")})
    with pytest.raises(ValueError, match="member #1386 of combine #679 has no conventional title"):
        combines.expand(section, "0.9.33", bodies.__getitem__, pull)
