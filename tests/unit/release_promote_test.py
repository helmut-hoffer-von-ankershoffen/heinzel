"""A promotion makes the files of the Beta the Stable release, or refuses and names the missing proof (ADR 0114)."""

import copy
import hashlib
import importlib.util
import json
import re
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("release_promote", ROOT / "scripts/release_promote.py")
assert SPEC
assert SPEC.loader
promotion = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = promotion
SPEC.loader.exec_module(promotion)
chain, rules = promotion.script("release_chain"), promotion.script("release_candidate")

VERSION, STABLE = "0.9.101", "0.9.99"  # 0.9.100 failed and used up its number
TAG = f"v{VERSION}"
COMMIT, WHEEL, PROFILE = "a" * 40, "b" * 64, "c" * 64
WHEEL_NAME = f"heinzel-{VERSION}-py3-none-any.whl"
NOW = datetime(2026, 12, 30, 12, tzinfo=UTC)
CI, TAIL, UPDATE = 11, 22, 33


def iso(hours_ago):
    return (NOW - timedelta(hours=hours_ago)).isoformat()


def official(number, path, **more):
    repo = {"full_name": chain.REPOSITORY}
    run = {"id": number, "path": path, "event": "workflow_dispatch", "head_branch": "main", "run_attempt": 1}
    return run | {"status": "completed", "conclusion": "success", "repository": repo, "head_repository": repo} | more


class GitHub:
    """One release, its runs and PyPI; every write a promotion makes changes the state as GitHub would."""

    def __init__(self):
        self.now = NOW
        self.contents = {
            "acceptance.json": {
                "schema": 1,
                "project": "heinzel",
                "version": VERSION,
                "accepted": True,
                "acceptance_run": TAIL,
                "wheel_sha256": WHEEL,
                "profile_sha256": PROFILE,
                "at": iso(25),
            },
            promotion.STABLE_UPDATE: {
                "schema": 1,
                "project": "heinzel",
                "version": VERSION,
                "commit": COMMIT,
                "wheel_sha256": WHEEL,
                "from": STABLE,
                "updated": True,
                "returned": True,
                "run_id": UPDATE,
            },
        }
        self.digests = {WHEEL_NAME: WHEEL, f"heinzel-{VERSION}.tar.gz": "d" * 64, "artifact-manifest.json": "e" * 64}
        self.prerelease = True
        self.latest = STABLE
        self.pypi_wheel = None
        self.pypi_runs = []
        self.pypi_result = "success"
        self.manifest = {"files": {WHEEL_NAME: WHEEL}, "producer": {"source_ref": f"refs/tags/{TAG}"}}
        self.writes = []
        self.fail_after = None  # stop after this many writes, as a cancelled job would
        self.jobs = [
            {
                "id": number,
                "name": name,
                "run_id": CI,
                "run_attempt": 1,
                "head_sha": COMMIT,
                "status": "completed",
                "conclusion": conclusion,
                "runner_id": 5 if conclusion == "success" else 0,
            }
            for number, (name, conclusion) in enumerate(sorted(rules.expected_jobs("workflow_dispatch").items()), 1)
        ]
        self.routes = {
            f"git/ref/tags/{TAG}": {"ref": f"refs/tags/{TAG}", "object": {"type": "commit", "sha": COMMIT}},
            f"compare/{COMMIT}...main": {"status": "diverged"},
            f"branches/release/{TAG}": {"name": f"release/{TAG}", "commit": {"sha": COMMIT}},
            f"actions/runs/{CI}": official(CI, rules.WORKFLOW, head_sha=COMMIT, head_branch=f"release/{TAG}"),
            f"actions/runs/{TAIL}": official(
                TAIL, ".github/workflows/release-tail.yml", display_title=f"Release tail {TAG}"
            ),
            f"actions/runs/{UPDATE}": official(
                UPDATE, promotion.STABLE_UPDATE_WORKFLOW, display_title=f"Stable update {TAG}"
            ),
        }

    def fetch(self, url):
        return json.dumps(self.contents[url.rpartition("/")[2]]).encode()

    def release(self):
        found = self.digests | {
            name: hashlib.sha256(json.dumps(data).encode()).hexdigest() for name, data in self.contents.items()
        }
        assets = [{"name": name, "state": "uploaded", "digest": f"sha256:{digest}"} for name, digest in found.items()]
        return {
            "tag_name": TAG,
            "draft": False,
            "prerelease": self.prerelease,
            "published_at": iso(26),
            "assets": assets,
        }

    def read(self, path):
        self.routes |= {f"releases/tags/{TAG}": self.release(), "releases/latest": {"tag_name": f"v{self.latest}"}}
        if path.startswith("actions/workflows/ci.yml/runs?"):
            run = self.routes[f"actions/runs/{CI}"]
            return {"total_count": 1 if run else 0, "workflow_runs": [run] if run else []}
        if path.startswith("actions/workflows/pypi.yml/runs?"):
            if self.pypi_runs and self.pypi_runs[0]["status"] != "completed":
                self.pypi_runs[0] |= {"status": "completed", "conclusion": self.pypi_result}
                self.pypi_wheel = self.pypi_wheel or (WHEEL if self.pypi_result == "success" else None)
                return {"workflow_runs": [self.pypi_runs[0] | {"status": "in_progress"}]}
            return {"workflow_runs": self.pypi_runs[:1]}
        if path.startswith(f"actions/runs/{CI}/attempts/1/jobs"):
            return {"total_count": len(self.jobs), "jobs": self.jobs}
        return copy.deepcopy(self.routes.get(path))

    def run(self, argv):
        if self.fail_after is not None and len(self.writes) >= self.fail_after:
            message = "the job was cancelled"
            raise chain.ChainError(message)
        self.writes.append(" ".join(argv[1:4]))
        if argv[:3] == ["gh", "release", "upload"]:
            assert "--clobber" not in argv
            path = Path(argv[4])
            assert path.name not in self.contents
            self.contents[path.name] = json.loads(path.read_text(encoding="utf-8"))
        elif argv[:3] == ["gh", "release", "edit"]:
            assert argv[3:6] == [TAG, "--prerelease=false", "--latest"]
            assert "promotion.json" in self.contents  # the record is there before the flag goes
            self.prerelease, self.latest = False, VERSION
        elif argv[:3] == ["gh", "workflow", "run"]:
            assert argv[3:] == ["pypi.yml", "-R", chain.REPOSITORY, "--ref", TAG]
            assert self.prerelease is False  # PyPI only after the promotion
            self.pypi_runs.insert(0, {"id": 100 + len(self.pypi_runs), "status": "queued"})
        else:
            pytest.fail(f"unexpected write {argv}")
        return ""

    def world(self):
        def sleep(seconds):
            self.now += timedelta(seconds=seconds)

        return promotion.World(
            read=self.read,
            fetch=self.fetch,
            run=self.run,
            pypi=lambda _: self.pypi_wheel,
            signed=lambda *_: self.manifest,
            now=lambda: self.now,
            sleep=sleep,
        )

    def bugs(self, *found, **more):
        return json.dumps({"version": VERSION, "checked_at": self.now.isoformat(), "open": list(found)} | more)


def promote(github, *, apply=True, **request):
    lines = []
    asked = promotion.Request(VERSION, **({"open_bugs": github.bugs()} | request))
    return promotion.promote(github.world(), asked, apply=apply, say=lines.append), lines


THREE = [f"release upload {TAG}", f"release edit {TAG}", "workflow run pypi.yml"]


def test_a_proven_candidate_becomes_stable_with_the_same_files():
    github = GitHub()
    before = {asset["name"]: asset["digest"] for asset in github.release()["assets"]}
    done, lines = promote(github)
    assert done is True
    assert github.writes == THREE
    assert (github.prerelease, github.latest, github.pypi_wheel) == (False, VERSION, WHEEL)
    after = {asset["name"]: asset["digest"] for asset in github.release()["assets"]}
    assert after.pop("promotion.json")
    assert after == before
    record = github.contents["promotion.json"]
    assert (record["version"], record["commit"], record["wheel_sha256"], record["from"]) == (
        VERSION,
        COMMIT,
        WHEEL,
        STABLE,
    )
    assert set(record["proofs"]) == {name for name, _ in promotion.PROOFS}
    assert record["files"] == {name: digest.removeprefix("sha256:") for name, digest in before.items()}
    assert lines[-1] == f"ok   v{VERSION} is Stable: the files of its Beta, unchanged"


def test_a_dry_run_prints_every_step_and_writes_nothing():
    github = GitHub()
    done, lines = promote(github, apply=False)
    assert done is True
    assert github.writes == []
    assert [line for line in lines if line.startswith("dry ")] == [
        "dry  would record the proofs and digests in promotion.json",
        "dry  would clear the pre-release flag and set Latest",
        f"dry  would upload the same wheel {WHEEL[:12]} to PyPI",
    ]


@pytest.mark.parametrize("writes", [0, 1, 2])
def test_a_stopped_promotion_goes_on_where_it_stopped(writes):
    github = GitHub()
    github.fail_after = writes
    with pytest.raises(chain.ChainError, match="cancelled"):
        promote(github)
    github.fail_after = None
    github.now += timedelta(days=2)  # and a proof of the moment is not asked again once it is a release
    done, _ = promote(github, open_bugs="" if writes == 2 else github.bugs())
    assert done is True
    assert github.writes == THREE  # every step exactly once
    assert promote(github)[0] is True
    assert github.writes == THREE


def change(name, **fields):
    def act(github):
        github.contents[name] |= fields

    return act


def route(path, **fields):
    def act(github):
        github.routes[path] |= fields

    return act


def job(**fields):
    def act(github):
        github.jobs[0] |= fields

    return act


def drop(name):
    return lambda github: github.contents.pop(name)


def attribute(**fields):
    def act(github):
        for name, value in fields.items():
            setattr(github, name, value)

    return act


ACCEPTANCE, UPDATED = "acceptance.json", promotion.STABLE_UPDATE


@pytest.mark.parametrize(
    ("broken", "missing", "reason"),
    [
        (attribute(manifest={"files": {WHEEL_NAME: "f" * 64}}), "files", "another wheel"),
        (
            attribute(manifest={"files": {WHEEL_NAME: WHEEL}, "producer": {"source_ref": "refs/heads/main"}}),
            "files",
            "candidate's own tag",
        ),
        (lambda github: github.routes.update({f"actions/runs/{CI}": None}), "tests", "no CI run on aaaaaaaaa"),
        (route(f"actions/runs/{CI}", conclusion="failure"), "tests", "ended failure"),
        (route(f"actions/runs/{CI}", head_branch="main"), "tests", "not the dispatched run"),
        (lambda github: github.jobs.pop(), "tests", "not the complete inventory"),
        (job(conclusion="skipped"), "tests", "did not run and pass"),
        (job(runner_id=0), "tests", "Browser image did not run and pass"),
        (drop(ACCEPTANCE), "acceptance", "has no acceptance.json"),
        (change(ACCEPTANCE, accepted=False), "acceptance", "NOT ACCEPTED"),
        (change(ACCEPTANCE, wheel_sha256="f" * 64), "acceptance", "about other files"),
        (route(f"actions/runs/{TAIL}", run_attempt=2), "acceptance", "no trusted tail run"),
        (change(ACCEPTANCE, at=iso(5)), "time on Beta", "5.0 h of 24 h on Beta; ready at 2026-12-31 07:00 UTC"),
        (change(ACCEPTANCE, at="yesterday"), "time on Beta", "no time with a time zone"),
        (drop(UPDATED), "stable update", "has no stable-update.json"),
        (change(UPDATED, returned=False), "stable update", "way back to Stable failed"),
        (change(UPDATED, updated="yes"), "stable update", "update from Stable failed"),
        (change(UPDATED, **{"from": "0.9.98"}), "stable update", "started from 0.9.98, but Stable is 0.9.99"),
        (change(UPDATED, commit="f" * 40), "stable update", f"{UPDATED} is about other files"),
        (route(f"actions/runs/{UPDATE}", head_branch="topic"), "stable update", "names no successful run"),
        (attribute(latest="0.9.102"), "order", "Latest is 0.9.102, not older"),
    ],
)
def test_a_missing_proof_refuses_and_is_named(broken, missing, reason):
    github = GitHub()
    broken(github)
    done, lines = promote(github)
    assert done is False
    assert github.writes == []
    (line,) = [line for line in lines if line.startswith(f"MISSING {missing}: ")]
    assert reason in line
    assert missing in lines[-1].partition("missing: ")[2].split(", ")


@pytest.mark.parametrize(
    ("said", "reason"),
    [
        ("", "nobody said"),
        ("none", "cannot be read"),
        (GitHub().bugs("wob60", "abc12"), "open P0 or P1: wob60, abc12"),
        (GitHub().bugs(version="0.9.100"), "another version"),
        (GitHub().bugs(checked_at=iso(2)), "not of the last 60 min"),
        (GitHub().bugs(checked_at=iso(-1)), "not of the last 60 min"),
        (GitHub().bugs(open=0), "names no list"),
    ],
)
def test_somebody_must_say_now_that_no_p0_or_p1_is_open(said, reason):
    github = GitHub()
    done, lines = promote(github, open_bugs=said)
    assert done is False
    assert github.writes == []
    assert any(line.startswith("MISSING open bugs: ") and reason in line for line in lines)


def test_an_urgent_fix_shortens_the_time_on_beta_and_nothing_else():
    github = GitHub()
    github.contents[ACCEPTANCE]["at"] = iso(2)
    done, _ = promote(github, urgent="the updater\nloses settings")
    assert done is True
    assert github.contents["promotion.json"]["proofs"]["time on Beta"] == (
        "2.0 h of 24 h, shortened as urgent: the updater loses settings"
    )
    github = GitHub()
    github.contents[ACCEPTANCE]["at"] = iso(2)
    github.jobs[0]["conclusion"] = "failure"
    assert promote(github, urgent="now")[0] is False
    github = GitHub()
    github.contents.pop(ACCEPTANCE)
    done, lines = promote(github, urgent="now")
    assert done is False
    assert any(line.startswith("MISSING time on Beta: it is not accepted") for line in lines)


def test_files_changed_after_the_record_stop_the_promotion():
    github = GitHub()
    github.fail_after = 1
    with pytest.raises(chain.ChainError):
        promote(github)
    github.fail_after = None
    github.digests[f"heinzel-{VERSION}.tar.gz"] = "f" * 64
    with pytest.raises(
        promotion.PromotionError, match=r"changed since the promotion began: heinzel-0\.9\.101\.tar\.gz"
    ):
        promote(github)
    assert github.prerelease is True


def test_pypi_must_serve_the_same_wheel_and_a_failed_upload_is_named():
    github = GitHub()
    github.pypi_wheel = "f" * 64
    with pytest.raises(promotion.PromotionError, match="PyPI serves another wheel"):
        promote(github)
    github = GitHub()
    github.pypi_result = "failure"
    with pytest.raises(promotion.PromotionError, match=r"pypi\.yml run 100 ended failure"):
        promote(github)
    github.pypi_result = "success"
    assert promote(github)[0] is True
    assert github.writes == [*THREE, "workflow run pypi.yml"]


def test_a_running_upload_is_waited_for_and_not_doubled():
    github = GitHub()
    github.fail_after = 2
    with pytest.raises(chain.ChainError):
        promote(github)
    github.fail_after = None
    github.pypi_runs = [{"id": 7, "status": "in_progress"}]
    assert promote(github)[0] is True
    assert github.writes == THREE[:2]


def test_nothing_but_a_published_candidate_is_promoted():
    github = GitHub()
    github.routes[f"compare/{COMMIT}...main"] = {"status": "ahead"}
    github.prerelease = False
    with pytest.raises(promotion.PromotionError, match="was released from main"):
        promote(github)
    github = GitHub()
    github.prerelease = False  # the flag cleared by hand
    with pytest.raises(ValueError, match="without a promotion"):
        promote(github)
    for version in ("0.9.99rc27", "0.9.101.dev3", "v0.9.101"):
        with pytest.raises(promotion.PromotionError, match="no plain number"):
            promotion.promote(GitHub().world(), promotion.Request(version), apply=True, say=lambda _: None)
    with pytest.raises(promotion.PromotionError, match=r"v0\.9\.102 is not published"):
        promotion.promote(GitHub().world(), promotion.Request("0.9.102"), apply=True, say=lambda _: None)


def test_in_ci_only_a_release_operator_promotes(monkeypatch, capsys):
    monkeypatch.setattr(promotion, "promote", lambda *_, apply: apply)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("RELEASE_OPERATORS", "owner, helper")
    for actor, code in (("owner", 0), ("stranger", 1), ("", 1)):
        monkeypatch.setenv("GITHUB_TRIGGERING_ACTOR", actor)
        assert promotion.main([VERSION, "--apply"]) == code
    assert "no release operator" in capsys.readouterr().err


def test_the_workflow_builds_and_signs_nothing_and_is_a_dry_run_by_default():
    text = (ROOT / ".github/workflows/promote.yml").read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    inputs = data[True]["workflow_dispatch"]["inputs"]  # yaml reads `on` as True
    assert set(data[True]) == {"workflow_dispatch"}
    assert inputs["apply"]["default"] is False
    assert data["concurrency"] == {"group": "core-release-latest", "cancel-in-progress": False}
    check, act = data["jobs"]["check"], data["jobs"]["promote"]
    assert check["permissions"] == {"contents": "read", "actions": "read", "attestations": "read"}
    assert act["needs"] == "check"
    assert act["if"].startswith("inputs.apply && ")
    assert all("environment" not in job and "id-token" not in job["permissions"] for job in data["jobs"].values())
    assert re.findall(r"secrets\.(\w+)", text) == ["RELEASE_TOKEN"]  # no Apple, no PyPI, no channel key
    assert not re.search(r"make build|uv build|codesign|notary|attest-build", text)
    for job_ in (check, act):
        (judged,) = [step for step in job_["steps"] if "release_promote.py" in step.get("run", "")]
        assert judged["shell"] == "bash"  # pipefail: tee does not hide a refusal
        assert ("--apply" in judged["run"]) is (job_ is act)
