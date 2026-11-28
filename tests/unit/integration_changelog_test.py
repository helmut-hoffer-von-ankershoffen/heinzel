import importlib.util
import os
import shutil
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

from heinzel.testing import scaled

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
    listed = integration.changes(MESSAGES)
    assert [change.line() for change in listed] == [
        "- Integrates refactor!: drop the old session store",
        "- Integrates build!: pin the toolkit",
        "- Integrates feat: select and recover workspaces [bead otcz4]",
        "- Integrates fix(web): keep explicitly closed browser tabs closed (#1003) [bead 7joh7] [bead y41sg]",
        "- Integrates fix(ci): bind homepage gate decisions to the tested Git paths",
        "- Integrates perf(ci): reuse identical selector inputs",
        "- Integrates docs: make the banner span the viewport",
    ]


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


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
def test_the_script_reads_the_branch_since_its_base_without_merges(tmp_path, monkeypatch, capsys):
    for name in [n for n in os.environ if n.startswith("GIT_")]:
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
    git("commit", "-q", "--allow-empty", "-m", "feat: add Paper\n\nBead: hpg99")
    git("merge", "-q", "--no-ff", "-m", "chore: integrate fix/a", "fix/a")
    changelog = tmp_path / "CHANGELOG.md"
    changelog.write_text("", encoding="utf-8")
    args = ["--repo", str(tmp_path), "--base", "main", "--head", "integrate/059", "--changelog", str(changelog)]
    assert integration.main(args) == 0
    assert capsys.readouterr().out == (
        "Integrated changes:\n\n- Integrates feat: add Paper [bead hpg99]\n- Integrates fix: keep tabs closed (#12)\n"
    )
    assert integration.main(["--repo", str(tmp_path), "--base", "nope"]) == 1


@pytest.mark.skipif(shutil.which("git") is None, reason="needs git")
@pytest.mark.parametrize("option", ["--base", "--head"])
def test_an_option_shaped_revision_is_refused_and_never_reaches_git(tmp_path, monkeypatch, capsys, option):
    for name in [n for n in os.environ if n.startswith("GIT_")]:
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
