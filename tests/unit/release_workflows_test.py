"""Workflow contracts of the CI-only release (ADR 0172): Apple environment allowlist, hold gates, iOS edge."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from heinzel.testing import scaled

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
# The only jobs that may name a signing environment. The environments have no required reviewer, so this list,
# protected main and the policy step are the control (land with the reviewer's removal).
ALLOWED = {
    "macos-developer-id": {
        ("publish.yml", "swift-developer-id"),
        ("publish.yml", "swift-notary-resume"),
        ("publish.yml", "electron-developer-id"),
        ("publish.yml", "electron-notary-resume"),
    },
    "app-store-connect": {("release-ios.yml", "testflight")},
}
# Jobs that write a release surface; each holds at RELEASE_HOLD before its first write.
GATED = {
    ("release-tag.yml", "tag"): "tag",
    ("release-tag.yml", "tail"): "tail",
    ("publish.yml", "swift-developer-id"): "sign-swift",
    ("publish.yml", "swift-notary-resume"): "sign-swift",
    ("publish.yml", "electron-developer-id"): "sign-electron",
    ("publish.yml", "electron-notary-resume"): "sign-electron",
    ("publish.yml", "publish"): "github",
    ("release-tail.yml", "publish"): "tail",
    ("release-tail.yml", "gate-acceptance"): "acceptance",
    ("release-tail.yml", "verdict"): "verdict",
    ("promote.yml", "promote"): "verdict",
    ("promote.yml", "finish"): "pypi",
    ("release-ios.yml", "testflight"): "ios",
    ("release-rerun.yml", "rerun"): "rerun",
}
WRITES = ("secrets.", "git push", "gh release create", "gh workflow run", "rerun-failed-jobs", "release_retag.py")


def _jobs():
    for path in sorted(WORKFLOWS.glob("*.yml")):
        spec = yaml.safe_load(path.read_text(encoding="utf-8"))
        for name, job in (spec.get("jobs") or {}).items():
            yield path.name, name, job


def _environment(job):
    environment = job.get("environment")
    return environment.get("name") if isinstance(environment, dict) else environment


def test_only_the_allowed_jobs_name_a_signing_environment():
    found = {}
    for workflow, name, job in _jobs():
        environment = _environment(job)
        if environment in ALLOWED:
            found.setdefault(environment, set()).add((workflow, name))
    assert found == ALLOWED


@pytest.mark.parametrize(("workflow", "job", "stage"), [(*key, stage) for key, stage in GATED.items()])
def test_every_writing_job_holds_before_its_first_write(workflow, job, stage):
    steps = yaml.safe_load((WORKFLOWS / workflow).read_text(encoding="utf-8"))["jobs"][job]["steps"]
    texts = [str(step.get("run", "")) + str(step.get("env", "")) + str(step.get("with", "")) for step in steps]
    gate = next(index for index, text in enumerate(texts) if f"scripts/release_control.py gate {stage}" in text)
    first_write = next((index for index, text in enumerate(texts) if any(word in text for word in WRITES)), len(texts))
    assert gate < first_write


def test_ios_starts_on_the_published_release_beside_the_tail_with_no_edge_to_or_from_it():
    """ADR 0172: the internal TestFlight build starts at publish; it waits for no tail job and no tail job for it."""
    tail = yaml.safe_load((WORKFLOWS / "release-tail.yml").read_text(encoding="utf-8"))["jobs"]
    ios = tail["ios"]
    assert "needs" not in ios  # not PyPI, compose or acceptance: v0.9.90 waited 38.5 minutes for them
    assert "acceptance" not in ios["if"]
    assert "needs." not in ios["if"]
    assert all("ios" not in job.get("needs", []) for job in tail.values())  # a failed TestFlight run withholds nothing
    # The switch and the tail's own guard stay: only when the owner turned TestFlight on, only a dispatch on main.
    main_dispatch = "github.event_name == 'workflow_dispatch' && github.ref == 'refs/heads/main'"
    assert main_dispatch in tail["publish"]["if"]
    # A release candidate's iOS build is `sm release ios` on the Mini (9z155).
    assert ios["if"] == f"{main_dispatch} && vars.HEINZEL_IOS_TESTFLIGHT == 'true' && !contains(inputs.version, 'rc')"
    checkout, *steps = ios["steps"]
    assert checkout["with"] == {"persist-credentials": False}
    guard, dispatch = (str(step["run"]) for step in steps)
    publish_guard = next(str(s["run"]) for s in tail["publish"]["steps"] if s.get("name") == steps[0]["name"])
    assert guard == publish_guard  # the published release, checked before the dispatch
    assert "artifact-manifest.json" in guard
    assert "select(.isDraft == false) | .assets[].name" in guard  # a draft is not a published release
    stage, only_a_release, start = dispatch.splitlines()
    assert stage == 'stage="$(python3 -I scripts/release_stage.py github "v$VERSION")"'
    assert only_a_release.startswith('if [ "$stage" != release ]; then ')
    assert only_a_release.endswith("exit 0; fi")
    assert start == 'gh workflow run release-ios.yml -R "$GITHUB_REPOSITORY" --ref main -f version="$VERSION"'


@pytest.mark.parametrize(
    ("attributes", "found"),
    [
        ({"name": "Heinzel Internal Auto", "isInternalGroup": True}, "g1"),
        ({"name": "Heinzel Internal Auto", "isInternalGroup": False}, "is not an internal TestFlight group"),
        ({"name": "Heinzel Internal Auto"}, "is not an internal TestFlight group"),
        ({"name": "Friends", "isInternalGroup": True}, "not found"),
    ],
)
def test_the_testflight_tool_takes_its_group_only_by_the_internal_flag(monkeypatch, attributes, found):
    """The build lands before acceptance: the name alone must never select a group that reaches outside testers."""
    import importlib.machinery
    import importlib.util
    import sys
    import types

    monkeypatch.setitem(sys.modules, "jwt", types.ModuleType("jwt"))  # the tool's only third-party import; unused here
    loader = importlib.machinery.SourceFileLoader("testflight_tool", str(ROOT / "apple/scripts/testflight"))
    tool = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    loader.exec_module(tool)
    assert attributes["name"] == tool.GROUP_NAME or found == "not found"
    monkeypatch.setattr(tool, "call", lambda env, method, path: {"data": [{"id": "g1", "attributes": attributes}]})
    if found == "g1":
        assert tool.group_id({}) == "g1"
    else:
        with pytest.raises(SystemExit, match=found):
            tool.group_id({})


def test_release_ios_reaches_the_internal_group_only():
    """Wider distribution (an external group, beta review, the App Store) stays behind ACCEPTED: this path has none."""
    text = "".join(
        (ROOT / path).read_text(encoding="utf-8")
        for path in (
            ".github/workflows/release-ios.yml",
            "apple/scripts/testflight-release",
            "apple/scripts/testflight",
            "scripts/release_testflight.py",
        )
    )
    for wider in ("betaAppReviewSubmissions", "appStoreVersions", "reviewSubmissions", "publicLink", "external"):
        assert wider.lower() not in text.lower(), wider


def test_the_tail_is_reachable_and_compose_never_falls_back_silently():
    tail = yaml.safe_load((WORKFLOWS / "release-tail.yml").read_text(encoding="utf-8"))["jobs"]["publish"]
    assert "workflow_call" not in tail["if"]
    compose = next(step for step in tail["steps"] if step.get("name", "").startswith("Compose"))
    assert "|| echo" not in compose["run"]
    release_tag = yaml.safe_load((WORKFLOWS / "release-tag.yml").read_text(encoding="utf-8"))["jobs"]
    assert release_tag["tail"]["needs"] == ["tag", "publish"]


def test_publish_ships_the_notarized_electron_archive():
    steps = yaml.safe_load((WORKFLOWS / "publish.yml").read_text(encoding="utf-8"))["jobs"]["publish"]["steps"]
    names = [str((step.get("with") or {}).get("name", "")) for step in steps]
    assert "electron-developer-id-macos-arm64" in names
    assert not any("desktop-macos-arm64" in name and "developer-id" not in name for name in names)


def test_publish_attests_once_more_after_a_transparency_log_error_and_never_without_an_attestation():
    """0.9.83: Sigstore's tlog answered 500 and the release waited 20 minutes for a manual rerun."""
    steps = yaml.safe_load((WORKFLOWS / "publish.yml").read_text(encoding="utf-8"))["jobs"]["publish"]["steps"]
    attests = [step for step in steps if str(step.get("uses", "")).startswith("actions/attest-build-provenance@")]
    assert [step.get("id") for step in attests] == ["attest-first", "attest"]
    first, second = attests
    assert first["continue-on-error"] is True
    assert "if" not in first
    assert second["if"] == "steps.attest-first.outcome == 'failure'"
    assert "continue-on-error" not in second  # the last attempt fails the job: no release without an attestation
    assert first["uses"] == second["uses"]
    assert first["with"] == second["with"] == {"subject-path": "dist/*"}
    [release] = [step for step in steps if step.get("name") == "Create the GitHub release"]
    assert steps.index(second) < steps.index(release)
    assert "if" not in release
    assert release["env"]["BUNDLE"] == (
        "${{ steps.attest-first.outputs.bundle-path || steps.attest.outputs.bundle-path }}"
    )
    assert 'cp "$BUNDLE" "dist/provenance.sigstore.json"' in release["run"]  # an empty bundle path fails the step


def test_every_stage_of_the_table_is_posted_by_some_job():
    """Consult 2, 3.3: the ledger covers the tail; release/tail is finished, never left pending."""
    import sys

    sys.path.insert(0, str(ROOT / "scripts"))
    import release_status

    text = "".join(path.read_text(encoding="utf-8") for path in WORKFLOWS.glob("*.yml"))
    missing = [stage for stage in release_status.ORDER if f"release_control.py status {stage} " not in text]
    assert missing == []
    tail = yaml.safe_load((WORKFLOWS / "release-tail.yml").read_text(encoding="utf-8"))["jobs"]
    assert tail["close-tail"]["if"].startswith("${{ always()")
    assert "release_control.py status tail" in str(tail["close-tail"]["steps"])


def test_a_hold_before_acceptance_or_at_the_verdict_never_spends_acceptance():
    tail = yaml.safe_load((WORKFLOWS / "release-tail.yml").read_text(encoding="utf-8"))["jobs"]
    assert tail["acceptance"]["needs"] == ["publish", "gate-acceptance"]
    assert "needs.gate-acceptance.result == 'success'" in tail["acceptance"]["if"]
    gate = next(step for step in tail["verdict"]["steps"] if "gate verdict" in str(step.get("run", "")))
    assert "--wait" in gate["run"]
    wait = int(gate["run"].split("--wait ", 1)[1].split()[0])
    assert tail["verdict"]["timeout-minutes"] * 60 > wait
    assert "release-record.json" in str(tail["verdict"]["steps"])


def test_plugins_hear_of_an_accepted_release_without_risking_it():
    verdict = yaml.safe_load((WORKFLOWS / "release-tail.yml").read_text(encoding="utf-8"))["jobs"]["verdict"]
    steps = verdict["steps"]
    marker = next(index for index, step in enumerate(steps) if step.get("id") == "verdict")
    tell = next(index for index, step in enumerate(steps) if "notify-plugins" in str(step.get("run", "")))
    assert marker < tell
    step = steps[tell]
    assert step["continue-on-error"] is True
    assert "steps.verdict.outcome == 'success'" in step["if"]
    assert "secrets.RELEASE_TOKEN" in step["env"]["RELEASE_TOKEN"]


# ------------------------------------------------------------------ one release source rule (ADR 0114 step 2)

SOURCE_CHECK = "python3 -I scripts/pypi_release.py checkout "
RUN_COMMIT = 'test "$(git rev-parse HEAD)" = "$GITHUB_SHA"'
# Every job that checks out a release tag to build, sign or publish it.
RELEASE_JOBS = [
    ("publish.yml", "promote"),
    ("publish.yml", "notifier"),
    ("publish.yml", "desktop"),
    ("publish.yml", "swift-developer-id"),
    ("publish.yml", "swift-notary-resume"),
    ("publish.yml", "electron-developer-id"),
    ("publish.yml", "electron-notary-resume"),
    ("publish.yml", "publish"),
    ("publish.yml", "tail"),
    ("pypi.yml", "verify"),
    ("release-ios.yml", "testflight"),
]


def _tag_checkouts():
    for workflow, name, job in _jobs():
        if any("refs/tags/" in str(step.get("with", {}).get("ref", "")) for step in job.get("steps", [])):
            yield workflow, name


def test_the_release_jobs_are_exactly_the_jobs_that_check_out_a_release_tag():
    assert sorted(_tag_checkouts()) == sorted(RELEASE_JOBS)


@pytest.mark.parametrize(("workflow", "job"), RELEASE_JOBS)
def test_every_release_job_runs_the_one_source_check_before_any_other_tooling(workflow, job):
    steps = yaml.safe_load((WORKFLOWS / workflow).read_text(encoding="utf-8"))["jobs"][job]["steps"]
    first = next(index for index, step in enumerate(steps) if "run" in step or str(step.get("uses")).startswith("./"))
    assert all(str(step["uses"]).startswith("actions/checkout@") for step in steps[:first])
    lines = [line.strip() for line in steps[first]["run"].splitlines()]
    if workflow == "release-ios.yml":  # main's own script judges the release checkout beside it
        # --on-main: the job has no base rule, so a release-branch stamp never reaches TestFlight from it
        assert lines[0] == SOURCE_CHECK + '"v$VERSION" release --on-main > "$RUNNER_TEMP/release-source"'
        assert [step.get("with", {}).get("path") for step in steps[:first]] == [None, "release"]
        assert "ref" not in steps[0].get("with", {})
    else:  # the script is the checkout's: first it must be this run's own commit
        assert lines[0].startswith(RUN_COMMIT)
        assert lines[1].startswith(SOURCE_CHECK + '"$TAG" > /dev/null')
        assert len(lines) == 2
    # the core repository always runs it; a plugin repository that shares the workflow has no Core release to bind
    assert steps[first].get("if") in {None, "github.repository == 'helmut-hoffer-von-ankershoffen/heinzel'"}
    assert "continue-on-error" not in steps[first]


@pytest.mark.parametrize("workflow", sorted({workflow for workflow, _ in RELEASE_JOBS}))
def test_no_release_workflow_holds_a_source_rule_of_its_own(workflow):
    """No ancestry test and no version pattern in YAML: scripts/pypi_release.py is the one place."""
    text = (WORKFLOWS / workflow).read_text(encoding="utf-8")
    assert "merge-base" not in text
    assert "is-ancestor" not in text
    assert "[1-9][0-9]*" not in text
    assert "=~" not in text


def test_every_job_in_a_publishing_environment_is_behind_the_source_check():
    """The signing jobs run it themselves; the PyPI upload job has no checkout and needs the job that ran it."""
    release = set(RELEASE_JOBS)
    for workflow, name, job in _jobs():
        if _environment(job) in {*ALLOWED, "pypi"}:
            needs = job.get("needs", [])
            needs = [needs] if isinstance(needs, str) else needs
            assert (workflow, name) in release or any((workflow, need) in release for need in needs), (workflow, name)


@pytest.mark.parametrize("job", sorted(name for workflow, name in ALLOWED["macos-developer-id"]))
def test_the_signing_policy_step_can_read_the_base_rule_and_nothing_else(job):
    spec = yaml.safe_load((WORKFLOWS / "publish.yml").read_text(encoding="utf-8"))["jobs"][job]
    step = next(step for step in spec["steps"] if "release_signing_policy.py publish" in str(step.get("run", "")))
    assert step["env"] == {"GH_TOKEN": "${{ github.token }}", "REVIEWED": "${{ needs.promote.outputs.reviewed }}"}
    assert spec["permissions"] == {
        "contents": "read",
        "actions": "read",
        "pull-requests": "read",
        "statuses": "write",
    }
    assert spec["needs"]
    assert "promote" in spec["needs"]
    assert "needs.promote.outputs.reviewed == github.sha" in spec["if"]


# ------------------------------------------------------------------ a release candidate never reaches stable (9z155)

FAKE_GH = """#!/bin/sh
printf '%s\\n' "$*" >> "$GH_LOG"
if [ "$1 $2" = "release view" ]; then
  for file in dist/*; do printf '%s %s\\n' "${file##*/}" "$(wc -c < "$file" | tr -d ' ')"; done
fi
"""


def _load_pypi_release():
    spec = importlib.util.spec_from_file_location("pypi_release_for_workflows", ROOT / "scripts" / "pypi_release.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


PYPI_RELEASE = _load_pypi_release()


def _publish_release(tmp_path, tag, *, repository="helmut-hoffer-von-ankershoffen/heinzel", defer="false", stage=""):
    """Run publish.yml's real "Create the GitHub release" script with a fake gh; return its exit code and gh calls."""
    steps = yaml.safe_load((WORKFLOWS / "publish.yml").read_text(encoding="utf-8"))["jobs"]["publish"]["steps"]
    (script,) = [step["run"] for step in steps if step.get("name") == "Create the GitHub release"]
    bin_dir, dist, temp = tmp_path / "bin", tmp_path / "dist", tmp_path / "temp"
    for folder in (bin_dir, dist, temp):
        folder.mkdir()
    (bin_dir / "gh").write_text(FAKE_GH)
    (bin_dir / "jq").write_text("#!/bin/sh\necho '{}'\n")
    for tool in ("gh", "jq"):
        (bin_dir / tool).chmod(0o755)
    (dist / "heinzel.whl").write_bytes(b"wheel")
    (tmp_path / "bundle.json").write_text("{}")
    log = tmp_path / "gh.log"
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "TAG": tag,
        "GITHUB_REPOSITORY": repository,
        "DEFER_LATEST": defer,
        "STAGE": stage,
        "BUNDLE": str(tmp_path / "bundle.json"),
        "RUNNER_TEMP": str(temp),
        "GH_LOG": str(log),
    }
    done = subprocess.run(
        ["bash", "-e", "-o", "pipefail", "-c", script],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(60),
    )
    calls = log.read_text().splitlines() if log.exists() else []
    return done.returncode, [call for call in calls if call.startswith(("release create", "release edit"))]


@pytest.mark.parametrize("repository", ["helmut-hoffer-von-ankershoffen/heinzel", "someone/fork"])
@pytest.mark.parametrize("defer", ["false", "true", ""])
def test_publish_makes_an_rc_a_pre_release_never_latest_on_create_and_on_publish(tmp_path, repository, defer):
    """The publish layer alone keeps an rc from stable: GitHub never marks it Latest, whatever the Latest policy."""
    code, calls = _publish_release(tmp_path, "v0.9.55rc1", repository=repository, defer=defer)
    assert code == 0
    create, edit = calls
    assert create.startswith("release create v0.9.55rc1 ")
    assert edit.startswith("release edit v0.9.55rc1 --draft=false")
    for call in (create, edit):
        assert call.split()[-2:] == ["--prerelease", "--latest=false"]


@pytest.mark.parametrize("defer", ["false", ""])
def test_publish_makes_a_plain_candidate_a_pre_release_too(tmp_path, defer):
    code, calls = _publish_release(tmp_path, "v0.9.100", defer=defer, stage="candidate")
    assert code == 0
    assert [call.split()[1] for call in calls] == ["create", "edit"]
    assert all(call.split()[-2:] == ["--prerelease", "--latest=false"] for call in calls)


@pytest.mark.parametrize(("defer", "flags"), [("false", []), ("true", ["--latest=false"])])
def test_publish_keeps_a_final_as_today(tmp_path, defer, flags):
    code, calls = _publish_release(tmp_path, "v0.9.55", defer=defer)
    assert code == 0
    create, edit = calls
    assert create.endswith("--verify-tag --draft" + "".join(f" {flag}" for flag in flags))
    assert edit == " ".join(["release edit v0.9.55 --draft=false", *flags])
    assert "--prerelease" not in create + edit


@pytest.mark.parametrize("tag", ["v0.9.55rc0", "v0.9.55rc01", "v0.9.55rc", "v0.9.55-rc1"])
def test_publish_errs_toward_pre_release_and_the_source_check_refuses_a_malformed_rc_first(tmp_path, tag):
    """Fail closed twice: the job's source check refuses the tag before any release exists; and were it ever to pass,
    a tag with "rc" in it would still be a pre-release, never Latest."""
    steps = yaml.safe_load((WORKFLOWS / "publish.yml").read_text(encoding="utf-8"))["jobs"]["publish"]["steps"]
    names = [step.get("name") for step in steps]
    assert names.index("Verify the reviewed core release source") < names.index("Create the GitHub release")
    with pytest.raises(PYPI_RELEASE.ReleaseError):
        PYPI_RELEASE.exact_tag(tag)
    code, calls = _publish_release(tmp_path, tag)
    assert code == 0
    assert all(call.split()[-2:] == ["--prerelease", "--latest=false"] for call in calls)


def _tail():
    return yaml.safe_load((WORKFLOWS / "release-tail.yml").read_text(encoding="utf-8"))["jobs"]


STAGE_GH = """#!/bin/sh
sha=$(printf 'a%.0s' $(seq 40))
case "$*" in
  *releases/tags/v0.9.100) echo '{"tag_name": "v0.9.100", "draft": false, "prerelease": true, "assets": []}' ;;
  *releases/tags/v*rc*) echo "{\\"tag_name\\": \\"${2##*/}\\", \\"draft\\": false, \\"prerelease\\": true}" ;;
  *releases/tags/*) echo "{\\"tag_name\\": \\"${2##*/}\\", \\"draft\\": false, \\"prerelease\\": false}" ;;
  */git/ref/tags/*) object="{\\"type\\": \\"commit\\", \\"sha\\": \\"$sha\\"}"
    echo "{\\"ref\\": \\"refs/tags/${2##*/}\\", \\"object\\": $object}" ;;
  */branches/release/v0.9.100) echo "{\\"name\\": \\"release/v0.9.100\\", \\"commit\\": {\\"sha\\": \\"$sha\\"}}" ;;
  */compare/*) if [ "$ON_MAIN" = yes ]; then echo '{"status": "ahead"}'; else echo '{"status": "diverged"}'; fi ;;
  *) echo "HTTP 404" >&2; exit 1 ;;
esac
"""


@pytest.mark.parametrize(
    ("version", "on_main", "expected"),
    [
        ("0.9.55", "yes", ["candidate=false", "pypi=true"]),
        ("0.9.55rc1", "no", ["candidate=true", "pypi=true"]),
        ("0.9.100", "no", ["candidate=true", "pypi=false"]),  # built once under its plain number, not promoted yet
        ("0.9.100", "yes", None),  # a release of main flagged as a pre-release
        ("0.9.55", "no", None),  # a plain tag that is neither on main nor its branch's stamp
        ("0.9.55rc0", "no", None),
        ("0.9.55-rc1", "no", None),
        ("0.9.55rc", "no", None),
        ("0.9.55.dev3", "no", None),  # a build has no tail
    ],
)
def test_the_tail_knows_a_candidate_and_refuses_a_malformed_version(tmp_path, version, on_main, expected):
    (step,) = [step for step in _tail()["publish"]["steps"] if step.get("id") == "commit"]
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text(STAGE_GH)
    (bin_dir / "gh").chmod(0o755)
    (bin_dir / "python3").symlink_to(sys.executable)
    output = tmp_path / "output"
    env = {
        "PATH": f"{bin_dir}:/usr/bin:/bin",
        "VERSION": version,
        "ON_MAIN": on_main,
        "GITHUB_OUTPUT": str(output),
        "GITHUB_REPOSITORY": "o/r",
    }
    done = subprocess.run(
        ["bash", "-e", "-o", "pipefail", "-c", step["run"]],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(60),
    )
    if expected is None:
        assert done.returncode != 0
        assert not output.exists()
    else:
        assert done.returncode == 0, done.stderr
        assert output.read_text().splitlines() == [*expected, "commit=" + "a" * 40]
    assert _tail()["publish"]["outputs"]["candidate"] == "${{ steps.commit.outputs.candidate }}"


def test_a_plain_candidate_stays_off_pypi_and_its_app_is_asked_for_as_a_pre_release():
    steps = _tail()["publish"]["steps"]
    pypi = [step for step in steps if "pypi" in str(step.get("run", "")) and "release_chain" not in step["run"]]
    pypi = [step for step in pypi if step.get("id") != "commit"]
    assert len(pypi) == 4  # the gate, the two records and the upload
    assert all(step["if"].startswith("steps.commit.outputs.pypi == 'true'") for step in pypi)
    (compose,) = [step for step in steps if step.get("id") == "compose"]
    assert compose["env"]["PRERELEASE"] == "${{ steps.commit.outputs.pypi == 'false' && '-fprerelease=true' || '' }}"
    assert '${PRERELEASE:+"$PRERELEASE"}' in compose["run"]


def test_plugins_and_testflight_never_hear_of_an_rc_and_an_rc_is_proved_as_a_candidate():
    tail = _tail()
    (tell,) = [step for step in tail["verdict"]["steps"] if "notify-plugins" in str(step.get("run", ""))]
    assert tell["if"].endswith(
        "&& needs.publish.outputs.candidate == 'false' }}"
    )  # fail closed: only an explicit final
    assert tail["ios"]["if"].endswith("&& !contains(inputs.version, 'rc')")
    given = tail["acceptance"]["with"]
    for key in ("candidate_wheel_url", "candidate_wheel_sha256", "candidate_profile_url"):
        assert given[key].startswith("${{ needs.publish.outputs.candidate == 'true' && "), key
    assert (
        given["candidate_profile_url"]
        == "${{ needs.publish.outputs.candidate == 'true' && needs.publish.outputs.profile_url || '' }}"
    )
    assert tail["publish"]["outputs"]["profile_url"] == "${{ steps.snapshot.outputs.profile_url }}"


_LEVEL = {"none": 0, "read": 1, "write": 2}


def _job_permissions(job: dict) -> dict[str, str]:
    granted = job.get("permissions") or {}
    return granted if isinstance(granted, dict) else {}


def test_every_reusable_workflow_call_grants_what_the_called_jobs_ask_for():
    """A called workflow asking for more than its caller grants fails the caller at startup (Release tag, 21 Dec)."""
    short = []
    for caller in sorted(WORKFLOWS.glob("*.yml")):
        for name, job in (yaml.safe_load(caller.read_text(encoding="utf-8")).get("jobs") or {}).items():
            uses = job.get("uses", "")
            if not uses.startswith("./.github/workflows/"):
                continue
            granted = _job_permissions(job)
            called = yaml.safe_load((ROOT / uses.removeprefix("./")).read_text(encoding="utf-8"))
            for called_name, called_job in (called.get("jobs") or {}).items():
                for scope, level in _job_permissions(called_job).items():
                    if _LEVEL.get(level, 0) > _LEVEL.get(granted.get(scope, "none"), 0):
                        short.append(f"{caller.name}:{name} -> {uses}:{called_name} {scope}: {level}")
    assert short == [], f"grant these in the caller's `permissions:` or the run never starts: {short}"
