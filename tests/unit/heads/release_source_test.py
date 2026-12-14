"""The release source rule admits only a version stamp on a commit of main (ADR 0114)."""

import ast
import base64
import hashlib
from pathlib import Path

import pytest

from heinzel.heads import _release_source as source

pytestmark = pytest.mark.unit
PARENT = "b" * 40
ROOT = Path(__file__).resolve().parents[3]
URL = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/tag/v"
SECTION = (
    f"## [0.9.88]({URL}0.9.88) - 2026-12-13 07:32 UTC\n\nChat stays put.\n\n### 🐛 Bug fixes\n\n- **web:** fix\n\n"
)

BEFORE = {
    "CHANGELOG.md": f"# Changelog\n\nAll notable changes.\n\n## [0.9.87]({URL}0.9.87) - 2026-12-12 07:00 UTC\n\nOld.\n",
    "agent-skills/.claude-plugin/plugin.json": '{\n  "name": "heinzel",\n  "version": "0.9.87",\n  "x": 1\n}\n',
    "copier.yml": 'heinzel_version:\n  type: str\n  default: "0.9.87" # bumped by the release process\n  when: false\n',
    "pyproject.toml": (
        '[project]\nname = "heinzel"\nversion = "0.9.87"\ndependencies = ["helper==0.9.87"]\n\n'
        '[tool.bumpversion]\ncurrent_version = "0.9.87"\n'
    ),
    "scripts/acceptance/run_acceptance.py": (
        'import sys\n\nFOREGROUND_UI = {\n    "0.9.87": ("ui", "serve"),\n}\nPROFILE_FIXTURE = {\n}\n'
    ),
    "uv.lock": (
        'version = 1\n\n[[package]]\nname = "helper"\nversion = "0.9.87"\n\n'
        '[[package]]\nname = "heinzel"\nversion = "0.9.87"\nsource = { editable = "." }\n'
    ),
}
AFTER = {
    "CHANGELOG.md": BEFORE["CHANGELOG.md"].replace("## [0.9.87]", SECTION + "## [0.9.87]"),
    "agent-skills/.claude-plugin/plugin.json": BEFORE["agent-skills/.claude-plugin/plugin.json"].replace(
        "0.9.87", "0.9.88"
    ),
    "copier.yml": BEFORE["copier.yml"].replace("0.9.87", "0.9.88"),
    "pyproject.toml": BEFORE["pyproject.toml"]
    .replace('version = "0.9.87"', 'version = "0.9.88"')
    .replace('current_version = "0.9.87"', 'current_version = "0.9.88"'),
    "scripts/acceptance/run_acceptance.py": BEFORE["scripts/acceptance/run_acceptance.py"].replace(
        '"serve"),\n}', '"serve"),\n    "0.9.88": ("ui", "serve"),\n}'
    ),
    "uv.lock": BEFORE["uv.lock"].replace('heinzel"\nversion = "0.9.87"', 'heinzel"\nversion = "0.9.88"'),
}


def _sha(content):
    return hashlib.sha1(b"blob %d\0" % len(content) + content, usedforsecurity=False).hexdigest()


def _b64(content):
    encoded = base64.b64encode(content).decode()
    return "\n".join(encoded[i : i + 60] for i in range(0, len(encoded), 60))


class _Repo:
    """GitHub's view of a stamp: the commit record and the contents and blobs `check_stamp` reads."""

    def __init__(self, after=None, before=None, status="modified"):
        before = {**BEFORE, **(before or {})}
        after = AFTER if after is None else after
        self.records = {}
        files = []
        for name, text in after.items():
            old = before.get(name, "").encode() if isinstance(before.get(name, ""), str) else before[name]
            new = text.encode() if isinstance(text, str) else text
            self.records[f"contents/{name}?ref={PARENT}"] = {
                "type": "file",
                "path": name,
                "sha": _sha(old),
                "encoding": "base64",
                "content": _b64(old),
            }
            self.records[f"git/blobs/{_sha(old)}"] = {"sha": _sha(old), "encoding": "base64", "content": _b64(old)}
            self.records[f"git/blobs/{_sha(new)}"] = {"sha": _sha(new), "encoding": "base64", "content": _b64(new)}
            files.append({"filename": name, "status": status, "sha": _sha(new), "changes": 2})
        self.commit = {"parents": [{"sha": PARENT}], "files": files, "stats": {"total": 2 * len(files)}}

    def read(self, resource):
        return self.records[resource]

    def check(self, version="0.9.88"):
        return source.check_stamp(self.commit, version, self.read)


def _only(name, text, before=None):
    files = {"pyproject.toml": AFTER["pyproject.toml"], name: text}
    return _Repo(files, before)


def test_the_release_scope_matches_the_release_chain():
    tree = ast.parse((ROOT / "scripts" / "release_chain.py").read_text(encoding="utf-8"))
    assignment = next(
        node
        for node in tree.body
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "RELEASE_SCOPE" for t in node.targets)
    )
    assert set(ast.literal_eval(assignment.value.args[0])) == source.RELEASE_SCOPE


def test_a_version_stamp_is_admitted():
    assert _Repo().check() == PARENT


def test_the_stamp_of_a_release_file_is_exactly_what_the_release_writes():
    for name, text in BEFORE.items():
        assert source.stamp(name, text.encode(), "0.9.87", "0.9.88", AFTER[name].encode()) == AFTER[name].encode()


def test_a_candidate_stamp_is_admitted():
    after = BEFORE["pyproject.toml"].replace('"0.9.87"\n', '"0.9.89rc2"\n')
    assert '"helper==0.9.87"' in after
    assert _Repo({"pyproject.toml": after}).check("0.9.89rc2") == PARENT


def test_a_large_parent_file_is_read_as_its_blob():
    repo = _Repo()
    record = repo.records[f"contents/CHANGELOG.md?ref={PARENT}"]
    record.update(encoding="none", content="")
    assert repo.check() == PARENT


def test_the_sole_parent_is_read():
    assert source.sole_parent({"parents": [{"sha": PARENT}]}) == PARENT


@pytest.mark.parametrize("parents", [[], [{"sha": PARENT}, {"sha": PARENT}], [{"sha": "short"}], None, ["x"]])
def test_a_stamp_has_exactly_one_exact_parent(parents):
    with pytest.raises(source.ReleaseSourceError, match="not a release-branch stamp"):
        source.sole_parent({"parents": parents})


def test_a_stamp_with_a_shortened_file_list_is_refused():
    repo = _Repo()
    repo.commit["files"] = repo.commit["files"][1:]
    with pytest.raises(source.ReleaseSourceError, match="in full"):
        repo.check()


def test_a_merge_is_never_a_stamp():
    repo = _Repo()
    repo.commit["parents"] = [{"sha": PARENT}, {"sha": "c" * 40}]
    with pytest.raises(source.ReleaseSourceError, match="exactly one parent"):
        repo.check()


def test_an_inexact_release_version_is_refused():
    with pytest.raises(source.ReleaseSourceError, match="exact version"):
        _Repo().check("0.9.88\r")


@pytest.mark.parametrize(
    ("repo", "reason"),
    [
        (_Repo({"uv.lock": AFTER["uv.lock"]}), "pyproject.toml"),
        (_Repo({**AFTER, ".github/workflows/publish.yml": "steal: 1\n"}), "not a release file"),
        (_Repo({**AFTER, "src/heinzel/__init__.py": "x = 1\n"}), "not a release file"),
        (_Repo({"pyproject.toml": AFTER["pyproject.toml"]}, status="added"), "not a release file"),
    ],
)
def test_a_stamp_changes_only_release_files(repo, reason):
    with pytest.raises(source.ReleaseSourceError, match=reason):
        repo.check()


def test_a_file_changed_twice_is_refused():
    repo = _Repo()
    repo.commit["files"].append(dict(repo.commit["files"][0]))
    repo.commit["stats"]["total"] += 2
    with pytest.raises(source.ReleaseSourceError, match="once"):
        repo.check()


@pytest.mark.parametrize(
    "text",
    [
        AFTER["pyproject.toml"].replace("0.9.88", "0.9.89"),  # another version than the tag's
        AFTER["pyproject.toml"] + 'dependencies-extra = ["evil"]\n',  # an added line
        AFTER["pyproject.toml"].replace("helper==0.9.87", "helper==0.9.88"),  # a dependency with the old version
        AFTER["pyproject.toml"].replace('current_version = "0.9.88"\n', ""),  # a removed line
        AFTER["pyproject.toml"].replace("[project]\n", ""),  # a removed line without a version
        AFTER["pyproject.toml"].replace('"0.9.88"\n', '"0.9.88"\x0c dependencies-extra = 1\n', 1),  # form feed
        AFTER["pyproject.toml"].replace('"0.9.88"\n', '"0.9.88"\r\n', 1),  # carriage return
        AFTER["pyproject.toml"].replace("\n", "\r\n"),  # other line ends
    ],
)
def test_a_stamp_changes_nothing_but_versions(text):
    with pytest.raises(source.ReleaseSourceError, match=r"more than the version in pyproject\.toml"):
        _Repo({"pyproject.toml": text}).check()


def test_a_stamp_of_the_same_version_is_refused():
    with pytest.raises(source.ReleaseSourceError, match="new version"):
        _Repo({"pyproject.toml": BEFORE["pyproject.toml"]}).check("0.9.87")


def test_a_lock_dependency_with_the_old_version_is_not_repinned():
    text = AFTER["uv.lock"].replace('helper"\nversion = "0.9.87"', 'helper"\nversion = "0.9.88"')
    with pytest.raises(source.ReleaseSourceError, match=r"more than the version in uv\.lock"):
        _only("uv.lock", text).check()


def test_a_version_key_found_twice_is_refused():
    before = BEFORE["copier.yml"] * 2
    with pytest.raises(source.ReleaseSourceError, match="not where the release sets it"):
        _only("copier.yml", before.replace("0.9.87", "0.9.88"), {"copier.yml": before}).check()


@pytest.mark.parametrize(
    "row",
    [
        '    "0.9.88": ("ui", "serve"),\r    "x": __import__("os").system("id"),\n',  # the reviewed bypass
        '    "0.9.88": ("ui", "serve"),\x0c    "x": __import__("os").system("id"),\n',
        '    "0.9.88": ("ui", "serve"),\n    "0.9.89": ("ui", "serve"),\n',  # two rows
        '    "0.9.88": ("ui", "other"),\n',  # another command
    ],
)
def test_a_stamp_adds_only_the_new_versions_acceptance_row(row):
    name = "scripts/acceptance/run_acceptance.py"
    text = BEFORE[name].replace('"serve"),\n}', f'"serve"),\n{row}}}')
    with pytest.raises(source.ReleaseSourceError, match="more than the version in scripts/acceptance"):
        _only(name, text).check()


def test_an_acceptance_table_that_already_has_the_row_is_refused():
    name = "scripts/acceptance/run_acceptance.py"
    before = AFTER[name]
    after = before.replace("}\nPROFILE", '    "0.9.88": ("ui", "serve"),\n}\nPROFILE')
    with pytest.raises(source.ReleaseSourceError, match="acceptance table"):
        _only(name, after, {name: before}).check()


@pytest.mark.parametrize(
    "section",
    [
        SECTION.replace("Chat stays put.", "Chat\rstays put."),
        SECTION.replace("Chat stays put.", "Chat\x0cstays put."),
        SECTION.replace("Chat stays put.", "Chat\u2028stays put."),
        SECTION.replace("Chat stays put.", "Chat \u202estays put."),
        SECTION.replace("Chat stays put.", "Chat\x1bstays put."),
        SECTION.replace("0.9.88](", "0.9.89]("),  # another version's heading
        SECTION.replace(URL, "https://example.org/v"),  # another link
        SECTION + f"## [0.9.86]({URL}0.9.86) - 2026-12-11 07:00 UTC\n\n",  # a second release section
        SECTION.rstrip("\n"),  # a section that runs into the next heading
        "Text before the heading.\n\n" + SECTION,
    ],
)
def test_a_changelog_section_is_the_new_versions_plain_text(section):
    text = BEFORE["CHANGELOG.md"].replace("## [0.9.87]", section + "## [0.9.87]")
    with pytest.raises(source.ReleaseSourceError, match="changelog section"):
        _only("CHANGELOG.md", text).check()


@pytest.mark.parametrize(
    "text",
    [
        AFTER["CHANGELOG.md"].replace("Old.", "Rewritten."),  # an old entry changed
        AFTER["CHANGELOG.md"].replace("All notable changes.", "All changes."),  # the header changed
        AFTER["CHANGELOG.md"] + "Appended.\n",  # text added elsewhere
    ],
)
def test_a_changelog_stamp_only_adds_its_section(text):
    with pytest.raises(source.ReleaseSourceError):
        _only("CHANGELOG.md", text).check()


def test_a_release_file_that_is_not_utf8_is_refused():
    with pytest.raises(source.ReleaseSourceError, match="not UTF-8"):
        _only("copier.yml", AFTER["copier.yml"], {"copier.yml": b"\xff" + BEFORE["copier.yml"].encode()}).check()


@pytest.mark.parametrize("change", ["blob", "parent", "encoding", "not-base64", "path"])
def test_content_that_does_not_match_its_commit_is_refused(change):
    repo = _Repo()
    new = repo.commit["files"][0]["sha"]
    parent = repo.records[f"contents/CHANGELOG.md?ref={PARENT}"]
    if change == "blob":
        repo.records[f"git/blobs/{new}"]["content"] = _b64(b"# Changelog\n")
    if change == "parent":
        parent["content"] = _b64(AFTER["CHANGELOG.md"].encode())
    if change == "encoding":
        repo.records[f"git/blobs/{new}"]["encoding"] = "utf-8"
    if change == "not-base64":
        parent["content"] = "!!"
    if change == "path":
        parent["path"] = "other.md"
    with pytest.raises(source.ReleaseSourceError, match=r"CHANGELOG\.md|release file"):
        repo.check()


@pytest.mark.parametrize("change", ["no-files", "no-stats", "not-a-record", "no-count", "no-sha"])
def test_a_malformed_commit_record_is_refused(change):
    commit = _Repo().commit
    if change == "no-files":
        commit["files"] = None
    if change == "no-stats":
        commit["stats"] = None
    if change == "not-a-record":
        commit["files"].append("pyproject.toml")
    if change == "no-count":
        del commit["files"][0]["changes"]
    if change == "no-sha":
        del commit["files"][0]["sha"]
    with pytest.raises(source.ReleaseSourceError, match="cannot be read"):
        source.check_stamp(commit, "0.9.88", pytest.fail)


STAMP = "c" * 40


def test_the_release_ref_matches_the_tag_when_its_branch_is_at_the_stamp():
    source.check_release_ref({"name": "release/v0.9.88", "commit": {"sha": STAMP}}, "v0.9.88", STAMP)


@pytest.mark.parametrize(
    ("branch", "tag"),
    [
        ({}, "v0.9.88"),
        ({"name": "release/v0.9.88-hotfix", "commit": {"sha": STAMP}}, "v0.9.88"),
        ({"name": "release/v0.9.89", "commit": {"sha": STAMP}}, "v0.9.88"),
        ({"name": "release/v0.9.88", "commit": {"sha": PARENT}}, "v0.9.88"),
        ({"name": "release/v0.9.88", "commit": None}, "v0.9.88"),
        ({"name": "release/0.9.88", "commit": {"sha": STAMP}}, "0.9.88"),
        ({"name": "release/vmain", "commit": {"sha": STAMP}}, "vmain"),
    ],
)
def test_a_missing_lookalike_or_moved_release_branch_is_refused(branch, tag):
    with pytest.raises(source.ReleaseSourceError, match="does not point at the tagged commit"):
        source.check_release_ref(branch, tag, STAMP)


def test_the_rule_needs_only_the_standard_library_so_pypi_release_can_load_it_by_path():
    tree = ast.parse((ROOT / "src/heinzel/heads/_release_source.py").read_text(encoding="utf-8"))
    imported = {
        name.split(".")[0]
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for name in ([alias.name for alias in node.names] if isinstance(node, ast.Import) else [node.module or ""])
    }
    assert imported <= set(__import__("sys").stdlib_module_names)
