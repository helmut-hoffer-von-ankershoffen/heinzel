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


integration = _load("integration_changelog")
combines = _load("changelog_combines")

MESSAGES = [
    "chore(release): assemble the 0.9.59 integration candidate",
    "test(ci): scale wait deadlines",
    "fix(web): keep explicitly closed browser tabs closed (#1003)\n\nBody.\n\nBead: 7joh7",
    "feat: select and recover workspaces\n\nBead: otcz4\nCo-authored-by: Someone <someone@example.com>",
    "refactor(kernel): extract look service leaves",
    "fix: integrate the reviewed candidate validation repairs",
    "fix: reconcile release checks on 0.9.59",
    "fix(ci): bind homepage gate decisions to the tested Git paths",
    "Merge branch 'fix/059-sim-ios' into integrate/059",
    "style: deboss Paper headlines",
    "perf(ci): reuse identical selector inputs",
    "docs: make the banner span the viewport",
    "Fix: keep explicitly closed browser tabs closed.\n\nBead: y41sg",
    "fix(web): keep explicitly closed browser tabs closed\n\nBead: y41sg",
    "refactor!: drop the old session store",
    "build: pin the toolkit\n\nBREAKING CHANGE: plugins need toolkit 0.5",
]


def test_only_user_facing_changes_are_listed_once_each_grouped_by_type():
    found = integration.collect(MESSAGES)
    assert [change.line() for change in found.listed] == [
        "- Integrates refactor!: drop the old session store",
        "- Integrates build!: pin the toolkit",
        "- Integrates feat: select and recover workspaces",
        "- Integrates fix(web): keep explicitly closed browser tabs closed (#1003)",
        "- Integrates docs: make the banner span the viewport",
    ]
    # test(ci), refactor(kernel), fix(ci), style, perf(ci); glue and chore(release) are not counted.
    assert found.maintenance == 5
    assert integration.changes(MESSAGES) == found.listed


@pytest.mark.parametrize(
    ("title", "clean"),
    [
        (
            "rx0d send agenda writable; ask calendar permissions on need",
            "send agenda writable; ask calendar permissions on need",
        ),
        ("c2s.6 restart hz ui after plugin add or develop", "restart hz ui after plugin add or develop"),
        ("restore recorded plugins a rebuild dropped (25i3)", "restore recorded plugins a rebuild dropped"),
        ("name the unsafe interpreter folder and the fix (c2s.1)", "name the unsafe interpreter folder and the fix"),
        ("anchor the Sound popover inside the window (xccg5, ylm0k)", "anchor the Sound popover inside the window"),
        ("keep and show the last failed update (zeqvc)", "keep and show the last failed update"),
        ("0176 what is built dark", "0176 what is built dark"),
        ("tell changed units apart", "tell changed units apart"),
        ("native actions contract v1; links send text at once", "native actions contract v1; links send text at once"),
    ],
)
def test_titles_lose_tracker_codes_and_keep_their_words(title, clean):
    assert integration.clean(title) == clean


def test_a_leading_code_without_a_digit_goes_when_it_is_known():
    messages = [
        "fix(org): isjn tell changed and unverified reminder units apart",
        "fix(web): ceoe keep the rail\n\nBead: ceoe",
        "fix(web): hlhg list values\n\nBead: heinzel-tracker-hlhg",
        "feat(web): zone pickers (hlhg)",
    ]
    assert integration.known_codes(messages) == {"ceoe", "hlhg"}
    titles = [c.title for c in integration.changes(messages)]
    assert titles == [
        "zone pickers",
        "isjn tell changed and unverified reminder units apart",
        "keep the rail",
        "list values",
    ]
    titles = [c.title for c in integration.collect(messages, codes=frozenset({"isjn"})).listed]
    assert titles[1] == "tell changed and unverified reminder units apart"


@pytest.mark.parametrize(
    "subject",
    [
        "feat: prepare 0.9.59 on the protected 0.9.58 product merge",
        "fix: integrate the reviewed repairs",
        "chore(release): v0.9.59",
    ],
)
def test_integration_glue_is_neither_listed_nor_counted(subject):
    assert integration.collect([subject]) == integration.Changes([], 0)


@pytest.mark.parametrize(
    "subject",
    [
        "fix(ci): read SonarCloud's long pull request list",
        "fix(release): type the candidate pull request matches",
        "fix(dx): keep hook GIT_* away from test git",
        "feat(release): script the provisioning profiles",
        "fix(system): type the update channel read for pyright",
        "fix: spell the words the typos check flags in tests and vectors",
        "docs(system): regenerate references for config set-many",
        "test: cover the player",
    ],
)
def test_process_changes_are_counted_as_maintenance_not_listed(subject):
    assert integration.collect([subject]) == integration.Changes([], 1)
    assert integration.block([], 1) == (
        "Integrated changes:\n\nMaintenance: 1 change to build, CI, tests and tooling, not listed one by one.\n"
    )


def test_changes_an_earlier_release_lists_are_left_out():
    changelog = (
        "## [0.9.58](u) - 2026-11-28\n\n### 📚 Documentation\n\n"
        "- Make the banner span the viewport ([#990](u/pull/990)) ([abcdef0](u/commit/abcdef0))\n"
        "- **ci:** Reuse identical selector inputs ([abcdef1](u/commit/abcdef1))\n"
    )
    released = integration.released_titles(changelog)
    assert released == {"make the banner span the viewport", "reuse identical selector inputs"}
    lines = [change.line() for change in integration.changes(MESSAGES, released)]
    assert not [line for line in lines if "banner" in line or "selector" in line]
    assert integration.block([]) == ""


def test_the_block_round_trips_through_the_changelog_expansion():
    body = "feat: integrate Heinzel 0.9.59 (#997)\n\nSummary.\n\n" + integration.block(integration.changes(MESSAGES))
    assert body.count(integration.LEADER) == 1
    members = combines.members(body)
    assert [(m.type, m.number, m.title) for m in members][2:4] == [
        ("feat", None, "select and recover workspaces"),
        ("fix", 1003, "keep explicitly closed browser tabs closed"),
    ]
    assert len(members) == len(integration.changes(MESSAGES))


def test_the_maintenance_count_becomes_one_changelog_entry():
    found = integration.collect(MESSAGES)
    body = "feat: integrate Heinzel 0.9.59 (#997)\n\nSummary.\n\n" + integration.block(found.listed, found.maintenance)
    sha = "f31a181b450d517b41f9028b494981a39991f5e9"
    url = "https://github.com/o/r"
    section = (
        f"## [0.9.59]({url}/releases/tag/v0.9.59) - 2026-11-29\n\nSummary.\n\n### ✨ Features\n\n"
        f"- Integrate Heinzel 0.9.59 ([#997]({url}/pull/997)) ([f31a181]({url}/commit/{sha}))\n"
    )
    out = combines.expand(section, "0.9.59", {sha: body}.__getitem__)
    assert out.endswith(
        f"### 🧹 Maintenance\n\n- 5 changes to build, CI, tests and tooling (via [#997]({url}/pull/997))"
        f" ([f31a181]({url}/commit/{sha}))\n"
    )
    assert out.index("### 📚 Documentation") < out.index("### 🧹 Maintenance")
    assert "Integrate Heinzel" not in out


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_the_script_reads_the_branch_since_its_base_without_merges(tmp_path, monkeypatch, capsys):
    for name in [n for n in os.environ if n.startswith("GIT_") and n not in TEMPLATE]:
        monkeypatch.delenv(name)
    for name in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(name, "a")
    for name in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(name, "a@b")

    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True, timeout=scaled(30))

    git("init", "-q", "-b", "main")
    git("commit", "-q", "--allow-empty", "-m", "feat: already on main")
    git("switch", "-q", "-c", "fix/a")
    git("commit", "-q", "--allow-empty", "-m", "fix: keep tabs closed (#12)")
    git("switch", "-q", "-c", "integrate/059", "main")
    git("commit", "-q", "--allow-empty", "-m", "feat: hpg99 add Paper\n\nBead: hpg99")
    git("commit", "-q", "--allow-empty", "-m", "test(web): cover Paper")
    git("merge", "-q", "--no-ff", "-m", "chore: integrate fix/a", "fix/a")
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text("", encoding="utf-8")
    args = ["--repo", str(tmp_path), "--base", "main", "--head", "integrate/059", "--changelog", str(changelog)]
    assert integration.main(args) == 0
    assert capsys.readouterr().out == (
        "Integrated changes:\n\n- Integrates feat: add Paper\n- Integrates fix: keep tabs closed (#12)\n\n"
        "Maintenance: 1 change to build, CI, tests and tooling, not listed one by one.\n"
    )
    assert integration.main(["--repo", str(tmp_path), "--base", "nope"]) == 1


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
@pytest.mark.parametrize("option", ["--base", "--head"])
def test_an_option_shaped_revision_is_refused_and_never_reaches_git(tmp_path, monkeypatch, capsys, option):
    for name in [n for n in os.environ if n.startswith("GIT_") and n not in TEMPLATE]:
        monkeypatch.delenv(name)
    for name in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(name, "a")
    for name in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(name, "a@b")
    repo = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True, capture_output=True, timeout=scaled(30))
    subprocess.run(
        ["git", "-C", str(repo), "commit", "-q", "--allow-empty", "-m", "feat: one"],
        check=True,
        capture_output=True,
        timeout=scaled(30),
    )
    planted = tmp_path / "planted.txt"
    other = "--head" if option == "--base" else "--base"
    args = ["--repo", str(repo), f"{option}=--output={planted}", other, "main"]
    assert integration.main(args) == 1
    assert not planted.exists()
    assert "option" in capsys.readouterr().err
    assert integration.main(["--repo", str(repo), "--base", "main~0", "--head", "main"]) == 0


@pytest.mark.parametrize(
    "subject",
    [
        "docs(security): name ADR 0173 in the Chrome import sources (zhhey)",
        "docs(adr): renumber attested plugin wheels ADR to 0168 (065)",
        "docs(adr): name the integration tests in 0175's confirmation (4pih.3)",
        "docs(adr): fit the 0021 input wake amendment to the template (4p8.10)",
        "fix(web): cookie query keys in keys, ADR 0173 in template shape (zhhey)",
        "docs: carry the allowed French word into the plugin template",
    ],
)
def test_adr_bookkeeping_is_maintenance(subject):
    assert integration.collect([subject]) == integration.Changes([], 1)


@pytest.mark.parametrize(
    "subject",
    [
        "docs(adr): 0173 the person imports Chrome sign-ins per site",
        "fix(system): keep ADR numbers out of the daemon mode setting copy",
        "feat(web): name the default browser on the Browser panel",
    ],
)
def test_an_adr_or_a_name_that_says_something_stays_listed(subject):
    assert len(integration.changes([subject])) == 1


def test_a_git_revert_drops_the_change_and_its_revert_and_a_revert_of_it_brings_it_back():
    messages = [
        "feat: add Paper",
        "fix(web): keep tabs closed",
        'Revert "fix(web): keep tabs closed"\n\nThis reverts commit 0123456789abcdef.',
        "fix: keep the rail",
        "revert: fix: keep the rail",
        'Revert "revert: fix: keep the rail"',
        'Revert "fix: never on this branch"',
    ]
    found = integration.collect(messages)
    assert [c.title for c in found.listed] == ["add Paper", "keep the rail"]
    assert found.dropped == [
        "fix(web): keep tabs closed",
        'Revert "fix(web): keep tabs closed"',
        "revert: fix: keep the rail",
        'Revert "revert: fix: keep the rail"',
    ]
    assert integration.without_reverts(messages)[0] == [messages[0], messages[3], messages[6]]
    assert found.maintenance == 0


def test_named_drops_leave_both_changes_out_and_are_recorded_in_the_body():
    messages = [
        "fix(security): refuse unauthenticated REST writes and wide binds (bfd7)",
        "feat: add Paper",
        "test: cover the gate",
        "fix(heads): let a REST server without login run every operation again",
    ]
    drops = [
        "fix(security): refuse unauthenticated REST writes and wide binds",
        "let a REST server without login run every operation again",
        "fix: something renamed since",
    ]
    found = integration.collect(messages, drops=drops)
    assert [c.title for c in found.listed] == ["add Paper"]
    assert found.unmatched == ["fix: something renamed since"]
    body = integration.block(found.listed, found.maintenance, found.dropped)
    assert body.endswith(
        "Undone on this branch, not listed:\n\n"
        "- Drops fix(security): refuse unauthenticated REST writes and wide binds\n"
        "- Drops fix(heads): let a REST server without login run every operation again\n"
    )
    assert integration.drops_in(body) == [
        "fix(security): refuse unauthenticated REST writes and wide binds",
        "fix(heads): let a REST server without login run every operation again",
    ]
    again = integration.collect(messages, drops=integration.drops_in(body))
    assert (again.listed, again.dropped, again.unmatched) == (found.listed, found.dropped, [])
    assert [m.title for m in combines.members(body)] == ["add Paper"], "the changelog never lists a drop"


def test_a_reverted_pair_read_back_from_the_body_is_no_stale_drop():
    messages = ["fix: x", 'Revert "fix: x"', "feat: y"]
    found = integration.collect(messages)
    body = integration.block(found.listed, found.maintenance, found.dropped)
    assert integration.collect(messages, drops=integration.drops_in(body)).unmatched == []


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_the_script_reads_drops_from_the_pull_request_body(tmp_path, monkeypatch, capsys):
    for name in [n for n in os.environ if n.startswith("GIT_") and n not in TEMPLATE]:
        monkeypatch.delenv(name)
    for name in ("GIT_AUTHOR_NAME", "GIT_COMMITTER_NAME"):
        monkeypatch.setenv(name, "a")
    for name in ("GIT_AUTHOR_EMAIL", "GIT_COMMITTER_EMAIL"):
        monkeypatch.setenv(name, "a@b")

    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True, timeout=scaled(30))

    git("init", "-q", "-b", "main")
    git("commit", "-q", "--allow-empty", "-m", "feat: on main")
    git("switch", "-q", "-c", "integrate/059")
    git("commit", "-q", "--allow-empty", "-m", "fix: refuse writes")
    git("commit", "-q", "--allow-empty", "-m", "feat: add Paper")
    git("commit", "-q", "--allow-empty", "-m", "fix: allow writes again")
    body = tmp_path / "body.md"
    body.write_text("Summary.\n\nUndone on this branch, not listed:\n\n- Drops fix: refuse writes\n", encoding="utf-8")
    args = ["--repo", str(tmp_path), "--base", "main", "--head", "integrate/059", "--body", str(body)]
    assert integration.main([*args, "--drop", "allow writes again", "--drop", "gone"]) == 0
    out = capsys.readouterr()
    assert out.out == (
        "Integrated changes:\n\n- Integrates feat: add Paper\n\nUndone on this branch, not listed:\n\n"
        "- Drops fix: refuse writes\n- Drops fix: allow writes again\n"
    )
    assert out.err == "--drop names no change on the branch: gone\n"
