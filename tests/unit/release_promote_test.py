"""A promotion makes the files of the Beta the Stable release, or refuses and names the missing proof (ADR 0114)."""

import copy
import hashlib
import importlib.util
import io
import json
import re
import sys
import zipfile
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
stages = promotion.script("release_stage")

VERSION, STABLE = "0.9.101", "0.9.99"  # 0.9.100 failed and used up its number
TAG = f"v{VERSION}"
COMMIT, WHEEL, PROFILE = "a" * 40, "b" * 64, "c" * 64
WHEEL_NAME = f"heinzel-{VERSION}-py3-none-any.whl"
NOW = datetime(2026, 12, 30, 12, tzinfo=UTC)
CI, TAIL, UPDATE, PROMOTION = 11, 22, 33, 44
MAIN_HEAD, BASE, RUN_HEAD, STRANGE = "d" * 40, "e" * 40, "f" * 40, "9" * 40
HISTORY = ["0" * 40, BASE, RUN_HEAD, MAIN_HEAD]
"""main's commits, oldest first; the candidate was cut from BASE, and STRANGE is on no branch."""
MAC_APP = f"heinzel-desktop-swift-{VERSION}-darwin-arm64.tar.gz"


def iso(hours_ago):
    return (NOW - timedelta(hours=hours_ago)).isoformat()


def official(number, path, **more):
    repo = {"full_name": chain.REPOSITORY}
    run = {"id": number, "path": path, "event": "workflow_dispatch", "head_branch": "main", "run_attempt": 1}
    run |= {"head_sha": RUN_HEAD, "actor": {"login": "owner"}, "triggering_actor": {"login": "owner"}}
    return run | {"status": "completed", "conclusion": "success", "repository": repo, "head_repository": repo} | more


class GitHub:
    """One release, its runs and PyPI; every write a promotion makes changes the state as GitHub would."""

    def __init__(self):
        self.now = NOW
        self.wheel_size, self.pypi_used = 5_700_000, 2_469_000_000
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
        }
        self.kept = {  # by the runs themselves, never on the release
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
        self.kept[promotion.PERFORMANCE] = self.kept[promotion.STABLE_UPDATE] | {
            "variants": {
                "stable": dict.fromkeys(promotion.script("release_performance").METRICS, 100.0),
                "candidate": dict.fromkeys(promotion.script("release_performance").METRICS, 105.0),
            }
        }
        self.receipts = {
            system: {
                "candidate_release": {"expect_version": VERSION, "core_wheel_sha256": WHEEL},
                "cases": {"2": {"status": "PASS"}, "1": {"status": "SKIPPED"}},
            }
            for system in chain.RECEIPTS
        }
        self.digests = {
            WHEEL_NAME: WHEEL,
            f"heinzel-{VERSION}.tar.gz": "d" * 64,
            "artifact-manifest.json": "e" * 64,
            MAC_APP: "1" * 64,
        }
        self.signed = dict(self.digests)
        self.digests["provenance.intoto.jsonl"] = "2" * 64  # the provenance itself, which nothing signs
        self.app = {"draft": False, "prerelease": True, "profile": PROFILE}
        self.app_follows = True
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
            f"actions/runs/{TAIL}/jobs?filter=latest&per_page=100": {
                "jobs": [{"name": chain.VERDICT_JOB, "status": "completed", "conclusion": "success"}]
            },
            "git/ref/heads/main": {"ref": "refs/heads/main", "object": {"type": "commit", "sha": MAIN_HEAD}},
            "branches/main": {"name": "main", "protected": True},
            f"commits/{COMMIT}": {"sha": COMMIT, "parents": [{"sha": BASE}]},
            "releases?per_page=100": [{"tag_name": f"v{STABLE}", "draft": False, "prerelease": False}],
        }
        self.updates = [official(UPDATE, promotion.STABLE_UPDATE_WORKFLOW, display_title=f"Stable update {TAG}")]
        self.promotions = []

        self.artifacts = {  # what each run kept: the artifact, its one file and where a test finds the content
            101: (UPDATE, "stable-update", promotion.STABLE_UPDATE, lambda: self.kept[promotion.STABLE_UPDATE]),
            102: (UPDATE, "performance", promotion.PERFORMANCE, lambda: self.kept[promotion.PERFORMANCE]),
            103: (TAIL, "acceptance-result-Linux", "result.json", lambda: self.receipts["Linux"]),
            104: (TAIL, "acceptance-result-macOS", "result.json", lambda: self.receipts["macOS"]),
        }

    def keep(self, record):
        """What promote.yml does after its second job: the run keeps the record as its artifact."""
        number = PROMOTION + len(self.promotions)
        self.promotions.insert(0, official(number, stages.PROMOTE_WORKFLOW, display_title=f"Promote {TAG}"))
        self.promotions[0] |= {"status": "in_progress", "conclusion": None}
        jobs = [
            {"name": name.format(VERSION), "status": "completed", "conclusion": "success"}
            for name in stages.PROMOTE_JOBS
        ]
        self.routes[f"actions/runs/{number}/jobs?filter=latest&per_page=100"] = {"jobs": jobs}
        self.artifacts[200 + number] = (number, stages.RECORD_ARTIFACT, stages.PROMOTION, lambda: json.loads(record))

    def fetch(self, url):
        return json.dumps(self.contents[url.rpartition("/")[2]]).encode()

    def download(self, artifact):
        _, _, name, content = self.artifacts[artifact]
        packed = io.BytesIO()
        with zipfile.ZipFile(packed, "w") as archive:
            archive.writestr(name, json.dumps(content()))
        return packed.getvalue()

    def read_app(self, version):
        assert version == VERSION
        if self.app is None:
            return None
        asset = {"name": "standard.json", "digest": f"sha256:{self.app['profile']}"}
        return {"tag_name": f"app-{TAG}", "assets": [asset]} | {k: self.app[k] for k in ("draft", "prerelease")}

    def run_plugins(self, argv):
        self.stop_early()
        assert argv == ["gh", "workflow", "run", "compose.yml", "-R", chain.PLUGINS, "--ref", "main"]
        assert self.pypi_wheel == WHEEL  # the app follows its core
        self.writes.append("app")
        self.app["prerelease"] = not self.app_follows
        return ""

    def stop_early(self):
        if self.fail_after is not None and len(self.writes) >= self.fail_after:
            message = "the job was cancelled"
            raise chain.ChainError(message)

    def release(self):
        found = self.digests | {
            name: hashlib.sha256(json.dumps(data).encode()).hexdigest() for name, data in self.contents.items()
        }
        assets = [{"name": name, "state": "uploaded", "digest": f"sha256:{digest}"} for name, digest in found.items()]
        next(asset for asset in assets if asset["name"] == WHEEL_NAME)["size"] = self.wheel_size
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
        if "/artifacts?name=" in path:
            rows = [
                {"id": number, "name": name, "expired": False, "workflow_run": {"id": run}}
                for number, (run, name, _, _) in self.artifacts.items()
                if path.startswith(f"actions/runs/{run}/artifacts?name={name}&")
            ]
            return {"artifacts": rows}
        return copy.deepcopy(self.routes.get(path) or self.of_main(path))

    def of_main(self, path):
        """The runs somebody started on main, and main's history."""
        for name, runs in (("stable-update.yml", self.updates), ("promote.yml", self.promotions)):
            if path.startswith(f"actions/workflows/{name}/runs?"):
                return {"workflow_runs": runs}
        if path.startswith("compare/"):
            old, new = path.removeprefix("compare/").split("...")
            known = old in HISTORY and new in HISTORY and HISTORY.index(old) < HISTORY.index(new)
            return {"status": "ahead" if known else "diverged"}
        return None

    def run(self, argv):
        self.stop_early()
        self.writes.append(" ".join(argv[1:4]))
        if argv[:3] == ["gh", "release", "upload"]:
            path = Path(argv[4])
            assert path.name == "promotion.json"  # nothing else is ever written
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
            pypi_used=lambda: self.pypi_used,
            download=self.download,
            signed=lambda *_: (self.manifest, self.signed),
            read_app=self.read_app,
            run_plugins=self.run_plugins,
            operators="owner, helper",
            now=lambda: self.now,
            sleep=sleep,
        )

    def bugs(self, *found, **more):
        return json.dumps({"version": VERSION, "checked_at": self.now.isoformat(), "open": list(found)} | more)


def request(github, **fields):
    return promotion.Request(VERSION, **({"open_bugs": github.bugs(), "actor": "owner"} | fields))


def promote(github, folder, **fields):
    """The two writing jobs of promote.yml, one after the other."""
    lines, world = [], github.world()
    done = promotion.promote(world, request(github, **fields), record=folder / "promotion.json", say=lines.append)
    if done:
        record = (folder / "promotion.json").read_bytes()
        assert json.loads(record) == github.contents["promotion.json"]
        github.keep(record)
        promotion.finish(world, VERSION, say=lines.append)
    return done, lines


def judged(github, **fields):
    lines = []
    return promotion.promote(github.world(), request(github, **fields), record=None, say=lines.append), lines


FOUR = [f"release upload {TAG}", f"release edit {TAG}", "workflow run pypi.yml", "app"]


def test_a_proven_candidate_becomes_stable_with_the_same_files_and_the_same_app(tmp_path):
    github = GitHub()
    before = {asset["name"]: asset["digest"] for asset in github.release()["assets"]}
    done, lines = promote(github, tmp_path)
    assert done is True
    assert github.writes == FOUR
    assert (github.prerelease, github.latest, github.pypi_wheel) == (False, VERSION, WHEEL)
    assert github.app == {"draft": False, "prerelease": False, "profile": PROFILE}
    after = {asset["name"]: asset["digest"] for asset in github.release()["assets"]}
    assert after.pop("promotion.json")
    assert after == before
    record = github.contents["promotion.json"]
    assert (record["version"], record["commit"], record["wheel_sha256"], record["from"], record["actor"]) == (
        VERSION,
        COMMIT,
        WHEEL,
        STABLE,
        "owner",
    )
    assert set(record["proofs"]) == {name for name, _ in promotion.PROOFS}
    assert record["files"] == {name: digest.removeprefix("sha256:") for name, digest in before.items()}
    assert lines[-1] == f"ok   v{VERSION} is Stable: the files of its Beta"


def test_a_dry_run_says_every_step_and_writes_nothing():
    github = GitHub()
    done, lines = judged(github)
    assert done is True
    assert github.writes == []
    assert [line for line in lines if line.startswith("dry ")] == [
        "dry  would record the proofs and digests in promotion.json, unless it is done",
        "dry  would clear the pre-release flag and set Latest, unless it is done",
        f"dry  would upload the same wheel {WHEEL[:12]} to PyPI, unless it is done",
        f"dry  would make app-{TAG} the Latest standard app, unless it is done",
    ]


@pytest.mark.parametrize(
    ("used", "said"),
    [
        (7_999_999_999, "8000 of 10000 MB used"),
        (8_000_000_000, "WARNING: 8000 of 10000 MB used; ask PyPI for more or delete old candidates (ADR 0114)"),
        (9_994_300_000, "WARNING: 9994 of 10000 MB used; ask PyPI for more or delete old candidates (ADR 0114)"),
    ],
    ids=["below-80-percent", "at-80-percent", "the-last-that-fits"],
)
def test_a_promotion_warns_before_it_starts_when_pypi_gets_full(used, said):
    github = GitHub()
    github.pypi_used = used
    done, lines = judged(github)
    assert done is True
    assert f"ok   PyPI space: {said}" in lines


def test_a_wheel_that_pypi_has_already_needs_no_space():
    github = GitHub()
    github.pypi_wheel, github.pypi_used = WHEEL, 10_000_000_000
    done, lines = judged(github)
    assert done is True
    assert "ok   PyPI space: PyPI has this version already" in lines


@pytest.mark.parametrize("writes", [0, 1, 2, 3])
def test_a_stopped_promotion_goes_on_where_it_stopped(tmp_path, writes):
    github = GitHub()
    github.fail_after = writes
    with pytest.raises(chain.ChainError, match="cancelled"):
        promote(github, tmp_path)
    github.fail_after = None
    promoted = writes >= 2  # its run keeps the record: that promotion counts
    if promoted:
        github.now += timedelta(days=2)  # a proof of the moment is not asked again
    done, _ = promote(github, tmp_path, open_bugs="" if promoted else github.bugs())
    assert done is True
    again = FOUR[:1] if writes == 1 else []  # judged and recorded once more
    assert github.writes == [*FOUR[:writes], *again, *FOUR[writes:]]
    assert promote(github, tmp_path)[0] is True
    assert len(github.writes) == len(FOUR) + len(again)  # nothing left to do


def test_a_promotion_stopped_after_its_record_goes_on_after_stable_moved(tmp_path):
    github = GitHub()
    github.fail_after = 1
    with pytest.raises(chain.ChainError):
        promote(github, tmp_path)
    github.fail_after, github.latest = None, "0.9.100"
    assert judged(github)[0] is False  # its update proof started from the old Stable
    for name in github.kept:
        github.kept[name]["from"] = "0.9.100"
    assert promote(github, tmp_path)[0] is True
    assert github.contents["promotion.json"]["from"] == "0.9.100"


def forged(github):
    """What somebody with write access to releases alone can do: a record made by hand, and the flag cleared."""
    facts = promotion.gather(github.world(), VERSION)
    record = {"schema": 1, "project": "heinzel", "version": VERSION, "commit": COMMIT, "wheel_sha256": facts.wheel}
    github.contents["promotion.json"] = record | {"proofs": {}, "files": {}}
    github.prerelease, github.latest = False, VERSION


def test_a_forged_promotion_is_judged_like_none_and_never_vouched_for(tmp_path):
    github = GitHub()
    github.contents["acceptance.json"]["accepted"] = False
    forged(github)
    done, lines = promote(github, tmp_path)
    assert done is False
    assert any(line.startswith("MISSING acceptance: ") and "NOT ACCEPTED" in line for line in lines)
    assert github.writes == []
    assert not (tmp_path / "promotion.json").exists()  # the run keeps nothing, so nothing starts to count
    with pytest.raises(promotion.PromotionError, match="no promotion that counts; nothing goes to PyPI"):
        promotion.finish(github.world(), VERSION, say=lambda _: None)


def test_a_flag_cleared_by_hand_is_replaced_by_a_real_promotion_when_every_proof_holds(tmp_path):
    """The same path mends a job that died after it cleared the flag and before its run kept the record."""
    github = GitHub()
    forged(github)
    done, _ = promote(github, tmp_path)
    assert done is True
    assert github.writes == [FOUR[0], *FOUR[2:]]
    record = github.contents["promotion.json"]
    assert record["from"] == STABLE  # not itself, although it was Latest already
    assert set(record["proofs"]) == {name for name, _ in promotion.PROOFS}


@pytest.mark.parametrize("flag", [True, False])
def test_latest_never_moves_to_an_older_version(tmp_path, flag):
    """Also when Stable moves between the judging and the write."""
    github = GitHub()
    world = github.world()
    facts = promotion.gather(world, VERSION)
    promotion.write_record(world, facts, request(github), [])
    github.latest, github.prerelease = "0.9.102", flag
    if flag:
        with pytest.raises(promotion.PromotionError, match=r"Stable moved to 0\.9\.102 meanwhile"):
            promotion.make_latest(world, VERSION)
    else:  # promoted before the newer one: only PyPI and the app are left
        promotion.make_latest(world, VERSION)
    assert github.writes == FOUR[:1]
    assert github.latest == "0.9.102"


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


def kept(name, **fields):
    return lambda github: github.kept[name].update(fields)


def update_run(**fields):
    return lambda github: github.updates[0].update(fields)


def measured(variant, **metrics):
    return lambda github: github.kept[promotion.PERFORMANCE]["variants"][variant].update(metrics)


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
        (route(f"actions/runs/{TAIL}", run_attempt=2), "acceptance", "acceptance of v0.9.101 names no trusted run"),
        (change(ACCEPTANCE, at=iso(5)), "time on Beta", "5.0 h of 24 h on Beta; ready at 2026-12-31 07:00 UTC"),
        (change(ACCEPTANCE, at="yesterday"), "time on Beta", "no time with a time zone"),
        (
            lambda github: github.updates.clear(),
            "stable update",
            "no successful run of .github/workflows/stable-update",
        ),
        (kept(UPDATED, returned=False), "stable update", "way back to Stable failed"),
        (kept(UPDATED, updated="yes"), "stable update", "update from Stable failed"),
        (kept(UPDATED, **{"from": "0.9.98"}), "stable update", "started from 0.9.98, but Stable is 0.9.99"),
        (kept(UPDATED, commit="f" * 40), "stable update", "is about other files"),
        (kept(UPDATED, run_id=7), "stable update", "of run 33 is about other files"),
        (update_run(head_branch="topic"), "stable update", "no successful run"),
        (update_run(head_sha=STRANGE), "stable update", "for v0.9.101 by a release operator"),  # a tag called `main`
        (update_run(head_sha=HISTORY[0]), "stable update", "no successful run of"),  # older than the candidate
        (update_run(actor={"login": "stranger"}), "stable update", "by a release operator"),
        (update_run(triggering_actor={"login": "stranger"}), "performance", "by a release operator"),
        (update_run(conclusion="failure"), "performance", "no successful run of"),
        (route(f"actions/runs/{TAIL}", head_sha=STRANGE), "acceptance", "names no trusted run of main"),
        (lambda github: github.digests.update({MAC_APP: "f" * 64}), "files", f"built and signed: {MAC_APP}"),
        (lambda github: github.digests.update({"extra.zip": "f" * 64}), "files", "built and signed: extra.zip"),
        (
            route(f"actions/runs/{TAIL}/jobs?filter=latest&per_page=100", jobs=[]),
            "acceptance",
            "did not accept v0.9.101",
        ),
        (lambda github: github.artifacts.pop(101), "stable update", "run 33 has no stable-update.json any more"),
        (lambda github: github.artifacts.pop(104), "fresh install", "macOS: tail run 22 has no receipt any more"),
        (
            lambda github: github.receipts["Linux"]["cases"]["2"].update(status="FAIL"),
            "fresh install",
            "Linux: the fresh install is FAIL",
        ),
        (
            lambda github: github.receipts["macOS"]["candidate_release"].update(core_wheel_sha256="f" * 64),
            "fresh install",
            "macOS: the receipt is about other files",
        ),
        (lambda github: github.artifacts.pop(102), "performance", "run 33 has no performance.json any more"),
        (
            measured("candidate", web_footprint_mb=111),
            "performance",
            "worse than 0.9.99: Memory of the web server: 100 to 111 MB",
        ),
        (measured("candidate", cli_start_ms=None), "performance", "not measured: cli_start_ms"),
        (measured("stable", web_footprint_mb=0), "performance", "not measured: web_footprint_mb"),
        (attribute(app=None), "standard app", "is not published in the plugins repository"),
        (lambda github: github.app.update(profile="f" * 64), "standard app", "not the app that was accepted"),
        (lambda github: github.app.update(draft=True), "standard app", "is not published"),
        (attribute(latest="0.9.102"), "order", "Latest is 0.9.102, not older"),
        (
            attribute(pypi_used=9_994_300_001),
            "PyPI space",
            "9994 of 10000 MB used; the wheel (5.7 MB) does not fit",
        ),
        (attribute(pypi_used=None), "PyPI space", "cannot be read (TypeError"),
        (attribute(wheel_size=None), "PyPI space", f"the size of {WHEEL_NAME} is not known"),
    ],
)
def test_a_missing_proof_refuses_and_is_named(tmp_path, broken, missing, reason):
    github = GitHub()
    broken(github)
    done, lines = promote(github, tmp_path)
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
    done, lines = judged(github, open_bugs=said)
    assert done is False
    assert github.writes == []
    assert any(line.startswith("MISSING open bugs: ") and reason in line for line in lines)


def test_an_urgent_fix_needs_an_hour_on_beta_a_reason_and_every_other_proof(tmp_path):
    github = GitHub()
    github.contents[ACCEPTANCE]["at"] = iso(1)
    done, _ = promote(github, tmp_path, urgent="the updater\nloses settings")
    assert done is True
    assert github.contents["promotion.json"]["proofs"]["time on Beta"] == (
        "1.0 h of 24 h, shortened as urgent: the updater loses settings"
    )
    github = GitHub()
    github.contents[ACCEPTANCE]["at"] = iso(0.98)
    done, lines = judged(github, urgent="now")
    assert done is False
    assert "MISSING time on Beta: 59 min on Beta; also an urgent fix needs 60" in lines
    github.contents[ACCEPTANCE]["at"] = iso(2)
    assert judged(github, urgent="  ")[0] is False  # no reason, no urgency
    github.jobs[0]["conclusion"] = "failure"
    assert judged(github, urgent="now")[0] is False
    github = GitHub()
    github.contents.pop(ACCEPTANCE)
    done, lines = judged(github, urgent="now")
    assert done is False
    assert any(line.startswith("MISSING time on Beta: it is not accepted") for line in lines)


def test_files_changed_after_the_record_stop_the_promotion(tmp_path):
    github = GitHub()
    github.fail_after = 1
    with pytest.raises(chain.ChainError):
        promote(github, tmp_path)
    github.fail_after = None
    github.digests[MAC_APP] = "f" * 64
    done, lines = promote(github, tmp_path)
    assert done is False
    assert any(MAC_APP in line for line in lines if line.startswith("MISSING files"))
    assert github.prerelease is True


def test_pypi_must_serve_the_same_wheel_and_a_failed_upload_is_named(tmp_path):
    github = GitHub()
    github.pypi_wheel = "f" * 64
    with pytest.raises(promotion.PromotionError, match="PyPI serves another wheel"):
        promote(github, tmp_path)
    github = GitHub()
    github.pypi_result = "failure"
    with pytest.raises(promotion.PromotionError, match=r"pypi\.yml run 100 ended failure"):
        promote(github, tmp_path)
    github.pypi_result = "success"
    assert promote(github, tmp_path)[0] is True
    assert github.writes == [*FOUR[:3], *FOUR[2:]]


def test_a_running_upload_is_waited_for_and_not_doubled(tmp_path):
    github = GitHub()
    github.fail_after = 2
    with pytest.raises(chain.ChainError):
        promote(github, tmp_path)
    github.fail_after = None
    github.pypi_runs = [{"id": 7, "status": "in_progress"}]
    assert promote(github, tmp_path)[0] is True
    assert github.writes == [*FOUR[:2], "app"]


def test_an_app_that_does_not_follow_or_was_swapped_is_named(tmp_path):
    github = GitHub()
    github.app_follows = False
    with pytest.raises(promotion.PromotionError, match=r"app-v0\.9\.101 is still a pre-release"):
        promote(github, tmp_path)
    github.app["profile"] = "f" * 64
    with pytest.raises(promotion.PromotionError, match="not the app that was accepted"):
        promote(github, tmp_path)


def test_nothing_but_a_published_candidate_is_promoted(tmp_path):
    github = GitHub()
    github.routes[f"compare/{COMMIT}...main"] = {"status": "ahead"}
    github.prerelease = False
    with pytest.raises(promotion.PromotionError, match="was not cut on its release branch"):
        promote(github, tmp_path)
    github = GitHub()
    with pytest.raises(promotion.PromotionError, match="no promotion that counts; nothing goes to PyPI"):
        promotion.finish(github.world(), VERSION, say=lambda _: None)
    for version in ("0.9.99rc27", "0.9.101.dev3", "v0.9.101"):
        with pytest.raises(promotion.PromotionError, match="no plain number"):
            promotion.promote(GitHub().world(), promotion.Request(version), record=None, say=lambda _: None)
    with pytest.raises(promotion.PromotionError, match=r"v0\.9\.102 is not published"):
        promotion.promote(GitHub().world(), promotion.Request("0.9.102"), record=None, say=lambda _: None)


def test_only_promote_yml_and_only_for_a_release_operator(monkeypatch, capsys, tmp_path):
    asked = []
    monkeypatch.setattr(promotion, "promote", lambda _, wanted, record: asked.append((wanted.actor, record)) or True)
    monkeypatch.setattr(promotion, "finish", lambda _, version: asked.append(version))
    monkeypatch.setenv("RELEASE_OPERATORS", "owner, helper")
    workflow = f"{chain.REPOSITORY}/.github/workflows/promote.yml@refs/heads/main"
    monkeypatch.chdir(tmp_path)
    for ref, actor, code in (
        (workflow, "owner", 0),
        (workflow, "stranger", 1),
        (workflow, "", 1),
        (workflow.replace("main", "topic"), "owner", 1),
        ("", "owner", 1),  # by hand
    ):
        monkeypatch.setenv("GITHUB_WORKFLOW_REF", ref)
        monkeypatch.setenv("GITHUB_TRIGGERING_ACTOR", actor)
        assert promotion.main([VERSION, "--apply"]) == code
        assert promotion.main([VERSION, "--finish"]) == code
    assert asked == [("owner", Path("promotion.json")), VERSION]
    with pytest.raises(SystemExit):
        promotion.main([VERSION, "--apply", "../elsewhere.json"])  # no argument names the file
    assert "no release operator" in capsys.readouterr().err
    assert promotion.main([VERSION]) == 0  # anybody may look
    assert asked[-1] == ("owner", None)


def test_the_workflow_builds_and_signs_nothing_and_is_a_dry_run_by_default():
    text = (ROOT / ".github/workflows/promote.yml").read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    inputs = data[True]["workflow_dispatch"]["inputs"]  # yaml reads `on` as True
    assert set(data[True]) == {"workflow_dispatch"}
    assert inputs["apply"]["default"] is False
    assert data["concurrency"] == {"group": "core-release-latest", "cancel-in-progress": False, "queue": "max"}
    check, act, finish = (data["jobs"][name] for name in ("check", "promote", "finish"))
    stages = promotion.script("release_stage")
    assert [job["name"].replace("${{ inputs.version }}", "{}") for job in (check, act)] == list(stages.PROMOTE_JOBS)
    assert data["run-name"] == "Promote v${{ inputs.version }}${{ !inputs.apply && ' (dry run)' || '' }}"
    (kept,) = [step["with"] for step in act["steps"] if "upload-artifact" in step.get("uses", "")]
    assert (kept["name"], kept["path"]) == (stages.RECORD_ARTIFACT, stages.PROMOTION)
    assert finish["needs"] == "promote"
    assert finish["permissions"]["contents"] == "read"
    assert check["permissions"] == {"contents": "read", "actions": "read", "attestations": "read"}
    assert act["needs"] == "check"
    assert act["if"].startswith("inputs.apply && ")
    assert all("environment" not in job and "id-token" not in job["permissions"] for job in data["jobs"].values())
    assert re.findall(r"secrets\.(\w+)", text) == ["RELEASE_TOKEN"] * 2  # no Apple, no PyPI, no channel key
    assert not re.search(r"make build|uv build|codesign|notary|attest-build", text)
    for job_ in (check, act):
        (judged,) = [step for step in job_["steps"] if "release_promote.py" in step.get("run", "")]
        assert judged["shell"] == "bash"  # pipefail: tee does not hide a refusal
        assert ("--apply" in judged["run"]) is (job_ is act)
