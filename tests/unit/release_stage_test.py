"""Build, candidate or release: one function decides from the release branch and the release's record (ADR 0114)."""

import ast
import importlib.util
import re
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("release_stage", ROOT / "scripts/release_stage.py")
assert SPEC
assert SPEC.loader
stages = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = stages
SPEC.loader.exec_module(stages)
STAMP, OTHER = "a" * 40, "b" * 40
NUMBER = "v0.9.100"


def record(tag=NUMBER, *, prerelease=True, draft=False, promoted=False):
    assets = [{"name": "acceptance.json"}, *([{"name": stages.PROMOTION}] if promoted else [])]
    return {"tag_name": tag, "draft": draft, "prerelease": prerelease, "assets": assets}


@pytest.mark.parametrize(
    ("tag", "origin", "release", "expected"),
    [
        ("v0.9.101.dev31", stages.ELSEWHERE, None, "build"),
        ("edge-v0.9.101.dev31", stages.MAIN, None, "build"),
        ("v0.9.99rc27", stages.BRANCH, None, "candidate"),
        ("v0.9.99rc27", stages.MAIN, record("v0.9.99rc27"), "candidate"),
        ("v0.9.99", stages.MAIN, None, "release"),
        ("v0.9.99", stages.MAIN, record("v0.9.99", prerelease=False), "release"),
        (NUMBER, stages.BRANCH, None, "candidate"),
        (NUMBER, stages.BRANCH, record(draft=True, prerelease=False), "candidate"),
        (NUMBER, stages.BRANCH, record(), "candidate"),
        (NUMBER, stages.BRANCH, record(promoted=True), "candidate"),  # the record is written first, then the flag goes
        (NUMBER, stages.BRANCH, record(prerelease=False, promoted=True), "release"),
    ],
)
def test_the_stage_comes_from_the_branch_and_the_record(tag, origin, release, expected):
    assert stages.stage(tag, origin, release) == expected


@pytest.mark.parametrize(
    ("tag", "origin", "release", "reason"),
    [
        ("v0.9.99rc27", stages.BRANCH, record("v0.9.99rc27", prerelease=False), "without the pre-release flag"),
        ("v0.9.99", stages.MAIN, record("v0.9.99"), "flagged as a pre-release"),
        (NUMBER, stages.BRANCH, record(prerelease=False), "without a promotion"),  # somebody cleared the flag by hand
        (NUMBER, stages.ELSEWHERE, record(), "neither on main nor the stamp"),
        (NUMBER, stages.BRANCH, record("v0.9.101"), "cannot be read"),
        (NUMBER, stages.BRANCH, record() | {"prerelease": None}, "cannot be read"),
        *(
            (bad, stages.BRANCH, None, "no version tag")
            for bad in ("0.9.100", "v0.9", "v0.9.99rc0", "v01.0.0", "v1.0.0-x")
        ),
    ],
)
def test_a_contradiction_has_no_stage(tag, origin, release, reason):
    with pytest.raises(stages.StageError, match=reason):
        stages.stage(tag, origin, release)


def github(*, main=False, branch=STAMP, release=None):
    data = {
        f"git/ref/tags/{NUMBER}": {"ref": f"refs/tags/{NUMBER}", "object": {"type": "commit", "sha": STAMP}},
        f"compare/{STAMP}...main": {"status": "identical" if main else "diverged"},
        f"branches/release/{NUMBER}": branch and {"name": f"release/{NUMBER}", "commit": {"sha": branch}},
        f"releases/tags/{NUMBER}": release,
    }
    return data.get


def test_the_facts_are_read_from_github():
    assert stages.from_github(github(), NUMBER) == "candidate"
    assert stages.from_github(github(main=True), NUMBER) == "release"
    assert stages.from_github(github(release=record(prerelease=False, promoted=True)), NUMBER) == "release"
    for moved in (OTHER, None):  # the branch moved off the tag, or is gone
        with pytest.raises(stages.StageError, match="neither on main nor"):
            stages.from_github(github(branch=moved), NUMBER)
    with pytest.raises(stages.StageError, match=r"the commit of v0\.9\.100 cannot be read"):
        stages.from_github(lambda _: None, NUMBER)


def test_a_branch_with_the_tags_name_changes_nothing():
    """GitHub answers `commits/NAME` with the branch when both have that name, and whoever may push can make one."""
    by_hand = github(release=record(prerelease=False))  # a candidate whose flag somebody cleared
    fooled = {f"commits/{NUMBER}": {"sha": OTHER}, f"compare/{OTHER}...main": {"status": "ahead"}}
    with pytest.raises(stages.StageError, match="without a promotion"):
        stages.from_github(lambda path: fooled.get(path) or by_hand(path), NUMBER)


def test_an_annotated_tag_is_followed_to_its_commit_and_no_other_ref_counts():
    ref = f"git/ref/tags/{NUMBER}"
    annotated = {
        ref: {"ref": f"refs/tags/{NUMBER}", "object": {"type": "tag", "sha": OTHER}},
        f"git/tags/{OTHER}": {"object": {"type": "commit", "sha": STAMP}},
    }
    assert stages.tag_commit(annotated.get, NUMBER) == STAMP
    for broken in (
        {},
        {ref: {"ref": f"refs/tags/{NUMBER}-x", "object": {"type": "commit", "sha": STAMP}}},
        {ref: {"ref": f"refs/tags/{NUMBER}", "object": {"type": "tree", "sha": STAMP}}},
        {ref: annotated[ref]},
        annotated | {f"git/tags/{OTHER}": {"object": {"type": "tag", "sha": STAMP}}},
        {ref: {"ref": f"refs/tags/{NUMBER}", "object": {"type": "commit", "sha": "short"}}},
    ):
        with pytest.raises(stages.StageError, match="cannot be read"):
            stages.tag_commit(broken.get, NUMBER)


def test_no_release_script_or_workflow_reads_a_tag_as_a_commit_name():
    paths = [*(ROOT / "scripts").rglob("*.py"), *(ROOT / ".github/workflows").glob("*.yml")]
    named = re.compile(r"commits/(?:v[{$]|\{tag|\$TAG)")
    assert [path.name for path in paths if named.search(path.read_text(encoding="utf-8"))] == []


def test_an_rc_needs_no_read_of_its_commit_or_branch():
    asked = []
    assert stages.from_github(asked.append, "v0.9.99rc27") == "candidate"
    assert asked == ["releases/tags/v0.9.99rc27"]


@pytest.mark.parametrize(
    ("channels", "expected"),
    [("", False), ("edge", False), ("beta", True), ("edge, beta", True), ("edge beta", True), ("betamax", False)],
)
def test_the_switch_is_the_channel_beta(channels, expected):
    assert stages.plain_numbers(channels) is expected


def unread():
    pytest.fail("an rc or a refused shape is decided without a read")


def test_an_rc_tag_run_signs_as_before_whatever_the_switch_says():
    for channels in ("", "edge", "beta"):
        assert stages.signs("v0.9.99rc27", channels, unread, unread) == "candidate"


@pytest.mark.parametrize("tag", [NUMBER, "v0.9.99rc0", "v0.9.99rc", "v0.9.100.dev3", "v0.9.100-x", "main"])
def test_no_other_tag_run_signs_until_beta_is_named(tag):
    """Exactly today's refusal: a final is signed from main."""
    for channels in ("", "edge"):
        with pytest.raises(stages.StageError, match="signed from main, never at its own tag"):
            stages.signs(tag, channels, unread, unread)


def test_a_plain_tag_run_signs_only_the_unpublished_stamp_of_its_release_branch():
    def ask(origin, release):
        return stages.signs(NUMBER, "beta", lambda: origin, lambda: release)

    assert ask(stages.BRANCH, None) == "candidate"
    assert ask(stages.BRANCH, record(draft=True)) == "candidate"
    with pytest.raises(stages.StageError, match="signed from main"):
        ask(stages.MAIN, None)  # a final cut the old way stays with Release tag at main
    with pytest.raises(stages.StageError, match="neither on main nor"):
        ask(stages.ELSEWHERE, None)
    with pytest.raises(stages.StageError, match="published already"):
        ask(stages.BRANCH, record())  # built and signed once
    with pytest.raises(stages.StageError, match="signed from main"):
        ask(stages.BRANCH, record(prerelease=False, promoted=True))
    for tag in ("v0.9.100rc0", "v0.9.100.dev3", "v0.9.100-x"):
        with pytest.raises(stages.StageError, match="signed from main"):
            stages.signs(tag, "beta", unread, unread)


def test_the_command_line_answers_or_refuses(capsys, monkeypatch):
    monkeypatch.setattr(stages, "sibling", lambda _: type("chain", (), {"get": staticmethod(github())}))
    assert stages.main(["github", NUMBER]) == 0
    assert capsys.readouterr().out == "candidate\n"
    assert stages.main(["github", "v0.9"]) == 1
    monkeypatch.setenv("RELEASE_CHANNELS", "edge")
    assert stages.main(["signs", NUMBER]) == 1
    assert "never at its own tag" in capsys.readouterr().err
    assert stages.main(["signs"]) == 2


def test_the_scripts_a_runners_own_python_loads_keep_to_its_syntax():
    """The tail's jobs run `python3 -I`: Ubuntu's 3.12; the source check's callers may be older."""
    for name, version in (("release_stage", (3, 9)), ("release_chain", (3, 12))):
        ast.parse((ROOT / f"scripts/{name}.py").read_text(encoding="utf-8"), feature_version=version)


# The tests of a version's text for "rc" that stay, each with why the text is enough there.
KEPT = {
    ".github/workflows/pypi.yml": 1,  # an rc uploads as before; a plain number built at its own tag, its wheel alone
    ".github/workflows/publish.yml": 1,  # `*rc*` errs toward pre-release for the plugins, which have no admission
    ".github/workflows/release-tail.yml": 2,  # PyPI takes an rc; an rc never starts TestFlight from the tail
    "scripts/pypi_release.py": 2,  # is_candidate names the shape; exact_tag writes a tag again
    "scripts/release_chain.py": 1,  # bump_kind reads the number before the rc
    "scripts/release_feed.py": 1,  # the order of two versions
    "scripts/release_notes.py": 1,  # a final's notes skip the rc tags
    "scripts/release_version.py": 2,  # numbers, never a stage
    "scripts/acceptance/run_acceptance.py": 1,  # the order of two versions
}
TESTS_RC = re.compile(r"""["']rc["']|\*rc\*["')]""")


def test_no_script_or_workflow_gains_a_test_of_its_own_for_the_letters_rc():
    paths = [*(ROOT / "scripts").rglob("*.py"), *(ROOT / ".github/workflows").glob("*.yml")]
    found = {}
    for path in paths:
        lines = [line.split(" #")[0] for line in path.read_text(encoding="utf-8").splitlines()]
        count = sum(bool(TESTS_RC.search(line)) for line in lines if not line.lstrip().startswith("#"))
        if count and path.name not in {"release_cut.py", "release_stage.py"}:
            found[path.relative_to(ROOT).as_posix()] = count
    assert found == KEPT
