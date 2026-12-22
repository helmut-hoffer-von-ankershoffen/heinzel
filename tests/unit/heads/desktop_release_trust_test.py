"""Exercise desktop release identity and verification boundaries with fictional bytes."""

import base64
import hashlib
import json
import subprocess

import pytest

from heinzel.heads import _desktop_release as release
from heinzel.heads import _install_channel
from heinzel.kernel import ReleaseSource

pytestmark = pytest.mark.unit
TAG = "v1.2.3"
COMMIT = "a" * 40


@pytest.fixture(autouse=True)
def no_channel_file(monkeypatch):
    """The installer proves the release itself, as without a signed channel file (`desktop_requests_test` has one)."""
    monkeypatch.setattr(_install_channel, "release_source", lambda _settings: ReleaseSource())


def _asset(name="one", identifier=42, digest=None):
    return {"name": name, "id": identifier, "digest": digest or "sha256:" + "b" * 64}


def _release(assets):
    return {"tag_name": TAG, "draft": False, "prerelease": False, "assets": assets}


def test_release_assets_select_exact_published_ids(monkeypatch):
    monkeypatch.setattr(release, "_api", lambda *_: _release([_asset(), _asset("other")]))
    assert release._release_assets(TAG, {"one"}) == {"one": release._AssetIdentity(TAG, 42, "b" * 64)}


@pytest.mark.parametrize(
    "change", ["tag", "draft", "prerelease", "duplicate", "bool-id", "zero-id", "digest", "none", "partial"]
)
def test_release_assets_refuse_ambiguous_or_unpublished_identity(monkeypatch, change):
    payload = _release([_asset()])
    names = {"one"}
    if change == "tag":
        payload["tag_name"] = "v9.0.0"
    if change == "draft":
        payload["draft"] = True
    if change == "prerelease":
        payload["prerelease"] = True
    if change == "duplicate":
        payload["assets"].append(_asset())
    if change == "bool-id":
        payload["assets"][0]["id"] = True
    if change == "zero-id":
        payload["assets"][0]["id"] = 0
    if change == "digest":
        payload["assets"][0]["digest"] = "sha256:bad"
    if change == "none":
        payload["assets"] = []
    if change == "partial":
        names.add("two")
    monkeypatch.setattr(release, "_api", lambda *_: payload)
    with pytest.raises(release.HeinzelError):
        release._release_assets(TAG, names)


@pytest.mark.parametrize("flagged", [True, False])
def test_a_release_candidate_published_as_a_pre_release_provides_its_own_desktop_assets(monkeypatch, flagged):
    """The edge channel installs the candidate's desktop app (18 Dec): `hz app install` refused it as not stable."""
    candidate = "v1.2.3rc4"
    payload = {"tag_name": candidate, "draft": False, "prerelease": flagged, "assets": [_asset()]}
    monkeypatch.setattr(release, "_api", lambda *_: payload)
    assert release._release_assets(candidate, {"one"}) == {"one": release._AssetIdentity(candidate, 42, "b" * 64)}


@pytest.mark.parametrize("flagged", [None, "true", 1])
def test_a_release_candidate_needs_a_published_release_with_a_real_flag(monkeypatch, flagged):
    candidate = "v1.2.3rc4"
    for payload in (
        {"tag_name": candidate, "draft": True, "prerelease": True, "assets": [_asset()]},
        {"tag_name": candidate, "draft": False, "prerelease": flagged, "assets": [_asset()]},
    ):
        monkeypatch.setattr(release, "_api", lambda *_, answer=payload: answer)
        with pytest.raises(release.HeinzelError, match="candidate is not published"):
            release._release_assets(candidate, {"one"})


def _core(source="refs/heads/main", workflow=".github/workflows/release-tag.yml"):
    return release._CoreManifest(
        version="1.2.3",
        commit=COMMIT,
        producer=release._Producer(run_id=123, attempt=1, source_ref=source, workflow=workflow),
    )


def _producer_records():
    return {
        "branches/main": {"protected": True},
        "actions/runs/123/attempts/1": {
            "id": 123,
            "run_attempt": 1,
            "head_sha": COMMIT,
            "path": ".github/workflows/release-tag.yml",
            "head_branch": "main",
            "repository": {"full_name": release.REPOSITORY},
            "event": "push",
            "status": "completed",
            "conclusion": "success",
        },
        f"commits/{TAG}": {"sha": COMMIT},
        f"compare/{COMMIT}...main?per_page=1": {"status": "ahead"},
    }


def test_producer_requires_the_recorded_protected_release(monkeypatch):
    records = _producer_records()
    monkeypatch.setattr(release, "_api", lambda path, *_: records[path])
    release._check_producer(_core(), TAG)


@pytest.mark.parametrize(
    "field",
    [
        "protected",
        "tag",
        "ancestry",
        "run-id",
        "attempt",
        "commit",
        "workflow",
        "branch",
        "repo",
        "event",
        "status",
        "conclusion",
    ],
)
def test_producer_rejects_inconsistent_release_identity(monkeypatch, field):
    records = _producer_records()
    run = records["actions/runs/123/attempts/1"]
    if field == "protected":
        records["branches/main"]["protected"] = False
    if field == "tag":
        records[f"commits/{TAG}"]["sha"] = "bad"
    if field == "ancestry":
        records[f"compare/{COMMIT}...main?per_page=1"]["status"] = "diverged"
    values = {
        "run-id": ("id", 999),
        "attempt": ("run_attempt", 2),
        "commit": ("head_sha", "bad"),
        "workflow": ("path", "other"),
        "branch": ("head_branch", "other"),
        "repo": ("repository", {"full_name": "other"}),
        "event": ("event", "pull_request"),
        "status": ("status", "in_progress"),
        "conclusion": ("conclusion", "failure"),
    }
    if field in values:
        key, value = values[field]
        run[key] = value
    monkeypatch.setattr(release, "_api", lambda path, *_: records[path])
    with pytest.raises(release.HeinzelError, match="protected Core release"):
        release._check_producer(_core(), TAG)


PARENT = "b" * 40
PYPROJECT = b'[project]\nname = "heinzel"\nversion = "{}"\n'
OLD, NEW = PYPROJECT.replace(b"{}", b"1.2.2"), PYPROJECT.replace(b"{}", b"1.2.3")


def _blob(content):
    sha = hashlib.sha1(b"blob %d\0" % len(content) + content, usedforsecurity=False).hexdigest()
    return sha, {"sha": sha, "encoding": "base64", "content": base64.b64encode(content).decode()}


def _stamp_records():
    """GitHub's records of a stamp that only sets the project version from 1.2.2 to 1.2.3."""
    (_, old_blob), (new, new_blob) = _blob(OLD), _blob(NEW)
    return {
        f"contents/pyproject.toml?ref={PARENT}": {"type": "file", "path": "pyproject.toml", **old_blob},
        f"git/blobs/{new}": new_blob,
        "files": [{"filename": "pyproject.toml", "status": "modified", "sha": new, "changes": 2}],
    }


def _branch_records():
    """A release built by Publish on the tag of a release-branch stamp whose parent is on main (ADR 0114)."""
    records = _producer_records()
    records["actions/runs/123/attempts/1"].update(path=".github/workflows/publish.yml", head_branch=TAG)
    stamp = _stamp_records()
    files = stamp.pop("files")
    records.update(stamp)
    records[f"commits/{TAG}"].update(parents=[{"sha": PARENT}], files=files, stats={"total": 2})
    records[f"compare/{COMMIT}...main?per_page=1"]["status"] = "diverged"
    records[f"compare/{PARENT}...main?per_page=1"] = {"status": "ahead"}
    records[f"branches/release/{TAG}"] = {"name": f"release/{TAG}", "commit": {"sha": COMMIT}}
    return records


def _tag_core():
    return _core(source=f"refs/tags/{TAG}", workflow=".github/workflows/publish.yml")


def test_producer_accepts_a_release_branch_stamp_on_main(monkeypatch):
    records = _branch_records()
    monkeypatch.setattr(release, "_api", lambda path, *_: records[path])
    release._check_producer(_tag_core(), TAG)


def test_producer_refuses_a_stamp_whose_parent_is_not_on_main(monkeypatch):
    records = _branch_records()
    records[f"compare/{PARENT}...main?per_page=1"]["status"] = "diverged"
    monkeypatch.setattr(release, "_api", lambda path, *_: records[path])
    with pytest.raises(release.HeinzelError, match="protected Core release"):
        release._check_producer(_tag_core(), TAG)


def test_producer_refuses_a_stamp_that_changes_code(monkeypatch):
    records = _branch_records()
    tagged = records[f"commits/{TAG}"]
    tagged["files"].append({"filename": "src/heinzel/x.py", "status": "modified", "sha": "c" * 40, "changes": 1})
    tagged["stats"]["total"] = 3
    monkeypatch.setattr(release, "_api", lambda path, *_: records[path])
    with pytest.raises(release.HeinzelError, match="not a release file"):
        release._check_producer(_tag_core(), TAG)


def test_producer_refuses_a_stamp_that_hides_code_in_a_release_file(monkeypatch):
    records = _branch_records()
    sha, blob = _blob(NEW.replace(b'"1.2.3"\n', b'"1.2.3"\r__import__("os").system("id")\n'))
    tagged = records[f"commits/{TAG}"]
    tagged["files"][0]["sha"] = sha
    records[f"git/blobs/{sha}"] = blob
    monkeypatch.setattr(release, "_api", lambda path, *_: records[path])
    with pytest.raises(release.HeinzelError, match="more than the version"):
        release._check_producer(_tag_core(), TAG)


def _api_or_missing(records):
    def read(path, *_):
        if path not in records:
            raise release._NotFoundError(path)
        return records[path]

    return read


@pytest.mark.parametrize(
    "branch",
    [
        None,
        {"name": f"release/{TAG}", "commit": {"sha": PARENT}},
        {"name": f"release/{TAG}-x", "commit": {"sha": COMMIT}},
    ],
)
def test_producer_refuses_a_stamp_without_its_release_branch_at_the_tag(monkeypatch, branch):
    records = _branch_records()
    if branch is None:
        del records[f"branches/release/{TAG}"]
    else:
        records[f"branches/release/{TAG}"] = branch
    monkeypatch.setattr(release, "_api", _api_or_missing(records))
    with pytest.raises(release.HeinzelError, match=f"release/{TAG} does not point at the tagged commit"):
        release._check_producer(_tag_core(), TAG)


def test_a_main_build_off_main_is_never_judged_as_a_stamp(monkeypatch):
    records = _branch_records()
    run = records["actions/runs/123/attempts/1"]
    run.update(path=".github/workflows/release-tag.yml", head_branch="main")
    monkeypatch.setattr(release, "_api", lambda path, *_: records[path])
    with pytest.raises(release.HeinzelError, match="protected Core release"):
        release._check_producer(_core(), TAG)


def test_producer_rejects_unofficial_workflow_before_network(monkeypatch):
    monkeypatch.setattr(release, "_api", lambda *_: pytest.fail("network must not be read"))
    with pytest.raises(release.HeinzelError, match="outside the official"):
        release._check_producer(_core(workflow="other"), TAG)


def test_verifier_requires_both_invocation_bindings(monkeypatch, tmp_path):
    invocation = f"https://github.com/{release.REPOSITORY}/actions/runs/123/attempts/1"

    def entry(cert, predicate):
        return [
            {
                "verificationResult": {
                    "signature": {"certificate": {"runInvocationURI": cert}},
                    "statement": {"predicate": {"runDetails": {"metadata": {"invocationId": predicate}}}},
                }
            }
        ]

    def reply(cert, predicate):
        monkeypatch.setattr(
            release,
            "_run_gh",
            lambda *_: subprocess.CompletedProcess([], 0, json.dumps(entry(cert, predicate)).encode(), b""),
        )

    reply(invocation, invocation)
    release._verify("gh", tmp_path / "asset", tmp_path / "proof", _core())
    reply(invocation, "wrong")
    with pytest.raises(release.HeinzelError, match="provenance"):
        release._verify("gh", tmp_path / "asset", tmp_path / "proof", _core())
    reply("wrong", invocation)
    with pytest.raises(release.HeinzelError, match="provenance"):
        release._verify("gh", tmp_path / "asset", tmp_path / "proof", _core())
    split = entry(invocation, "wrong") + entry("wrong", invocation)
    monkeypatch.setattr(
        release,
        "_run_gh",
        lambda *_: subprocess.CompletedProcess([], 0, json.dumps(split).encode(), b""),
    )
    with pytest.raises(release.HeinzelError, match="provenance"):
        release._verify("gh", tmp_path / "asset", tmp_path / "proof", _core())


@pytest.fixture
def fictional_archive(monkeypatch, request):
    version = getattr(request, "param", "1.2.3")
    archive = f"heinzel-desktop-{version}-darwin-arm64.tar.gz"
    body = b"fictional archive bytes"
    core = json.dumps(
        {
            "version": version,
            "commit": COMMIT,
            "producer": {
                "run_id": 123,
                "attempt": 1,
                "source_ref": "refs/heads/main",
                "workflow": ".github/workflows/release-tag.yml",
            },
        }
    ).encode()
    manifest = json.dumps(
        {
            "schema": 1,
            "version": version,
            "commit": COMMIT,
            "platform": "darwin",
            "arch": "arm64",
            "archive": {"name": archive, "size": len(body), "sha256": hashlib.sha256(body).hexdigest()},
        }
    ).encode()
    contents = {
        release.MANIFEST_NAME: manifest,
        release.CORE_MANIFEST_NAME: core,
        release.PROOF_NAME: b"fictional proof",
        archive: body,
    }
    assets = {
        name: release._AssetIdentity(TAG, index, hashlib.sha256(value).hexdigest())
        for index, (name, value) in enumerate(contents.items(), 1)
    }
    calls = []
    monkeypatch.setattr(release.shutil, "which", lambda _: "/fixture/gh")
    monkeypatch.setattr(release, "_release_assets", lambda *_: assets)

    def download(path, _limit, _asset, *_args):
        calls.append(("download", path.name))
        path.write_bytes(contents[path.name])

    monkeypatch.setattr(release, "_download", download)
    monkeypatch.setattr(release, "_verify", lambda _gh, path, _proof, _core: calls.append(("verify", path.name)))
    monkeypatch.setattr(release, "_check_producer", lambda *_: calls.append(("producer", None)))
    return contents, assets, calls


@pytest.mark.parametrize("fictional_archive", ["1.2.3", "1.2.4rc1"], indirect=True, ids=["final", "candidate"])
def test_fetch_archive_verifies_before_and_after_archive_download(fictional_archive, tmp_path):
    contents, _, calls = fictional_archive
    version = json.loads(contents[release.CORE_MANIFEST_NAME])["version"]
    result = release.fetch_archive(version, tmp_path)
    assert result.name == f"heinzel-desktop-{version}-darwin-arm64.tar.gz"
    assert result.read_bytes() == contents[result.name]
    assert calls == [
        ("download", release.MANIFEST_NAME),
        ("download", release.PROOF_NAME),
        ("download", release.CORE_MANIFEST_NAME),
        ("verify", release.CORE_MANIFEST_NAME),
        ("verify", release.MANIFEST_NAME),
        ("producer", None),
        ("download", result.name),
        ("verify", result.name),
    ]


def test_swift_fetch_selects_and_verifies_only_swift_assets(fictional_archive, monkeypatch, tmp_path):
    contents, assets, calls = fictional_archive
    old = "heinzel-desktop-1.2.3-darwin-arm64.tar.gz"
    archive = "heinzel-desktop-swift-1.2.3-darwin-arm64.tar.gz"
    manifest = "desktop-swift-artifact-manifest.json"
    contents[archive] = contents.pop(old)
    payload = json.loads(contents.pop(release.MANIFEST_NAME))
    payload["archive"]["name"] = archive
    contents[manifest] = json.dumps(payload).encode()
    assets.clear()
    assets.update(
        {
            name: release._AssetIdentity(TAG, i, hashlib.sha256(data).hexdigest())
            for i, (name, data) in enumerate(contents.items(), 1)
        }
    )
    requested = []
    monkeypatch.setattr(release, "_release_assets", lambda _tag, names, _reporter: requested.append(names) or assets)
    result = release.fetch_archive("1.2.3", tmp_path, flavor=release.DesktopFlavor.NATIVE)
    assert result.name == archive
    assert result.read_bytes() == contents[archive]
    assert requested == [set(contents), set(contents)]
    assert ("verify", manifest) in calls
    assert ("verify", archive) in calls

    release._desktop_kept.forget()  # a verified release is not asked for again
    payload["archive"]["name"] = old
    contents[manifest] = json.dumps(payload).encode()
    with pytest.raises(release.HeinzelError, match="different artifact"):
        release.fetch_archive("1.2.3", tmp_path, flavor=release.DesktopFlavor.NATIVE)


def test_fetch_archive_rejects_bad_version_and_missing_verifier(monkeypatch, tmp_path):
    with pytest.raises(release.HeinzelError, match="published Heinzel release"):
        release.fetch_archive("v1.2.3", tmp_path)
    monkeypatch.setattr(release.shutil, "which", lambda _: None)
    with pytest.raises(release.HeinzelError, match="Install GitHub CLI"):
        release.fetch_archive("1.2.3", tmp_path)


@pytest.mark.parametrize("failure", ["manifest-version", "archive-digest", "identity-change"])
def test_fetch_archive_rejects_mismatched_artifact(fictional_archive, monkeypatch, tmp_path, failure):
    contents, assets, calls = fictional_archive
    name = "heinzel-desktop-1.2.3-darwin-arm64.tar.gz"
    if failure == "manifest-version":
        contents[release.MANIFEST_NAME] = contents[release.MANIFEST_NAME].replace(b"1.2.3", b"9.9.9", 1)
    if failure == "archive-digest":
        contents[name] = b"X" * len(contents[name])
    if failure == "identity-change":
        modified = dict(assets)
        modified[name] = release._AssetIdentity(TAG, 999, assets[name].sha256)
        responses = iter([assets, modified])
        monkeypatch.setattr(release, "_release_assets", lambda *_: next(responses))
    with pytest.raises(release.HeinzelError):
        release.fetch_archive("1.2.3", tmp_path)
    if failure != "identity-change":
        assert ("verify", name) not in calls


@pytest.mark.parametrize(
    "version", ["0.9.99rc0", "0.9.99RC1", "0.9.99rc01", "0.9.99rc", "0.9.99.dev01", "0.9.99-dev.1", "v0.9.99", "0.9"]
)
def test_desktop_release_versions_are_finals_candidates_and_builds_only(version):
    assert release.VERSION.fullmatch("0.9.99")
    assert release.VERSION.fullmatch("0.9.99rc1")
    assert release.VERSION.fullmatch("0.9.100.dev31")
    assert not release.VERSION.fullmatch(version)


def test_a_candidate_sorts_between_the_previous_final_and_its_own_final():
    ordered = ["0.9.98", "0.9.99.dev2", "0.9.99.dev31", "0.9.99rc1", "0.9.99rc2", "0.9.99rc10", "0.9.99", "0.10.0"]
    assert sorted(ordered, key=release.version_parts) == ordered
    assert len({release.version_parts(version) for version in ordered}) == len(ordered)


@pytest.mark.parametrize(
    ("marker", "published"),
    [
        ({"project": "heinzel", "version": "1.2.3", "accepted": True}, True),
        ({"project": "heinzel", "version": "1.2.3", "accepted": False}, False),
        ({"project": "heinzel", "version": "1.2.4", "accepted": True}, False),
        ("not an object", False),
        (None, False),
    ],
)
def test_a_flagged_plain_number_has_an_app_only_once_it_is_accepted(monkeypatch, marker, published):
    assets = [_asset()] if marker is None else [_asset(), {**_asset(), "name": release.ACCEPTANCE_NAME, "id": 9}]
    payload = {"tag_name": TAG, "draft": False, "prerelease": True, "assets": assets}
    monkeypatch.setattr(release, "_api", lambda *_: payload)
    monkeypatch.setattr(release, "_retrying", lambda *_: json.dumps(marker).encode())
    names = {_asset()["name"]}
    if published:
        assert release._release_assets(TAG, names).keys() == names
    else:
        with pytest.raises(release.HeinzelError, match="not published"):
            release._release_assets(TAG, names)
