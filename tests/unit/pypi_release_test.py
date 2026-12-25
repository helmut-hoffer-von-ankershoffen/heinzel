"""Only complete core distributions cross the isolated PyPI publishing boundary."""

import ast
import hashlib
import importlib.util
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

import pytest
import yaml

from heinzel.testing import scaled
from tests._mac_runner import RELEASE_HOSTED_OR_SELF_HOSTED

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("pypi_release", ROOT / "scripts/pypi_release.py")
assert SPEC is not None
assert SPEC.loader is not None
release = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(release)
VERSION = "1.2.3"
COMMIT = "a" * 40


@pytest.fixture
def artifacts(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    wheel = dict.fromkeys(release.REQUIRED, b"payload")
    wheel[release.NOTIFIER] = b"\xca\xfe\xba\xbepayload"
    wheel[f"heinzel-{VERSION}.dist-info/METADATA"] = b"Name: heinzel\nVersion: 1.2.3\n"
    wheel[f"heinzel-{VERSION}.dist-info/entry_points.txt"] = (
        b"[console_scripts]\nheinzel = _heinzel_launcher:main\nhz = _heinzel_launcher:cli\n"
        b"hz-install = _heinzel_launcher:install\n[pytest11]\nheinzel = heinzel.testing\n"
    )
    source = {
        f"heinzel-{VERSION}/src/{name}": b"payload" for name in release.REQUIRED if name != "heinzel/CHANGELOG.md"
    }
    source[f"heinzel-{VERSION}/CHANGELOG.md"] = b"Changes"
    source[f"heinzel-{VERSION}/PKG-INFO"] = b"Name: heinzel\nVersion: 1.2.3\n"
    source[f"heinzel-{VERSION}/pyproject.toml"] = b'[project]\nname="heinzel"\nversion="1.2.3"\n'

    def write(
        *,
        wheel_changes=None,
        source_changes=None,
        notifier_mode=stat.S_IFREG | 0o755,
        launcher_mode=stat.S_IFREG | 0o644,
        source_launcher_symlink=False,
    ):
        for names, changes in ((wheel, wheel_changes), (source, source_changes)):
            for name, value in (changes or {}).items():
                if value is None:
                    names.pop(name, None)
                else:
                    names[name] = value
        with zipfile.ZipFile(dist / f"heinzel-{VERSION}-py3-none-any.whl", "w") as archive:
            for name, value in wheel.items():
                info = zipfile.ZipInfo(name)
                mode = (
                    notifier_mode
                    if name == release.NOTIFIER
                    else launcher_mode
                    if name == "_heinzel_launcher.py"
                    else stat.S_IFREG | 0o644
                )
                info.external_attr = mode << 16
                archive.writestr(info, value)
        with tarfile.open(dist / f"heinzel-{VERSION}.tar.gz", "w:gz") as archive:
            for name, value in source.items():
                info = tarfile.TarInfo(name)
                if source_launcher_symlink and name == f"heinzel-{VERSION}/src/_heinzel_launcher.py":
                    info.type = tarfile.SYMTYPE
                    info.linkname = "other.py"
                    archive.addfile(info)
                    continue
                info.size = len(value)
                archive.addfile(info, io.BytesIO(value))
        return dist

    return write


def test_complete_core_artifacts_have_exact_identity_and_sha256_manifest(artifacts):
    dist = artifacts()
    manifest = release.verify_artifacts(dist, "v1.2.3", COMMIT)
    assert manifest == {
        "schema": 1,
        "project": "heinzel",
        "version": VERSION,
        "commit": COMMIT,
        "files": {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(dist.iterdir())},
    }


@pytest.mark.parametrize(
    "entries",
    [
        b"[console_scripts]\nhz = heinzel.heads.cli:main\n",
        b"[console_scripts]\nhz = _heinzel_launcher:cli\nheinzel = _heinzel_launcher:main\n",
        b"[console_scripts]\nhz = _heinzel_launcher:cli\nheinzel = _heinzel_launcher:main\nhz-install = wrong:target\n",
        (
            b"[console_scripts]\nhz = _heinzel_launcher:cli\nhz = _heinzel_launcher:cli\n"
            b"heinzel = _heinzel_launcher:main\nhz-install = _heinzel_launcher:install\n"
        ),
        (
            b"[pytest11]\nhz = _heinzel_launcher:cli\nheinzel = _heinzel_launcher:main\n"
            b"hz-install = _heinzel_launcher:install\n"
        ),
        (
            b"[DEFAULT]\nhz = _heinzel_launcher:cli\nheinzel = _heinzel_launcher:main\n"
            b"hz-install = _heinzel_launcher:install\n[console_scripts]\n"
        ),
    ],
)
def test_wrong_missing_duplicate_or_misplaced_console_scripts_are_refused(artifacts, entries):
    dist = artifacts(wheel_changes={f"heinzel-{VERSION}.dist-info/entry_points.txt": entries})
    with pytest.raises(release.ReleaseError, match="console scripts"):
        release.verify_artifacts(dist, "v1.2.3", COMMIT)


def test_empty_launcher_payload_is_refused(artifacts):
    dist = artifacts(wheel_changes={"_heinzel_launcher.py": b""})
    with pytest.raises(release.ReleaseError, match="empty"):
        release.verify_artifacts(dist, "v1.2.3", COMMIT)


def test_symlink_launcher_payload_is_refused(artifacts):
    dist = artifacts(launcher_mode=stat.S_IFLNK | 0o777)
    with pytest.raises(release.ReleaseError, match="regular"):
        release.verify_artifacts(dist, "v1.2.3", COMMIT)


def test_empty_source_launcher_is_refused(artifacts):
    dist = artifacts(source_changes={f"heinzel-{VERSION}/src/_heinzel_launcher.py": b""})
    with pytest.raises(release.ReleaseError, match="nonempty"):
        release.verify_artifacts(dist, "v1.2.3", COMMIT)


def test_symlink_source_launcher_is_refused(artifacts):
    dist = artifacts(source_launcher_symlink=True)
    with pytest.raises(release.ReleaseError, match="regular"):
        release.verify_artifacts(dist, "v1.2.3", COMMIT)


def test_missing_source_launcher_is_refused(artifacts):
    dist = artifacts(source_changes={f"heinzel-{VERSION}/src/_heinzel_launcher.py": None})
    with pytest.raises(release.ReleaseError, match="incomplete"):
        release.verify_artifacts(dist, "v1.2.3", COMMIT)


@pytest.mark.parametrize("missing", release.REQUIRED)
def test_missing_wheel_payload_is_refused(artifacts, missing):
    dist = artifacts(wheel_changes={missing: None})
    with pytest.raises(release.ReleaseError, match="lacks"):
        release.verify_artifacts(dist, "v1.2.3", COMMIT)


@pytest.mark.parametrize(
    "metadata",
    [
        b"Name: other\nVersion: 1.2.3\n",
        b"Name: heinzel\nVersion: 1.2.4\n",
        b"Name: heinzel\nName: other\nVersion: 1.2.3\n",
    ],
)
def test_mismatched_or_ambiguous_metadata_is_refused(artifacts, metadata):
    dist = artifacts(wheel_changes={f"heinzel-{VERSION}.dist-info/METADATA": metadata})
    with pytest.raises(release.ReleaseError, match="metadata"):
        release.verify_artifacts(dist, "v1.2.3", COMMIT)


@pytest.mark.parametrize("mode", [stat.S_IFREG | 0o644, stat.S_IFLNK | 0o755])
def test_notifier_must_be_a_real_executable_payload(artifacts, mode):
    dist = artifacts(notifier_mode=mode)
    with pytest.raises(release.ReleaseError, match=r"regular|executable"):
        release.verify_artifacts(dist, "v1.2.3", COMMIT)


def test_notifier_placeholder_is_refused(artifacts):
    dist = artifacts(wheel_changes={release.NOTIFIER: b"not a binary"})
    with pytest.raises(release.ReleaseError, match="universal"):
        release.verify_artifacts(dist, "v1.2.3", COMMIT)


def test_incomplete_sdist_is_refused(artifacts):
    dist = artifacts(source_changes={f"heinzel-{VERSION}/src/heinzel/heads/web/static/index.html": None})
    with pytest.raises(release.ReleaseError, match="incomplete"):
        release.verify_artifacts(dist, "v1.2.3", COMMIT)


def test_unpublished_plugin_or_extra_file_cannot_enter_the_upload(artifacts):
    dist = artifacts()
    (dist / "heinzel-harbor-1.2.3.whl").write_bytes(b"plugin")
    with pytest.raises(release.ReleaseError, match="only one core"):
        release.verify_artifacts(dist, "v1.2.3", COMMIT)


MALFORMED_CANDIDATES = ["v1.2.3rc0", "v1.2.3RC1", "v1.2.3rc01", "v1.2.3rc", "v1.2rc1", "v1.2.3.dev1", "v1.2.3-rc1"]


@pytest.mark.parametrize(
    "tag", ["main", "v01.2.3", "v1.2.3;echo unsafe", "refs/tags/v1.2.3", "v1.2.3a1", *MALFORMED_CANDIDATES]
)
def test_only_exact_final_or_release_candidate_tags_are_allowed(tag):
    with pytest.raises(release.ReleaseError, match="genuine release tag"):
        release.version_for(tag)
    with pytest.raises(release.ReleaseError, match="genuine release tag"):
        release.is_candidate(tag)


@pytest.mark.parametrize(("tag", "candidate"), [("v1.2.3", False), ("v1.2.3rc1", True), ("v1.2.30rc12", True)])
def test_a_release_candidate_tag_is_named_exactly_and_known_as_one(tag, candidate):
    assert release.version_for(tag) == tag[1:]
    assert release.exact_tag(tag) == tag
    assert release.is_candidate(tag) is candidate


@pytest.mark.parametrize("pattern", ["v{}.2.3", "v1.{}.3", "v1.2.{}", "v1.2.3rc{}"])
def test_checkout_refuses_oversized_release_numbers_before_reading_git(pattern):
    previous = sys.get_int_max_str_digits()
    try:
        sys.set_int_max_str_digits(4300)
        tag = pattern.format("9" * 4301)
        with pytest.raises(release.ReleaseError, match="too many digits"):
            release.main(["checkout", tag])
    finally:
        sys.set_int_max_str_digits(previous)


def test_the_checkout_command_takes_the_tag_and_an_optional_root(monkeypatch, capsys, tmp_path):
    seen = []
    monkeypatch.setattr(release, "verify_checkout", lambda root, tag: seen.append((root, tag)) or "a" * 40)
    (tmp_path / "release").mkdir()
    monkeypatch.chdir(tmp_path)
    assert release.main(["checkout", "v1.2.3"]) == 0
    assert release.main(["checkout", "v1.2.3", "release"]) == 0
    assert seen == [(release.ROOT, "v1.2.3"), (tmp_path.resolve() / "release", "v1.2.3")]
    assert capsys.readouterr().out == f"commit={'a' * 40}\n" * 2
    unknown = (["checkout", "--on-main"], ["checkout", "v1.2.3", "--on-main", "a"])
    for arguments in ([], ["checkout"], ["checkout", "v1.2.3", "a", "b"], ["promote", "v1.2.3"], *unknown):
        assert release.main(arguments) == 2
    assert "Usage: pypi_release.py checkout TAG [ROOT] [--on-main]" in capsys.readouterr().err


def test_the_source_check_loads_on_the_oldest_python_a_runner_may_have():
    """The workflows run it with the runner's own python3 before any tooling: macOS ships Python 3.9."""
    for script in ("scripts/pypi_release.py", "src/heinzel/heads/_release_source.py"):
        source = (ROOT / script).read_text(encoding="utf-8")
        ast.parse(source, feature_version=(3, 9))


def test_the_source_check_loads_without_a_toml_parser(monkeypatch):
    monkeypatch.setitem(sys.modules, "tomllib", None)  # as on Python before 3.11: the import fails
    spec = importlib.util.spec_from_file_location("pypi_release_old_python", ROOT / "scripts/pypi_release.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.tomllib is None
    assert module.project_identity('name = "heinzel"\nversion = "1.2.3"\n') == ("heinzel", "1.2.3")


@pytest.mark.parametrize(
    ("text", "identity"),
    [
        ('[project]\nname = "heinzel"\nversion = "1.2.3"\n', ("heinzel", "1.2.3")),
        ('[project]\nname = "other"\nversion = "1.2.3"\n', None),
        ('[project]\nversion = "1.2.3"\nname = "heinzel"\n', None),
        ('[project]\nname = "heinzel"\nversion = "1.2.3"\n[x]\nname = "heinzel"\nversion = "9.9.9"\n', None),
    ],
)
def test_without_a_toml_parser_the_project_identity_is_read_from_its_one_exact_line_pair(monkeypatch, text, identity):
    monkeypatch.setattr(release, "tomllib", None)
    if identity:
        assert release.project_identity(text) == identity
    else:
        with pytest.raises(release.ReleaseError, match="name/version disagree"):
            release.project_identity(text)


@pytest.mark.parametrize("path", ["..", "../release", "/", "release/../..", "link"])
@pytest.mark.parametrize("command", ["checkout", "promote", "source", "producer", "artifacts"])
def test_a_path_argument_outside_the_working_directory_is_refused(monkeypatch, tmp_path, command, path):
    work = tmp_path / "work"
    work.mkdir()
    (work / "link").symlink_to(tmp_path)  # a link out of the working directory is judged by where it leads
    monkeypatch.chdir(work)
    for name in ("verify_checkout", "promote", "verify_source", "producer_manifest", "verify_artifacts"):
        monkeypatch.setattr(release, name, lambda *_: pytest.fail("reached with a path outside"))
    arguments = {"checkout": [path], "promote": [path], "source": [path]}.get(
        command, ["a" * 40, path, "manifest.json"]
    )
    with pytest.raises(release.ReleaseError, match="must lie in the working directory"):
        release.main([command, "v1.2.3", *arguments])


@pytest.mark.parametrize("command", ["checkout", "promote", "source", "producer", "artifacts"])
@pytest.mark.parametrize("tag", ["main", "v1.2.3rc01", "v1.2.3rc0", "v01.2.3", "--repo=x", "v1.2.3 --jq"])
def test_every_command_refuses_a_tag_that_is_not_exact_before_anything_runs(monkeypatch, tmp_path, command, tag):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "release.json").write_text("{}")
    for name in ("verify_checkout", "promote", "verify_source", "producer_manifest", "verify_artifacts"):
        monkeypatch.setattr(release, name, lambda *_: pytest.fail("reached with an inexact tag"))
    arguments = {"checkout": [], "promote": ["."], "source": ["release.json"]}.get(command, ["a" * 40, ".", "m.json"])
    with pytest.raises(release.ReleaseError, match="genuine release tag"):
        release.main([command, tag, *arguments])


def test_the_manifest_commands_write_inside_the_working_directory(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "dist").mkdir()
    seen = []
    monkeypatch.setattr(release, "producer_manifest", lambda *arguments: seen.append(arguments) or {"producer": 1})
    monkeypatch.setattr(release, "verify_artifacts", lambda *arguments: seen.append(arguments) or {"schema": 1})
    assert release.main(["producer", "v1.2.3", "a" * 40, "dist", "dist/manifest.json"]) == 0
    assert json.loads((tmp_path / "dist/manifest.json").read_text()) == {"producer": 1}
    assert release.main(["artifacts", "v1.2.3", "a" * 40, "dist", "artifacts.json"]) == 0
    assert json.loads((tmp_path / "artifacts.json").read_text()) == {"schema": 1}
    assert seen == [((tmp_path / "dist").resolve(), "v1.2.3", "a" * 40)] * 2


def workflow():
    return yaml.safe_load((ROOT / ".github/workflows/pypi.yml").read_text())


def test_uv_build_helper_is_removed_before_strict_artifact_verification(artifacts):
    dist = artifacts()
    (dist / ".gitignore").write_text("*", encoding="utf-8")
    steps = yaml.safe_load((ROOT / ".github/workflows/publish.yml").read_text())["jobs"]["publish"]["steps"]
    build = next(index for index, step in enumerate(steps) if step.get("run", "").startswith("make build"))
    verify = next(index for index, step in enumerate(steps) if "pypi_release.py producer" in step.get("run", ""))
    attest = next(index for index, step in enumerate(steps) if step.get("id") == "attest")
    assert build < verify < attest
    assert steps[verify]["run"].index("make pypi-clean-build-marker") < steps[verify]["run"].index(
        "pypi_release.py producer"
    )
    subprocess.run(
        ["make", "pypi-clean-build-marker", f"PYPI_DIST={dist}"],
        cwd=ROOT,
        check=True,
        capture_output=True,
        timeout=scaled(30),
    )
    assert not (dist / ".gitignore").exists()
    manifest = release.verify_artifacts(dist, "v1.2.3", COMMIT)
    assert set(manifest["files"]) == {f"heinzel-{VERSION}-py3-none-any.whl", f"heinzel-{VERSION}.tar.gz"}


def test_oidc_authority_is_isolated_from_all_build_and_checkout_steps():
    spec = workflow()
    assert spec["permissions"] == {}
    assert spec[True] == {"workflow_dispatch": None}  # YAML1.1 represents GitHub's 'on' as True.
    assert spec["concurrency"]["cancel-in-progress"] is False
    jobs = spec["jobs"]
    assert set(jobs) == {"verify", "publish"}
    verifier = jobs["verify"]
    assert verifier["permissions"] == {"contents": "read", "actions": "read", "attestations": "read"}
    checkout = next(step for step in verifier["steps"] if step.get("uses", "").startswith("actions/checkout@"))
    assert checkout["with"]["ref"] == "refs/tags/${{ github.ref_name }}"
    assert checkout["with"]["persist-credentials"] is False
    commands = "\n".join(step.get("run", "") for step in verifier["steps"])
    assert "pypi_release.py promote" in commands
    assert "check_confidentiality.py --require" in commands
    assert "make licenses" in commands
    assert all(command not in commands for command in ("make notifier", "make build", "uv build", "scripts/build.py"))
    publisher = jobs["publish"]
    assert publisher["permissions"] == {"id-token": "write"}
    assert publisher["environment"]["name"] == "pypi"
    assert publisher["needs"] == "verify"
    assert all("refs/tags/v" in job["if"] and release.REPOSITORY in job["if"] for job in jobs.values())
    assert not any(step.get("uses", "").startswith("actions/checkout") for step in publisher["steps"])
    upload = publisher["steps"][-1]
    assert upload["uses"] == "pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086"
    assert upload["with"] == {
        "packages-dir": "release-artifacts/dist",
        "attestations": True,
        "skip-existing": False,
        "verify-metadata": True,
    }


@pytest.mark.parametrize("change", [None, "bytes", "commit", "extra", "symlink"])
def test_publish_job_rechecks_identity_and_bytes_without_project_code(artifacts, tmp_path, monkeypatch, change):
    dist = artifacts()
    manifest = release.verify_artifacts(dist, "v1.2.3", COMMIT)
    root = tmp_path / "release-artifacts"
    root.mkdir()
    dist.rename(root / "dist")
    if change == "bytes":
        next((root / "dist").glob("*.whl")).write_bytes(b"modified")
    elif change == "commit":
        manifest["commit"] = "b" * 40
    elif change == "extra":
        (root / "dist/other.whl").write_bytes(b"extra")
    elif change == "symlink":
        wheel = next((root / "dist").glob("*.whl"))
        outside = tmp_path / "outside.whl"
        wheel.rename(outside)
        wheel.symlink_to(outside)
    (root / "artifact-manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setenv("RELEASE_TAG", "v1.2.3")
    monkeypatch.setenv("SOURCE_COMMIT", COMMIT)
    steps = workflow()["jobs"]["publish"]["steps"]
    script = next(step["run"] for step in steps if "run" in step).split("\n", 1)[1].removesuffix("PY\n")
    # Run the exact standard-library verification used in the credentialed job, not a matching reimplementation.
    monkeypatch.chdir(tmp_path)
    if change is None:
        exec(compile(script, "<publish-manifest-verifier>", "exec"), {})  # noqa: S102 - exercise the exact trusted workflow verifier
    else:
        with pytest.raises(SystemExit):
            exec(compile(script, "<publish-manifest-verifier>", "exec"), {})  # noqa: S102 - exercise the exact trusted workflow verifier


@pytest.mark.parametrize(
    ("version", "staged", "accepted"),
    [
        ("1.2.3rc1", (".whl",), True),
        ("1.2.3rc1", (".whl", ".tar.gz"), False),  # a candidate's sdist never reaches PyPI
        ("1.2.3rc1", (".tar.gz",), False),
        ("1.2.3", (".whl", ".tar.gz"), True),
        ("1.2.3", (".whl",), False),
    ],
)
def test_the_publish_job_uploads_a_candidates_wheel_alone_and_a_finals_pair(
    tmp_path, monkeypatch, version, staged, accepted
):
    files = {f"heinzel-{version}-py3-none-any.whl": b"wheel", f"heinzel-{version}.tar.gz": b"source"}
    dist = tmp_path / "release-artifacts" / "dist"
    dist.mkdir(parents=True)
    for name, data in files.items():
        if name.endswith(staged):
            (dist / name).write_bytes(data)
    manifest = {
        "schema": 1,
        "project": "heinzel",
        "version": version,
        "commit": COMMIT,
        "files": {name: hashlib.sha256(data).hexdigest() for name, data in files.items()},
    }
    (dist.parent / "artifact-manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setenv("RELEASE_TAG", f"v{version}")
    monkeypatch.setenv("SOURCE_COMMIT", COMMIT)
    monkeypatch.chdir(tmp_path)
    steps = workflow()["jobs"]["publish"]["steps"]
    script = next(step["run"] for step in steps if "run" in step).split("\n", 1)[1].removesuffix("PY\n")
    program = compile(script, "<publish-manifest-verifier>", "exec")
    if accepted:
        exec(program, {})  # noqa: S102 - exercise the exact trusted workflow verifier
    else:
        with pytest.raises(SystemExit, match="Unexpected or missing publishing artifacts"):
            exec(program, {})  # noqa: S102 - exercise the exact trusted workflow verifier


@pytest.fixture
def promotion(artifacts, monkeypatch):
    directory = artifacts()
    manifest = release.verify_artifacts(directory, "v1.2.3", COMMIT)
    producer = {
        "run_id": 123,
        "attempt": 1,
        "source_ref": "refs/heads/main",
        "workflow": ".github/workflows/release-tag.yml",
    }
    manifest["producer"] = producer
    (directory / "artifact-manifest.json").write_text(json.dumps(manifest))
    published = {
        "assets": [
            {
                "name": path.name,
                "id": index + 1,
                "digest": f"sha256:{hashlib.sha256(path.read_bytes()).hexdigest()}",
                "browser_download_url": f"https://github.com/{release.REPOSITORY}/releases/download/v1.2.3/{path.name}",
            }
            for index, path in enumerate(sorted(directory.iterdir()))
        ]
    }
    run = {
        "id": 123,
        "run_attempt": 1,
        "repository": {"full_name": release.REPOSITORY},
        "head_sha": COMMIT,
        "path": producer["workflow"],
        "head_branch": "main",
        "event": "push",
        "status": "completed",
        "conclusion": "success",
    }
    branch = {"name": "main", "protected": True}
    calls = []

    def gh(*args):
        calls.append(args)
        if args[0] == "api":
            if "/releases/tags/" in args[1]:
                return published
            return branch if args[1].endswith("/branches/main") else run
        path = Path(args[2])
        assert args[0:2] == ("attestation", "verify")
        assert args[3:] == (
            "--repo",
            release.REPOSITORY,
            "--signer-workflow",
            f"{release.REPOSITORY}/.github/workflows/publish.yml",
            "--signer-digest",
            COMMIT,
            "--source-digest",
            COMMIT,
            "--source-ref",
            producer["source_ref"],
            "--deny-self-hosted-runners",
            "--format",
            "json",
        )
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        return [
            {
                "verificationResult": {
                    "signature": {
                        "certificate": {
                            "runInvocationURI": f"https://github.com/{release.REPOSITORY}/actions/runs/123/attempts/1",
                            "buildConfigURI": f"https://github.com/{release.REPOSITORY}/{producer['workflow']}@{producer['source_ref']}",
                            "buildConfigDigest": COMMIT,
                            "runnerEnvironment": "github-hosted",
                        }
                    },
                    "verifiedTimestamps": ["verified"],
                    "statement": {
                        "predicateType": "https://slsa.dev/provenance/v1",
                        "subject": [{"name": path.name, "digest": {"sha256": digest}}],
                        "predicate": {
                            "buildDefinition": {
                                "externalParameters": {
                                    "workflow": {
                                        "repository": f"https://github.com/{release.REPOSITORY}",
                                        "path": producer["workflow"],
                                        "ref": producer["source_ref"],
                                    }
                                },
                                "internalParameters": {"github": {"runner_environment": "github-hosted"}},
                            },
                            "runDetails": {
                                "metadata": {
                                    "invocationId": f"https://github.com/{release.REPOSITORY}/actions/runs/123/attempts/1"
                                }
                            },
                        },
                    },
                }
            }
        ]

    monkeypatch.setattr(release, "_gh", gh)
    monkeypatch.setattr(release, "verify_source", lambda *args: COMMIT)
    monkeypatch.setattr(release, "verify_remote_tag", lambda *args: None)
    return directory, manifest, published, run, branch, calls, gh


def test_promotes_only_the_original_signed_bytes_without_a_build(promotion):
    directory, manifest, _, _, _, calls, _ = promotion
    release.promote(directory, "v1.2.3")
    assert release.verify_artifacts(directory / "dist", "v1.2.3", COMMIT) == {
        key: value for key, value in manifest.items() if key != "producer"
    }
    assert len([call for call in calls if call[0] == "attestation"]) == 3
    assert all(call[0] in {"api", "attestation"} for call in calls)


def test_a_candidates_sdist_is_verified_with_the_rest_and_kept_out_of_the_upload(promotion, monkeypatch):
    directory, _, _, _, _, calls, _ = promotion
    monkeypatch.setattr(release, "is_candidate", lambda tag: True)
    release.promote(directory, "v1.2.3")
    assert [path.name for path in (directory / "dist").iterdir()] == [f"heinzel-{VERSION}-py3-none-any.whl"]
    assert (directory / f"heinzel-{VERSION}.tar.gz").is_file()
    assert len([call for call in calls if call[0] == "attestation"]) == 3


def test_names_and_refs_of_a_release_are_computed_and_never_the_manifests_words():
    for ref in ("refs/heads/main", "refs/tags/v1.2.3"):
        assert release.source_ref({"producer": {"source_ref": ref}}, "v1.2.3") == ref
    for ref in ("refs/tags/v1.2.4", "refs/heads/topic", "--repo=other/repo", None):
        with pytest.raises(release.ReleaseError, match="another ref than main or its own tag"):
            release.source_ref({"producer": {"source_ref": ref}}, "v1.2.3")
    assert release.core_files("v1.2.3") == ("heinzel-1.2.3-py3-none-any.whl", "heinzel-1.2.3.tar.gz")
    with pytest.raises(release.ReleaseError):
        release.core_files("v1.2.3/../x")


def test_only_a_final_uploads_its_source_distribution():
    assert release.upload_names("v1.2.3rc4") == {"heinzel-1.2.3rc4-py3-none-any.whl"}
    assert release.upload_names("v1.2.3") == {"heinzel-1.2.3-py3-none-any.whl", "heinzel-1.2.3.tar.gz"}


@pytest.mark.parametrize(
    "change",
    ["run", "attempt", "source", "workflow", "repository", "status", "conclusion", "ref", "event", "protected"],
)
def test_wrong_or_unfinished_official_producer_fails_closed(promotion, change):
    directory, _, _, run, branch, _, _ = promotion
    if change == "protected":
        branch["protected"] = False
    else:
        key, value = {
            "run": ("id", 124),
            "attempt": ("run_attempt", 2),
            "source": ("head_sha", "b" * 40),
            "workflow": ("path", ".github/workflows/dev-build.yml"),
            "repository": ("repository", {"full_name": "other/repo"}),
            "status": ("status", "in_progress"),
            "conclusion": ("conclusion", "failure"),
            "ref": ("head_branch", "other"),
            "event": ("event", "pull_request"),
        }[change]
        run[key] = value
    with pytest.raises(release.ReleaseError, match="producer"):
        release.promote(directory, "v1.2.3")
    assert not (directory / "dist").exists()


@pytest.mark.parametrize("change", ["missing", "duplicate", "digest", "url", "bytes", "symlink", "tag", "manifest"])
def test_missing_substituted_or_changed_release_assets_fail_closed(promotion, change, tmp_path):
    directory, manifest, published, _, _, _, _ = promotion
    asset = published["assets"][0]
    if change == "missing":
        published["assets"].pop(0)
    elif change == "duplicate":
        published["assets"].append(dict(asset))
    elif change in {"digest", "url"}:
        asset["digest" if change == "digest" else "browser_download_url"] = "substituted"
    elif change == "tag":
        manifest["version"] = "1.2.4"
        (directory / "artifact-manifest.json").write_text(json.dumps(manifest))
    elif change == "manifest":
        manifest["files"]["../other.whl"] = "b" * 64
        (directory / "artifact-manifest.json").write_text(json.dumps(manifest))
    else:
        path = directory / asset["name"]
        if change == "symlink":
            outside = tmp_path / "outside"
            path.rename(outside)
            path.symlink_to(outside)
        else:
            path.write_bytes(b"changed")
    with pytest.raises(release.ReleaseError):
        release.promote(directory, "v1.2.3")


@pytest.mark.parametrize(
    "change", ["run", "workflow", "subject", "digest", "host", "timestamp", "certificate", "empty"]
)
def test_verified_provenance_requires_exact_subject_and_producer(promotion, monkeypatch, change):
    directory, _, _, _, _, _, gh = promotion

    def changed(*args):
        result = gh(*args)
        if args[0] != "attestation":
            return result
        verified = result[0]["verificationResult"]
        statement = verified["statement"]
        if change == "run":
            statement["predicate"]["runDetails"]["metadata"]["invocationId"] += "0"
        elif change == "workflow":
            statement["predicate"]["buildDefinition"]["externalParameters"]["workflow"]["path"] = "wrong.yml"
        elif change in {"subject", "digest"}:
            statement["subject"][0]["name" if change == "subject" else "digest"] = "wrong"
        elif change == "host":
            statement["predicate"]["buildDefinition"]["internalParameters"]["github"]["runner_environment"] = (
                "self-hosted"
            )
        elif change in {"timestamp", "certificate"}:
            verified["verifiedTimestamps"] = []
            verified["signature"]["certificate"] = {}
        else:
            return []
        return result

    monkeypatch.setattr(release, "_gh", changed)
    with pytest.raises(release.ReleaseError, match="provenance"):
        release.promote(directory, "v1.2.3")


def test_crypto_verification_failure_does_not_stage_any_upload(promotion, monkeypatch):
    directory, _, _, _, _, _, gh = promotion

    def failed(*args):
        if args[0] == "attestation":
            raise subprocess.CalledProcessError(1, args)
        return gh(*args)

    monkeypatch.setattr(release, "_gh", failed)
    with pytest.raises(subprocess.CalledProcessError):
        release.promote(directory, "v1.2.3")
    assert not (directory / "dist").exists()


def test_producer_build_guards_precede_any_tooling_or_attestation():
    jobs = yaml.safe_load((ROOT / ".github/workflows/publish.yml").read_text())["jobs"]
    for name in ("notifier", "publish"):
        steps = jobs[name]["steps"]
        checkout = steps[0]
        assert checkout["with"]["ref"] == "refs/tags/${{ inputs.tag || github.ref_name }}"
        assert checkout["with"]["fetch-depth"] == 0
        guard = steps[1]["run"].splitlines()
        assert guard[0].startswith('test "$(git rev-parse HEAD)" = "$GITHUB_SHA"')
        assert guard[1].startswith('python3 -I scripts/pypi_release.py checkout "$TAG" > /dev/null')
        assert steps[2]["uses"] == "./.github/actions/setup-uv"


def test_desktop_release_assets_share_the_official_core_attestation():
    jobs = yaml.safe_load((ROOT / ".github/workflows/publish.yml").read_text())["jobs"]
    desktop = jobs["desktop"]
    publish = jobs["publish"]
    assert f"github.repository == '{release.REPOSITORY}'" in desktop["if"]
    assert "needs.promote.outputs.promoted != 'true'" in desktop["if"]  # built here only when not promoted
    assert desktop["permissions"] == {"contents": "read"}
    assert desktop["runs-on"] == RELEASE_HOSTED_OR_SELF_HOSTED
    assert desktop["steps"][0]["with"] == {
        "ref": "refs/tags/${{ inputs.tag || github.ref_name }}",
        "fetch-depth": 0,
        "persist-credentials": False,
    }
    guard = desktop["steps"][1]["run"].splitlines()
    assert guard[0].startswith('test "$(git rev-parse HEAD)" = "$GITHUB_SHA"')
    assert guard[1].startswith('python3 -I scripts/pypi_release.py checkout "$TAG" > /dev/null')
    assert desktop["steps"][2]["run"] == "make ci-macos-arm"
    assert desktop["steps"][3]["with"] == {"node-version": "24.19.0", "package-manager-cache": False}
    assert desktop["steps"][4]["with"] == {"version": "12.15.0", "run_install": False}
    assert desktop["steps"][5]["run"] == "make desktop-electron-package"
    assert not any(step.get("run") == "make desktop-swift-package" for step in desktop["steps"])
    swift = jobs["swift-developer-id"]
    assert "swift-developer-id" in publish["needs"]
    assert "needs.swift-developer-id.result == 'success'" in publish["if"]
    assert "desktop" in publish["needs"]
    assert "needs.desktop.result == 'success'" in publish["if"]
    steps = publish["steps"]
    index = next(i for i, step in enumerate(steps) if step.get("id") == "attest-first")  # the first of two attempts
    download, signed_download, bind, attest = steps[index - 3 : index + 1]
    # ADR 0172: Publish binds the notarized Electron archive, signed from the promoted or the tag's built bytes.
    electron = jobs["electron-developer-id"]
    assert download["with"]["name"] == electron["steps"][-1]["with"]["name"] == "electron-developer-id-macos-arm64"
    source = next(step for step in electron["steps"] if (step.get("with") or {}).get("path") == "electron-source")
    assert desktop["steps"][-1]["with"]["name"] in source["with"]["name"]
    assert "promoted-desktop-macos-arm64" in source["with"]["name"]
    assert signed_download["with"]["name"] == swift["steps"][-1]["with"]["name"]
    assert signed_download["with"]["path"] == "signed-desktop"
    assert bind["if"] == f"github.repository == '{release.REPOSITORY}'"
    assert bind["env"]["SOURCE_COMMIT"] == "${{ steps.source.outputs.commit }}"
    assert bind["run"] == "make desktop-bind-signed-release-assets"
    signed_recipe = (
        (ROOT / "Makefile").read_text().split("\ndesktop-bind-signed-release-assets:", 1)[1].split("\n\n", 1)[0]
    )
    assert signed_recipe.index('mv -- "signed-desktop/$$archive"') < signed_recipe.index(
        "$(MAKE) desktop-bind-release-assets"
    )
    recipe = (ROOT / "Makefile").read_text().split("\ndesktop-bind-release-assets:", 1)[1].split("\n\n", 1)[0]
    assert 'for suffix in "" "-swift"' in recipe
    assert recipe.index("jq -e") < recipe.index('mv -- "$$manifest" "desktop-release/$$archive" dist/')
    assert attest["with"]["subject-path"] == "dist/*"


def test_developer_id_signer_waits_for_reviewed_source_and_authorized_artifacts():
    jobs = yaml.safe_load((ROOT / ".github/workflows/publish.yml").read_text())["jobs"]
    desktop = jobs["desktop"]
    guard = desktop["steps"][1]["run"]
    swift = jobs["swift-developer-id"]
    assert f"github.repository == '{release.REPOSITORY}'" in swift["if"]
    assert swift["needs"] == ["promote", "notifier", "desktop"]
    assert "needs.promote.result == 'success' && needs.promote.outputs.reviewed == github.sha" in swift["if"]
    assert "needs.promote.outputs.promoted == 'true'" in swift["if"]
    assert "needs.promote.outputs.promoted == 'false'" in swift["if"]
    assert "needs.notifier.result == 'success' && needs.desktop.result == 'success'" in swift["if"]
    assert jobs["promote"]["outputs"]["reviewed"] == "${{ steps.signing-source.outputs.commit }}"
    assert swift["environment"] == "macos-developer-id"
    assert swift["runs-on"] == RELEASE_HOSTED_OR_SELF_HOSTED
    assert swift["permissions"] == {
        "contents": "read",
        "actions": "read",  # read-only: the signing policy's base rule of a tag run (ADR 0114)
        "pull-requests": "read",
        "statuses": "write",  # the release/<stage> ledger (ADR 0172)
    }
    assert swift["steps"][0]["with"] == desktop["steps"][0]["with"]
    assert swift["steps"][1]["run"] == guard
    sign = next(step for step in swift["steps"] if step.get("id") == "sign")
    assert sign["env"]["HEINZEL_MAC_CERTIFICATE_B64"] == "${{ secrets.HEINZEL_MAC_CERTIFICATE_B64 }}"
    assert "make desktop-swift-sign-release" in sign["run"]
    # iCloud sign-in follows the provisioning profiles, never a hard-coded off (apwe2).
    signing = sign["env"]
    assert "HEINZEL_ICLOUD_SIGN_IN" not in signing
    for name in ("HEINZEL_MAC_APP_PROFILE_B64", "HEINZEL_MAC_WIDGET_PROFILE_B64"):
        assert signing[name] == "${{ secrets." + name + " }}"


@pytest.mark.skipif(sys.platform != "linux", reason="the release asset binding recipe runs on Linux")
@pytest.mark.parametrize("corrupt", [None, "version", "commit", "name", "digest", "size"])
@pytest.mark.parametrize("makelevel", ["0", "1"])
def test_bind_release_assets_checks_swift_manifest_before_attestation(tmp_path, corrupt, makelevel):
    for command in ("make", "sha256sum", "jq"):
        assert shutil.which(command), f"release binding requires {command}"
    staging = tmp_path / "desktop-release"
    staging.mkdir()
    (tmp_path / "dist").mkdir()
    for suffix in ("", "-swift"):
        name = f"heinzel-desktop{suffix}-{VERSION}-darwin-arm64.tar.gz"
        body = f"fictional {suffix} archive".encode()
        (staging / name).write_bytes(body)
        manifest = {
            "schema": 1,
            "version": VERSION,
            "commit": COMMIT,
            "platform": "darwin",
            "arch": "arm64",
            "archive": {"name": name, "sha256": hashlib.sha256(body).hexdigest(), "size": len(body)},
        }
        if suffix and corrupt:
            field = manifest if corrupt in {"version", "commit"} else manifest["archive"]
            field[corrupt if corrupt != "digest" else "sha256"] = 99 if corrupt == "size" else "wrong"
        (staging / f"desktop{suffix}-artifact-manifest.json").write_text(json.dumps(manifest))
    result = subprocess.run(
        ["make", "--no-print-directory", "-f", str(ROOT / "Makefile"), "desktop-bind-release-assets"],
        cwd=tmp_path,
        timeout=scaled(30),
        env={**os.environ, "TAG": f"v{VERSION}", "SOURCE_COMMIT": COMMIT, "MAKELEVEL": makelevel},
        capture_output=True,
        check=False,
    )
    assert (result.returncode == 0) == (corrupt is None), result.stderr.decode()
    assert result.stdout.splitlines() == ([b"true", b"true"] if corrupt is None else [b"true", b"false"])
    swift = tmp_path / "dist" / f"heinzel-desktop-swift-{VERSION}-darwin-arm64.tar.gz"
    assert swift.exists() == (corrupt is None)


def test_core_publication_checks_the_tagged_ui_contract_before_building():
    steps = yaml.safe_load((ROOT / ".github/workflows/publish.yml").read_text())["jobs"]["publish"]["steps"]
    names = [step.get("name") for step in steps]
    index = names.index("Check the Core foreground UI release contract")
    build = next(i for i, step in enumerate(steps) if step.get("run", "").startswith("make build"))
    assert names.index("Check that the tag matches the project version") < index < build
    guard = steps[index]
    assert guard["if"] == f"github.repository == '{release.REPOSITORY}'"
    assert guard["timeout-minutes"] == 1
    assert guard["run"].endswith('python -I scripts/acceptance/run_acceptance.py --check-foreground-ui "${TAG#v}"')


@pytest.mark.parametrize(
    "remote",
    ["", "b" * 40 + "\trefs/tags/v1.2.3", "c" * 40 + "\trefs/tags/v1.2.3\n" + "b" * 40 + "\trefs/tags/v1.2.3^{}"],
)
def test_missing_or_moved_remote_tag_is_refused(monkeypatch, remote):
    monkeypatch.setattr(release, "_git", lambda *args: remote)
    with pytest.raises(release.ReleaseError, match="remote version tag"):
        release.verify_remote_tag(ROOT, "v1.2.3", COMMIT)


def test_annotated_remote_tag_is_compared_by_peeled_commit(monkeypatch):
    monkeypatch.setattr(
        release, "_git", lambda *args: "c" * 40 + "\trefs/tags/v1.2.3\n" + COMMIT + "\trefs/tags/v1.2.3^{}"
    )
    release.verify_remote_tag(ROOT, "v1.2.3", COMMIT)


def test_release_replacement_during_verification_is_refused(promotion, monkeypatch):
    directory, _, _, _, _, _, gh = promotion
    reads = 0

    def changed(*args):
        nonlocal reads
        result = gh(*args)
        if args[0] == "api" and "/releases/tags/" in args[1]:
            reads += 1
            if reads == 2:
                return {**result, "id": 999}
        return result

    monkeypatch.setattr(release, "_gh", changed)
    with pytest.raises(release.ReleaseError, match="changed during promotion"):
        release.promote(directory, "v1.2.3")


def test_download_counter_changes_do_not_substitute_asset_identity(promotion, monkeypatch):
    directory, _, _, _, _, _, gh = promotion
    reads = 0

    def counted(*args):
        nonlocal reads
        result = gh(*args)
        if args[0] == "api" and "/releases/tags/" in args[1]:
            reads += 1
            if reads == 2:
                return {**result, "assets": [{**asset, "download_count": 10} for asset in result["assets"]]}
        return result

    monkeypatch.setattr(release, "_gh", counted)
    release.promote(directory, "v1.2.3")


@pytest.mark.parametrize(
    "change",
    [
        None,
        "GITHUB_REPOSITORY",
        "GITHUB_SHA",
        "GITHUB_REF",
        "GITHUB_WORKFLOW_REF",
        "GITHUB_RUN_ID",
        "GITHUB_RUN_ATTEMPT",
    ],
)
def test_only_an_exact_official_producer_can_create_the_signed_manifest(artifacts, monkeypatch, change):
    directory = artifacts()
    env = {
        "GITHUB_REPOSITORY": release.REPOSITORY,
        "GITHUB_SHA": COMMIT,
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_WORKFLOW_REF": f"{release.REPOSITORY}/.github/workflows/release-tag.yml@refs/heads/main",
        "GITHUB_RUN_ID": "123",
        "GITHUB_RUN_ATTEMPT": "1",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, "wrong" if key == change else value)
    if change is not None:
        with pytest.raises(release.ReleaseError):
            release.producer_manifest(directory, "v1.2.3", COMMIT)
    else:
        manifest = release.producer_manifest(directory, "v1.2.3", COMMIT)
        assert manifest["producer"] == {
            "run_id": 123,
            "attempt": 1,
            "source_ref": "refs/heads/main",
            "workflow": ".github/workflows/release-tag.yml",
        }


def test_promotion_rechecks_even_signed_payload_completeness(promotion):
    directory, manifest, published, _, _, _, _ = promotion
    wheel = directory / f"heinzel-{VERSION}-py3-none-any.whl"
    with zipfile.ZipFile(wheel) as archive:
        entries = [(info, archive.read(info)) for info in archive.infolist() if info.filename != release.NOTIFIER]
    with zipfile.ZipFile(wheel, "w") as archive:
        for info, data in entries:
            archive.writestr(info, data)
    manifest["files"][wheel.name] = hashlib.sha256(wheel.read_bytes()).hexdigest()
    (directory / "artifact-manifest.json").write_text(json.dumps(manifest))
    for asset in published["assets"]:
        asset["digest"] = "sha256:" + hashlib.sha256((directory / asset["name"]).read_bytes()).hexdigest()
    with pytest.raises(release.ReleaseError, match="lacks"):
        release.promote(directory, "v1.2.3")


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("runInvocationURI", f"https://github.com/{release.REPOSITORY}/actions/runs/124/attempts/1"),
        ("runInvocationURI", f"https://github.com/{release.REPOSITORY}/actions/runs/123/attempts/2"),
        ("runInvocationURI", None),
        ("buildConfigURI", f"https://github.com/{release.REPOSITORY}/.github/workflows/wrong.yml@refs/heads/main"),
        (
            "buildConfigURI",
            f"https://github.com/{release.REPOSITORY}/.github/workflows/release-tag.yml@refs/heads/other",
        ),
        ("buildConfigDigest", "b" * 40),
        ("runnerEnvironment", "self-hosted"),
    ],
)
def test_matching_predicate_cannot_substitute_a_different_verified_certificate(promotion, monkeypatch, key, value):
    directory, _, _, _, _, _, gh = promotion

    def substituted(*args):
        proof = gh(*args)
        if args[0] == "attestation":
            proof[0]["verificationResult"]["signature"]["certificate"][key] = value
        return proof

    monkeypatch.setattr(release, "_gh", substituted)
    with pytest.raises(release.ReleaseError, match="provenance"):
        release.promote(directory, "v1.2.3")


def plain_record(*names, prerelease):
    return {
        "tag_name": "v1.2.3",
        "draft": False,
        "prerelease": prerelease,
        "published_at": "2026-12-22T00:00:00Z",
        "html_url": f"https://github.com/{release.REPOSITORY}/releases/tag/v1.2.3",
        "assets": [{"name": name} for name in names],
    }


@pytest.mark.parametrize(
    ("parent", "record", "refusal"),
    [
        ("", plain_record(prerelease=False), None),  # a final cut on main, as before
        ("", plain_record(prerelease=True), "flagged as a pre-release"),
        (COMMIT, plain_record("promotion.json", prerelease=False), None),
        (COMMIT, plain_record(prerelease=True), "still a candidate"),
        (COMMIT, plain_record("promotion.json", prerelease=True), "still a candidate"),
        (COMMIT, plain_record(prerelease=False), "without a promotion"),
    ],
)
def test_a_candidate_under_a_plain_number_reaches_pypi_only_by_its_promotion(monkeypatch, parent, record, refusal):
    monkeypatch.setattr(release, "verify_checkout", lambda *_: COMMIT)
    monkeypatch.setattr(release, "verify_source_rule", lambda *_: parent)
    asked = []
    monkeypatch.setattr(release, "verify_promotion", lambda *given: asked.append(given))
    if refusal is None:
        assert release.verify_source(ROOT, "v1.2.3", record) == COMMIT
        assert asked == ([("v1.2.3", COMMIT, record)] if parent else [])  # a final cut on main has no promotion
    else:
        with pytest.raises(release.ReleaseError, match=refusal):
            release.verify_source(ROOT, "v1.2.3", record)


@pytest.mark.parametrize(
    ("tag", "source_ref", "expected"),
    [
        ("v1.2.3", "refs/tags/v1.2.3", True),  # a promoted candidate
        ("v1.2.3", "refs/heads/main", False),  # a final cut on main
        ("v1.2.3rc1", "refs/tags/v1.2.3rc1", True),
        ("v1.2.3rc1", "refs/heads/main", True),  # an rc is wheel-only wherever it was built
    ],
)
def test_a_promoted_candidate_uploads_its_wheel_alone(tmp_path, monkeypatch, tag, source_ref, expected):
    version = tag[1:]
    names = {f"heinzel-{version}-py3-none-any.whl", *([] if expected else [f"heinzel-{version}.tar.gz"])}
    assert release.upload_names(tag, source_ref) == names
    files = {f"heinzel-{version}-py3-none-any.whl": b"wheel", f"heinzel-{version}.tar.gz": b"source"}
    dist = tmp_path / "release-artifacts/dist"
    dist.mkdir(parents=True)
    manifest = {
        "schema": 1,
        "project": "heinzel",
        "version": version,
        "commit": COMMIT,
        "files": {name: hashlib.sha256(data).hexdigest() for name, data in files.items()},
        "producer": {"source_ref": source_ref},
    }
    (dist.parent / "artifact-manifest.json").write_text(json.dumps(manifest))
    monkeypatch.setenv("RELEASE_TAG", tag)
    monkeypatch.setenv("SOURCE_COMMIT", COMMIT)
    monkeypatch.chdir(tmp_path)
    steps = workflow()["jobs"]["publish"]["steps"]
    script = next(step["run"] for step in steps if "run" in step).split("\n", 1)[1].removesuffix("PY\n")
    program = compile(script, "<publish-manifest-verifier>", "exec")
    wheel, sdist = files
    (dist / wheel).write_bytes(files[wheel])
    if expected:
        exec(program, {})  # noqa: S102 - exercise the exact trusted workflow verifier
        (dist / sdist).write_bytes(files[sdist])
    with pytest.raises(SystemExit, match="Unexpected or missing"):
        exec(program, {})  # noqa: S102 - exercise the exact trusted workflow verifier


def test_a_file_called_promotion_json_is_no_promotion(monkeypatch):
    """The gate reads the record's bytes and asks for the run that wrote them; its operators come from the variable."""
    record = b'{"version": "1.2.3"}'
    asset = {"name": "promotion.json", "digest": f"sha256:{hashlib.sha256(record).hexdigest()}"}
    wheel = {"name": "heinzel-1.2.3-py3-none-any.whl", "digest": "sha256:" + "b" * 64}
    asked = []

    def sibling(name, real=release._sibling):
        module = real(name)
        if name == "release_chain":
            monkeypatch.setattr(module, "fetch", lambda _: record)
        else:

            def promoted_by(_read, _download, content, **about):
                asked.append((content, about))
                if about["operators"] != "owner":
                    message = "no promotion run wrote this"
                    raise module.StageError(message)
                return 7

            monkeypatch.setattr(module, "promoted_by", promoted_by)
        return module

    monkeypatch.setattr(release, "_sibling", sibling)
    monkeypatch.setenv("RELEASE_OPERATORS", "owner")
    assert release.verify_promotion("v1.2.3", COMMIT, {"assets": [asset, wheel]}) == 7
    about = {"version": "1.2.3", "commit": COMMIT, "wheel": "b" * 64, "operators": "owner"}
    assert asked == [(record, about)]
    monkeypatch.delenv("RELEASE_OPERATORS")
    with pytest.raises(release.ReleaseError, match="was not promoted by a promotion run: no promotion run wrote this"):
        release.verify_promotion("v1.2.3", COMMIT, {"assets": [asset, wheel]})
    with pytest.raises(release.ReleaseError, match="differs from its digest"):
        release.verify_promotion("v1.2.3", COMMIT, {"assets": [asset | {"digest": "sha256:" + "c" * 64}, wheel]})
