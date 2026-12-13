"""The release source rule admits only a version stamp on a commit of main (ADR 0114)."""

import ast
from pathlib import Path

import pytest

from heinzel.heads import _release_source as source

pytestmark = pytest.mark.unit
PARENT = "b" * 40
ROOT = Path(__file__).resolve().parents[3]


def _file(name, patch, status="modified"):
    changes = sum(line[:1] in {"+", "-"} for line in (patch or "").splitlines())
    return {"filename": name, "status": status, "patch": patch, "changes": changes}


def _stamp_files():
    """The shape of the real 0.9.88 release commit, as GitHub's compare API returns it."""
    return [
        _file("CHANGELOG.md", "@@ -6,6 +6,18 @@\n ## [Unreleased]\n+\n+## [0.9.88] - 2026-12-13\n+- fix: a change"),
        _file(
            "agent-skills/.claude-plugin/plugin.json",
            '@@ -1,4 +1,4 @@\n-  "version": "0.9.87",\n+  "version": "0.9.88",',
        ),
        _file(
            "copier.yml",
            '@@ -3 +3 @@\n-  default: "0.9.87" # bumped by the release process\n'
            '+  default: "0.9.88" # bumped by the release process',
        ),
        _file(
            "pyproject.toml",
            '@@ -2,7 +2,7 @@\n name = "heinzel"\n-version = "0.9.87"\n+version = "0.9.88"\n'
            ' [tool]\n-current_version = "0.9.87"\n+current_version = "0.9.88"',
        ),
        _file("scripts/acceptance/run_acceptance.py", '@@ -20,0 +21 @@\n+    "0.9.88": ("ui", "serve"),'),
        _file("uv.lock", '@@ -9 +9 @@\n name = "heinzel"\n-version = "0.9.87"\n+version = "0.9.88"'),
    ]


def _commit(files=None, parents=None):
    files = _stamp_files() if files is None else files
    return {
        "parents": [{"sha": PARENT}] if parents is None else parents,
        "files": files,
        "stats": {"total": sum(entry["changes"] for entry in files)},
    }


def test_the_release_scope_matches_the_release_chain():
    tree = ast.parse((ROOT / "scripts" / "release_chain.py").read_text(encoding="utf-8"))
    assignment = next(
        node
        for node in tree.body
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "RELEASE_SCOPE" for t in node.targets)
    )
    assert set(ast.literal_eval(assignment.value.args[0])) == source.RELEASE_SCOPE


def test_a_version_stamp_is_admitted():
    assert source.check_stamp(_commit(), "0.9.88") == PARENT


def test_a_candidate_stamp_is_admitted():
    files = [_file("pyproject.toml", '@@ -3 +3 @@\n-version = "0.9.88"\n+version = "0.9.89rc2"')]
    assert source.check_stamp(_commit(files), "0.9.89rc2") == PARENT


def test_the_sole_parent_is_read():
    assert source.sole_parent({"parents": [{"sha": PARENT}]}) == PARENT


@pytest.mark.parametrize("parents", [[], [{"sha": PARENT}, {"sha": PARENT}], [{"sha": "short"}], None, ["x"]])
def test_a_stamp_has_exactly_one_exact_parent(parents):
    with pytest.raises(source.ReleaseSourceError, match="not a release-branch stamp"):
        source.sole_parent({"parents": parents})


def test_a_stamp_with_a_shortened_file_list_is_refused():
    commit = _commit()
    commit["files"] = commit["files"][1:]
    with pytest.raises(source.ReleaseSourceError, match="in full"):
        source.check_stamp(commit, "0.9.88")


def test_a_merge_is_never_a_stamp():
    with pytest.raises(source.ReleaseSourceError, match="exactly one parent"):
        source.check_stamp(_commit(parents=[{"sha": PARENT}, {"sha": "c" * 40}]), "0.9.88")


@pytest.mark.parametrize(
    ("files", "reason"),
    [
        ([_file("uv.lock", '-version = "1"\n+version = "0.9.88"')], "pyproject.toml"),
        ([*_stamp_files(), _file(".github/workflows/publish.yml", "+  run: steal")], "not a release file"),
        ([*_stamp_files(), _file("src/heinzel/__init__.py", "+x = 1")], "not a release file"),
        ([_file("pyproject.toml", '-version = "0.9.87"\n+version = "0.9.88"', status="added")], "not a release file"),
        ([_file("pyproject.toml", None)], "cannot be read"),
        ([_file("pyproject.toml", '-version = "0.9.87"\n+version = "0.9.88"'), _file("pyproject.toml", "")], "once"),
    ],
)
def test_a_stamp_changes_only_release_files(files, reason):
    with pytest.raises(source.ReleaseSourceError, match=reason):
        source.check_stamp(_commit(files), "0.9.88")


@pytest.mark.parametrize(
    "patch",
    [
        '-version = "0.9.87"\n+version = "0.9.89"',  # another version than the tag's
        '-version = "0.9.87"\n+version = "0.9.88"\n+dependencies = ["evil"]',  # a line without the version
        '-dependencies = ["httpx>=0.27"]\n+dependencies = ["httpx>=0.20"]',  # a dependency, not a version
        '-requires = ["hatchling==1.2.3"]\n+requires = ["hatchling==0.9.88"]\n',  # same token count, other text
        '-version = "0.9.87"\n-name = "heinzel"\n+version = "0.9.88"',  # a removed line
        '-version = "0.9.88"\n+version = "0.9.88"',  # no version set at all
        ' version = "0.9.87"\n+build-backend = "evil"',  # an added line
    ],
)
def test_a_stamp_changes_nothing_but_versions(patch):
    with pytest.raises(source.ReleaseSourceError):
        source.check_stamp(_commit([_file("pyproject.toml", patch)]), "0.9.88")


def test_a_changelog_stamp_only_adds_lines():
    files = [*_stamp_files()[1:], _file("CHANGELOG.md", "-## [Unreleased]\n+## [0.9.88]")]
    with pytest.raises(source.ReleaseSourceError, match="removes changelog lines"):
        source.check_stamp(_commit(files), "0.9.88")


@pytest.mark.parametrize("change", ["no-files", "no-stats", "not-a-record", "no-count"])
def test_a_malformed_commit_record_is_refused(change):
    commit = _commit()
    if change == "no-files":
        commit["files"] = None
    if change == "no-stats":
        commit["stats"] = None
    if change == "not-a-record":
        commit["files"].append("pyproject.toml")
    if change == "no-count":
        del commit["files"][0]["changes"]
    with pytest.raises(source.ReleaseSourceError, match="in full"):
        source.check_stamp(commit, "0.9.88")
