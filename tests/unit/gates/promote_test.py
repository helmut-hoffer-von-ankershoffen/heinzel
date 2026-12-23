"""Gates of the way from a build to Beta and Stable: stages, the proofs of a promotion and the channel file."""

import hashlib
import json
from types import SimpleNamespace

import pytest

from tests._fail_closed import ENDED, GONE, UNFINISHED, Case, Gate, assert_fails_closed, failures, give, ids, script
from tests.unit import release_feed_test, release_promote_test, release_stage_test
from tests.unit.gates.release_test import SUBJECT, TIP, proofs

pytestmark = pytest.mark.unit

promotion, stages, feed, chain, cut = map(
    script, ("release_promote", "release_stage", "release_feed", "release_chain", "release_cut")
)
pypi, builds, speed = map(script, ("pypi_release", "dev_build", "release_performance"))
there, about = release_promote_test, release_stage_test
RC, NUMBER = "v0.9.100rc1", about.NUMBER
STRANGE = "9" * 40


# ------------------------------------------------------------------------------------------------ what a tag is


def ask_stage(evidence, _world):
    """Whether a public plain number is a release: Stable is offered it."""
    return stages.stage(evidence["tag"], evidence["origin"], evidence["release"]) == stages.RELEASE


def promoted_record():
    return Case(tag=NUMBER, origin=stages.BRANCH, release=about.record(prerelease=False, promoted=True))


def ask_signs(evidence, _world):
    return stages.signs(
        evidence["tag"], evidence["channels"], lambda: give(evidence["origin"]), lambda: give(evidence["release"])
    )


TAG_PATH, COMMIT_PATH = f"git/ref/tags/{NUMBER}", f"compare/{about.STAMP}...main"


def of_main(evidence):
    """GitHub about main and the runs, with what the case replaced."""
    facts = about.Promotions()
    facts.run = evidence.get("run", facts.run)
    facts.jobs = evidence.get("jobs", facts.jobs)
    facts.artifact = evidence.get("artifact", facts.artifact)
    facts.files = evidence.get("files", facts.files)
    replaced = evidence.get("answers", {})

    def read(path):
        return give(replaced[path]) if path in replaced else facts.read(path)

    return facts, read


def promoted():
    facts = about.Promotions()
    main = {path: about.of_main(path) for path in ("git/ref/heads/main", "branches/main", f"commits/{about.STAMP}")}
    return Case(
        run=facts.run,
        jobs=facts.jobs,
        artifact=facts.artifact,
        files=dict(facts.files),
        record=about.RECORD,
        operators="owner, helper",
        answers=Case(main),
    )


def ask_promoted(evidence, _world):
    facts, read = of_main(evidence)
    known = {"version": "0.9.100", "commit": about.STAMP, "wheel": "c" * 64}
    return stages.promoted_by(read, facts.download, evidence["record"], **known, operators=evidence["operators"])


def ask_ran(evidence, _world):
    _, read = of_main(evidence)
    return stages.ran_on_main(read, evidence["run"], stages.PROMOTE_WORKFLOW, f"Promote {NUMBER}", about.BASE)


def ask_kept(evidence, _world):
    facts, read = of_main(evidence)
    return stages.run_file(read, facts.download, about.RUN, stages.RECORD_ARTIFACT, stages.PROMOTION)


def ask_base(evidence, _world):
    _, read = of_main(evidence)
    return stages.base_on_main(read, about.STAMP)


def ask_commit(evidence, _world):
    return stages.tag_commit(lambda _path: give(evidence["ref"]), NUMBER)


RUN_FACTS = [("run", key) for key in ("id", "path", "event", "head_branch", "head_sha", "display_title", "repository")]
MAIN_FACTS = [
    ("answers", "git/ref/heads/main"),
    ("answers", "git/ref/heads/main", "ref"),
    ("answers", "git/ref/heads/main", "object", "sha"),
    ("answers", "branches/main", "protected"),
]
RED = "a script of a CI job: a crash ends it red (`SWALLOWING` in release_test.py)"
STAGES = [
    Gate(
        function=stages.stage,
        ask=ask_stage,
        good=promoted_record,
        parts=[
            ("origin",),
            ("release", "draft"),
            ("release", "prerelease"),
            ("release", "tag_name"),
            ("release", "assets"),
        ],
        also={
            "it is still a candidate": (("release", "prerelease"), True),
            "nobody promoted it": (("release",), about.record(prerelease=False)),
            "there is no release": (("release",), None),
            "a draft": (("release", "draft"), True),
            "a branch somewhere else": (("origin",), stages.ELSEWHERE),
            "a build": (("tag",), "v0.9.100.dev1"),
        },
        refusal=stages.StageError,
        crash=RED,
    ),
    Gate(
        function=stages.signs,
        ask=ask_signs,
        good=lambda: Case(tag=NUMBER, channels="rc, beta", origin=stages.BRANCH, release=None),
        parts=[("origin",)],
        sources=[],
        also={
            "plain numbers are off": (("channels",), "rc"),
            "no channels": (("channels",), ""),
            "a number of main": (("origin",), stages.MAIN),
            "it is public already": (("release",), about.record()),
            "it is a release already": (("release",), about.record(prerelease=False, promoted=True)),
            "GitHub can't be read": (("release",), OSError("no network")),
            "the branch can't be read": (("origin",), stages.StageError("no")),
        },
        refusal=stages.StageError,
    ),
    Gate(
        function=stages.tag_commit,
        ask=ask_commit,
        good=lambda: Case(ref={"ref": f"refs/tags/{NUMBER}", "object": {"type": "commit", "sha": TIP}}),
        parts=[("ref", "ref"), ("ref", "object"), ("ref", "object", "type"), ("ref", "object", "sha")],
        sources=[("ref",)],
        also={"a branch of that name": (("ref", "ref"), f"refs/heads/{NUMBER}")},
        refusal=stages.StageError,
        crash=RED,
    ),
    Gate(
        function=stages.base_on_main,
        ask=ask_base,
        good=promoted,
        parts=[*MAIN_FACTS, ("answers", f"commits/{about.STAMP}", "parents")],
        sources=[("answers", "git/ref/heads/main"), ("answers", "branches/main")],
        also={
            "a parent on no branch": (("answers", f"commits/{about.STAMP}", "parents"), [{"sha": STRANGE}]),
            "two parents": (("answers", f"commits/{about.STAMP}", "parents"), [{"sha": about.BASE}] * 2),
        },
        refusal=stages.StageError,
        crash=RED,
    ),
    Gate(
        function=stages.ran_on_main,
        ask=ask_ran,
        good=promoted,
        parts=[("run",), *RUN_FACTS, ("run", "head_repository"), *MAIN_FACTS],
        sources=[("answers", "git/ref/heads/main")],
        also={
            "a commit on no branch": (("run", "head_sha"), STRANGE),
            "a commit before the version": (("run", "head_sha"), "0" * 40),
            "a trial": (("run", "display_title"), f"Promote {NUMBER} (dry run)"),
            "a run of a push": (("run", "event"), "push"),
        },
        refusal=stages.StageError,
        fine={"run.id": "which run it is says whoever asked for it; any number is one"},
        crash=RED,
    ),
    Gate(
        function=stages.by_operator,
        ask=lambda e, _: stages.by_operator(e["run"], e["operators"]),
        good=promoted,
        parts=[("run", "actor"), ("run", "triggering_actor")],
        also={
            "somebody else": (("run", "actor"), {"login": "guest"}),
            "somebody else ran it again": (("run", "triggering_actor"), {"login": "guest"}),
            "nobody is an operator": (("operators",), ""),
        },
        crash=RED,
    ),
    Gate(
        function=stages.jobs_passed,
        ask=lambda e, _: stages.jobs_passed(lambda _p: give(e["answer"]), 7, ("One", "Two")),
        good=lambda: Case(
            answer={"jobs": [{"name": name, "status": "completed", "conclusion": "success"} for name in ("One", "Two")]}
        ),
        parts=[("answer", "jobs"), *(("answer", "jobs", 0, key) for key in ("name", "status", "conclusion"))],
        runs=[("answer", "jobs", 0)],
        sources=[("answer",)],
        crash=RED,
    ),
    Gate(
        function=stages.run_file,
        ask=ask_kept,
        good=promoted,
        parts=[("artifact", key) for key in ("name", "expired", "workflow_run")],
        also={
            "it is expired": (("artifact", "expired"), True),
            "another run made it": (("artifact", "workflow_run"), {"id": 8}),
            "two files": (("files",), {stages.PROMOTION: about.RECORD, "x": b""}),
            "another file": (("files",), {"x": about.RECORD}),
        },
        crash=RED,
    ),
    Gate(
        function=stages.promoted_by,
        ask=ask_promoted,
        good=promoted,
        parts=[*RUN_FACTS, ("run", "actor"), ("run", "triggering_actor"), ("jobs",), ("artifact", "expired")],
        also={
            "a record of another version": (("record",), about.RECORD.replace(b"0.9.100", b"0.9.101")),
            "a record nobody's run wrote": (("record",), about.RECORD + b" "),
            "the run wrote another": (("files",), {stages.PROMOTION: b"{}"}),
            "nobody is an operator": (("operators",), ""),
            **{f"a job ended {end}": (("jobs", 0, "conclusion"), end) for end in ENDED},
            **{f"a job is {state}": (("jobs", 0, "status"), state) for state in UNFINISHED},
        },
        refusal=stages.StageError,
        crash=RED,
    ),
]


# ------------------------------------------------------------------------------------------------ the proofs


def ask_proof(prove, *, accepted=True):
    """One proof of a promotion over a made-up GitHub with what the case replaced."""

    def ask(evidence, _world):
        github = there.GitHub()
        for name, value in evidence.items():
            if name == "routes":
                github.routes |= value
            elif name == "marker":
                github.contents["acceptance.json"] = value
            elif name not in {"asked", "facts"}:
                setattr(github, name, value)
        world = github.world()
        facts = promotion.gather(world, there.VERSION)
        for name, value in evidence.get("facts", {}).items():
            setattr(facts, name, value)
        if accepted:
            facts.marker = github.contents["acceptance.json"]
        return prove(world, facts, there.request(github, **evidence.get("asked", {})))

    return ask


def made(*names, **more):
    """The good evidence: these facts of the made-up GitHub, by name."""

    def good():
        github = there.GitHub()
        kept = {"marker": github.contents["acceptance.json"]}
        return Case({name: kept[name] if name in kept else getattr(github, name) for name in names} | more)

    return good


CI_PATH = f"actions/runs/{there.CI}"
TAIL_JOBS = f"actions/runs/{there.TAIL}/jobs?filter=latest&per_page=100"


def ci_evidence():
    github = there.GitHub()
    return Case(routes=Case({CI_PATH: github.routes[CI_PATH]}), jobs=github.jobs)


def acceptance():
    github = there.GitHub()
    paths = (f"actions/runs/{there.TAIL}", TAIL_JOBS)
    return Case(marker=github.contents["acceptance.json"], routes=Case({path: github.routes[path] for path in paths}))


def bugs(**more):
    return Case(open_bugs=there.GitHub().bugs(**more))


def beta_for(hours):
    """The facts of a release published `hours` ago; its acceptance is a day older."""
    github = there.GitHub()
    return {"release": github.release() | {"published_at": there.iso(hours)}}


UPDATE, SPEED = promotion.STABLE_UPDATE, promotion.PERFORMANCE
OF_THE_FILES = ("schema", "project", "version", "commit", "wheel_sha256", "from", "run_id")
REFUSED = (promotion.PromotionError, promotion.script("release_chain").ChainError)
STAGED = promotion.script("release_stage").StageError
RULES = promotion.script("release_candidate").CandidateError
"""`judge` counts each of these, and everything in UNREADABLE, as a missing proof."""
MISSING = "`judge` counts what cannot be read as a missing proof (`promotion.judge` in this table)"
PROOFS = [
    Gate(
        function=promotion.prove_files,
        ask=ask_proof(promotion.prove_files),
        good=made("manifest", "signed", "digests"),
        parts=[
            ("manifest", "files", there.WHEEL_NAME),
            ("manifest", "producer", "source_ref"),
            ("signed", there.WHEEL_NAME),
            ("signed", there.MAC_APP),
        ],
        also={
            "another Mac app": (("digests", there.MAC_APP), "9" * 64),
            "one file more": (("digests", "extra.txt"), "9" * 64),
            "built from main": (("manifest", "producer", "source_ref"), "refs/heads/main"),
        },
        refusal=REFUSED,
        crash=MISSING,
    ),
    Gate(
        function=promotion.prove_tests,
        ask=ask_proof(promotion.prove_tests),
        good=ci_evidence,
        parts=[
            *(("routes", CI_PATH, key) for key in ("status", "conclusion", "path", "event", "head_sha", "head_branch")),
            ("jobs",),
            ("jobs", 0),
            ("jobs", 0, "conclusion"),
        ],
        also={
            "a rerun nobody can read": (("routes", CI_PATH, "run_attempt"), 2),
            **{f"the run ended {end}": (("routes", CI_PATH, "conclusion"), end) for end in ENDED},
            **{f"a job is {state}": (("jobs", 0, "status"), state) for state in UNFINISHED},
        },
        refusal=(*REFUSED, RULES),
        crash=MISSING,
    ),
    Gate(
        function=promotion.prove_acceptance,
        ask=ask_proof(promotion.prove_acceptance),
        good=acceptance,
        parts=[
            *(
                ("marker", key)
                for key in ("schema", "project", "version", "wheel_sha256", "accepted", "acceptance_run")
            ),
            *(("routes", f"actions/runs/{there.TAIL}", key) for key in ("path", "event", "display_title", "head_sha")),
            ("routes", TAIL_JOBS, "jobs"),
        ],
        runs=[("routes", TAIL_JOBS, "jobs", 0)],
        refusal=(*REFUSED, STAGED),
        crash=MISSING,
    ),
    Gate(
        function=promotion.prove_app,
        ask=ask_proof(promotion.prove_app),
        good=made("app", "marker"),
        parts=[("app", "draft"), ("app", "profile"), ("marker", "profile_sha256")],
        also={"no app": (("app",), None), "a draft": (("app", "draft"), True)},
        refusal=REFUSED,
        crash=MISSING,
    ),
    Gate(
        function=promotion.app_profile,
        ask=lambda e, _: promotion.app_profile(
            e["app"], SimpleNamespace(marker={"profile_sha256": there.PROFILE}), there.VERSION
        ),
        good=lambda: Case(
            app={"draft": False, "assets": [{"name": "standard.json", "digest": f"sha256:{there.PROFILE}"}]}
        ),
        parts=[("app", "draft"), ("app", "assets"), ("app", "assets", 0, "digest")],
        also={"no app": (("app",), None)},
        refusal=REFUSED,
        crash=MISSING,
    ),
    Gate(
        function=promotion.prove_beta,
        ask=ask_proof(promotion.prove_beta),
        good=made("marker", "now"),
        parts=[("marker", "at")],
        also={
            "nobody accepted it": (("marker",), {}),
            "an hour ago": (("marker", "at"), there.iso(1)),
            "tomorrow": (("marker", "at"), there.iso(-24)),
            "no zone": (("marker", "at"), "2026-12-29T00:00:00"),
        },
        refusal=REFUSED,
        crash=MISSING,
    ),
    Gate(  # the same proof for an urgent fix: shorter, never nothing
        function=promotion.prove_beta,
        ask=ask_proof(promotion.prove_beta),
        good=lambda: made("marker", "now")() | {"asked": {"urgent": "the updater is broken"}, "facts": beta_for(1)},
        also={
            "a minute ago": (("facts",), beta_for(1 / 60)),
            "no reason": (("asked",), {"urgent": "  "}),
        },
        refusal=REFUSED,
        crash=MISSING,
    ),
    Gate(
        function=promotion.prove_fresh,
        ask=ask_proof(promotion.prove_fresh),
        good=made("receipts", "marker"),
        parts=[
            ("receipts", "Linux", "candidate_release"),
            ("receipts", "macOS", "candidate_release", "core_wheel_sha256"),
            ("receipts", "Linux", "cases"),
            ("receipts", "macOS", "cases", "2", "status"),
        ],
        also={
            "nobody accepted it": (("marker",), {}),
            "it failed on a Mac": (("receipts", "macOS", "cases", "2", "status"), "FAIL"),
            "it was skipped on Linux": (("receipts", "Linux", "cases", "2", "status"), "SKIPPED"),
            "another run": (("marker", "acceptance_run"), 99),
        },
        refusal=REFUSED,
        crash=MISSING,
    ),
    Gate(
        function=promotion.prove_stable_update,
        ask=ask_proof(promotion.prove_stable_update),
        good=made("kept", "updates"),
        parts=[
            *(("kept", UPDATE, key) for key in (*OF_THE_FILES, "updated", "returned")),
            *(("updates", 0, key) for key in ("path", "event", "head_branch", "head_sha", "display_title", "actor")),
        ],
        runs=[("updates", 0)],
        also={
            "the update failed": (("kept", UPDATE, "updated"), False),
            "the way back failed": (("kept", UPDATE, "returned"), False),
            "no run": (("updates",), []),
        },
        refusal=(*REFUSED, STAGED),
        crash=MISSING,
    ),
    Gate(
        function=promotion.from_update_run,
        ask=ask_proof(lambda world, facts, request: promotion.from_update_run(world, facts, request, UPDATE)),
        good=made("kept", "updates"),
        parts=[("kept", UPDATE, key) for key in OF_THE_FILES],
        runs=[("updates", 0)],
        refusal=(*REFUSED, STAGED),
        crash=MISSING,
    ),
    Gate(
        function=promotion.prove_performance,
        ask=ask_proof(promotion.prove_performance),
        good=made("kept", "updates"),
        parts=[
            *(("kept", SPEED, key) for key in (*OF_THE_FILES, "variants")),
            ("kept", SPEED, "variants", "stable"),
            ("kept", SPEED, "variants", "candidate"),
            *(("kept", SPEED, "variants", "candidate", metric) for metric in speed.METRICS),
        ],
        runs=[("updates", 0)],
        also={"it is slower": (("kept", SPEED, "variants", "candidate"), dict.fromkeys(speed.METRICS, 1000.0))},
        refusal=(*REFUSED, STAGED),
        crash=MISSING,
    ),
    Gate(
        function=speed.judge,
        ask=lambda e, _: not any(speed.judge(e["stable"], e["candidate"])),
        good=lambda: Case({side: dict.fromkeys(speed.METRICS, 100.0) for side in ("stable", "candidate")}),
        parts=[(side, metric) for side in ("stable", "candidate") for metric in speed.METRICS],
        also={"slower": (("candidate",), dict.fromkeys(speed.METRICS, 1000.0)), "nothing measured": (("stable",), {})},
    ),
    Gate(
        function=promotion.prove_bugs,
        ask=ask_proof(promotion.prove_bugs),
        good=lambda: Case(asked=bugs()),
        parts=[("asked", "open_bugs")],
        also={
            "one is open": (("asked",), {"open_bugs": there.GitHub().bugs("hz-1")}),
            "another version": (("asked",), bugs(version="0.9.99")),
            "an old list": (("asked",), bugs(checked_at=there.iso(48))),
            "a list of tomorrow": (("asked",), bugs(checked_at=there.iso(-24))),
            "no time": (("asked",), bugs(checked_at=None)),
            "no list": (("asked",), {"open_bugs": json.dumps({"version": there.VERSION, "checked_at": there.iso(0)})}),
            "a text for a list": (("asked",), bugs(open="none")),
        },
        refusal=REFUSED,
        crash=MISSING,
    ),
    Gate(
        function=promotion.prove_order,
        ask=ask_proof(promotion.prove_order),
        good=lambda: Case(facts=Case(latest=there.STABLE)),
        parts=[("facts", "latest")],
        also={
            "a newer one is Stable": (("facts", "latest"), "0.9.102"),
            "it is Stable": (("facts", "latest"), there.VERSION),
        },
        refusal=REFUSED,
        crash=MISSING,
    ),
    Gate(
        function=promotion.prove_space,
        ask=ask_proof(promotion.prove_space),
        good=made("pypi_used", "wheel_size"),
        parts=[("wheel_size",)],
        also={"PyPI is full": (("pypi_used",), 10**10), "no size": (("wheel_size",), 0)},
        refusal=REFUSED,
        crash=MISSING,
    ),
]


def ask_all(evidence, _world):
    """The whole judgement of a promotion."""
    github = there.GitHub()
    setattr(github, evidence["name"], evidence["value"])
    world = github.world()
    asked = there.request(github, **evidence["asked"])
    return all(one.good for one in promotion.judge(world, promotion.gather(world, there.VERSION), asked))


PROMOTION = [
    Gate(
        function=promotion.judge,
        ask=ask_all,
        good=lambda: Case(name="fail_after", value=None, asked={}),
        also={
            "one proof is missing": ((), Case(name="updates", value=[], asked={})),
            "one can't be read": ((), Case(name="receipts", value=None, asked={})),
            "a crash inside one": ((), Case(name="kept", value={}, asked={})),
            "a bug is open": (("asked",), {"open_bugs": there.GitHub().bugs("hz-1")}),
            "nobody asked about bugs": (("asked",), {"open_bugs": ""}),
        },
        refusal=REFUSED,
    ),
    Gate(
        function=promotion.allowed,
        ask=lambda e, _: promotion.allowed(e["actor"], e["operators"]),
        good=lambda: Case(actor="owner", operators="owner, helper"),
        also={
            "somebody else": (("actor",), "guest"),
            "nobody": (("actor",), ""),
            "no operators": (("operators",), ""),
            "a part of a name": (("actor",), "own"),
        },
    ),
]


# ------------------------------------------------------------------------------------------------ the upload


def ask_promotion(evidence, world):
    """The upload of a promoted number: which run promoted it."""
    kept = script("release_stage")
    facts = about.Promotions()
    release = {
        "assets": [
            {"name": stages.PROMOTION, "digest": f"sha256:{evidence['digest']}"},
            {"name": "heinzel-0.9.100-py3-none-any.whl", "digest": f"sha256:{'c' * 64}"},
        ]
    }
    siblings = {"release_stage": kept, "release_chain": chain}
    world.patch.setattr(pypi, "_sibling", siblings.__getitem__)
    world.patch.setattr(chain, "fetch", lambda _: give(evidence["record"]))
    world.patch.setattr(chain, "get", facts.read)
    world.patch.setattr(chain, "download_artifact", facts.download)
    world.patch.setenv("RELEASE_OPERATORS", evidence["operators"])
    return pypi.verify_promotion(NUMBER, about.STAMP, release)


def ask_file(evidence, world):
    """One file of a release against the provenance GitHub verified."""
    file = world.tmp / SUBJECT
    file.write_bytes(evidence["bytes"])
    found = evidence["proofs"]
    digest = hashlib.sha256(b"wheel").hexdigest()
    if isinstance(found, list) and found:
        found[0]["verificationResult"]["statement"]["subject"][0]["digest"] = {"sha256": digest}
    world.patch.setattr(pypi, "_gh", lambda *_: give(found))
    return pypi.verify_file(file, evidence["manifest"], TIP, "v1.2.3")


def ask_signed(evidence, world):
    """The three files of the core with their signed manifest."""
    names = pypi.core_files("v1.2.3")
    manifest = {
        "schema": 1,
        "project": "heinzel",
        "version": "1.2.3",
        "commit": TIP,
        "files": dict.fromkeys(names, "a" * 64),
        "producer": {"run_id": 5},
    } | evidence["manifest"]
    if evidence["text"] is not GONE:
        text = json.dumps(manifest) if evidence["text"] is None else evidence["text"]
        (world.tmp / "artifact-manifest.json").write_text(text)
    world.patch.setattr(pypi, "_gh", lambda *_: give(evidence["github"]))
    for name in ("verify_producer", "verify_assets", "verify_file"):
        world.patch.setattr(pypi, name, lambda *_, _of=name: give(evidence[_of]))
    return pypi.verify_signed(world.tmp, "v1.2.3", {}, TIP)


UPLOAD = [
    Gate(
        function=pypi.verify_promotion,
        ask=ask_promotion,
        good=lambda: Case(
            record=about.RECORD, digest=hashlib.sha256(about.RECORD).hexdigest(), operators="owner, helper"
        ),
        parts=[("digest",)],
        sources=[],
        also={
            "another record": (("record",), about.RECORD + b" "),
            "it is gone": (("record",), LookupError("no file")),
            "GitHub is away": (("record",), RuntimeError("no network")),
            "nobody is an operator": (("operators",), ""),
        },
        refusal=pypi.ReleaseError,
    ),
    Gate(
        function=pypi.verify_file,
        ask=ask_file,
        good=lambda: proofs() | {"bytes": b"wheel"},
        also={
            "other bytes": (("bytes",), b"other"),
            "no proof": (("proofs",), []),
            "gh refuses it": (("proofs",), pypi.ReleaseError("gh")),
        },
        refusal=pypi.ReleaseError,
    ),
    Gate(
        function=pypi.verify_signed,
        ask=ask_signed,
        good=lambda: Case(
            manifest={}, text=None, github={}, verify_producer=None, verify_assets=None, verify_file=None
        ),
        also={
            "no manifest": (("text",), GONE),
            "a cut manifest": (("text",), '{"schema": 1'),
            "a list": (("text",), "[]"),
            "another format": (("manifest",), {"schema": 2}),
            "true for a one": (("manifest",), {"schema": True}),
            "another project": (("manifest",), {"project": "other"}),
            "one field more": (("manifest",), {"x": 1}),
            "no producer": (("manifest",), {"producer": {}}),
            "one file more": (("manifest",), {"files": dict.fromkeys((*pypi.core_files("v1.2.3"), "x"), "a")}),
            "one file less": (("manifest",), {"files": {}}),
            "GitHub can't be read": (("github",), pypi.ReleaseError("gh")),
            "another producer": (("verify_producer",), pypi.ReleaseError("no")),
            "other files": (("verify_assets",), pypi.ReleaseError("no")),
            "no provenance": (("verify_file",), pypi.ReleaseError("no")),
        },
        refusal=pypi.ReleaseError,
    ),
]


# ------------------------------------------------------------------------------------------------ the channel file


def ask_wheel(evidence, world):
    """The wheel a channel names: our own workflow built it, from the commit its tag names."""

    def run(words):
        if words[1] == "release":
            (type(world.tmp)(words[-1]) / words[words.index("-p") + 1]).write_bytes(evidence["bytes"])
        else:
            assert words[words.index("--source-digest") + 1] == TIP
        return give(evidence["download" if words[1] == "release" else "attested"])

    named = SimpleNamespace(tag_commit=lambda *_: give(evidence["commit"]))
    fake = SimpleNamespace(
        load_script=lambda _: named, get=None, BUILD=chain.BUILD, REPOSITORY=chain.REPOSITORY, run=run
    )
    feed.verify_wheel(fake, "0.9.100", hashlib.sha256(b"wheel").hexdigest())
    return "passed"


def ask_entry(evidence, world):
    """What a channel offers: an accepted release whose acceptance is about its own wheel."""
    world.patch.setattr(feed, "verify_wheel", lambda *_: give(evidence["wheel"]))
    fake = SimpleNamespace(
        marker_of=lambda _: evidence["marker"],
        asset_digest=lambda *_: evidence["digest"],
        accepting_run=lambda *_: give(evidence["run"]),
        get=None,
    )
    return feed.entry(fake, {"tag_name": NUMBER, "published_at": "2026-12-29T00:00:00Z"})


def ask_content(evidence, _world):
    """The next channel file against the one online: nothing goes back, nothing withdrawn returns."""
    found = {"beta": evidence["new"], "dev": None}
    before = {"channels": {"beta": evidence["old"], "dev": None}, "withdrawn": evidence["withdrawn"]}
    return feed.content(found, before, "0.9.99", lambda _: evidence["public"])


def online():
    return json.loads((release_feed_test.SHARED / "current.json").read_bytes())


def ask_online(evidence, _world):
    return feed.verified(json.dumps(evidence["file"]).encode(), evidence["key"])


def ask_pem(evidence, world):
    """OpenSSL's word on a signature."""
    done = SimpleNamespace(returncode=evidence["code"], stdout=b"")
    world.patch.setattr(feed, "openssl", lambda *_: give(evidence["fails"]) or done)
    return feed.PemKey(world.tmp / "key", b"p").verify(b"signature", b"message")


KEY = release_feed_test.KEY
MARKER = {"schema": 1, "version": "0.9.100", "wheel_sha256": "b" * 64, "accepted": True}
TAIL_PATH = f"actions/runs/{there.TAIL}"


def ask_accepting(evidence, _world):
    """Which run accepted a release; its marker alone proves nothing."""
    github = there.GitHub()
    github.routes |= evidence["routes"]
    return chain.accepting_run(github.read, there.VERSION, evidence["marker"])


def ask_tested(evidence, world):
    """Whether main's head may be built now."""
    rules = script("release_base")
    world.patch.setattr(builds, "script", lambda _: rules)
    world.patch.setattr(rules, "candidate_module", lambda: SimpleNamespace(command=None))
    world.patch.setattr(rules, "decide", lambda *_: SimpleNamespace(sha=give(evidence)))
    return builds.tested(TIP) == ""


CHANNELS = [
    Gate(
        function=chain.accepting_run,
        ask=ask_accepting,
        good=acceptance,
        parts=[
            ("marker", "accepted"),
            ("marker", "acceptance_run"),
            *(("routes", TAIL_PATH, key) for key in ("path", "event", "head_branch", "head_sha", "display_title")),
            ("routes", TAIL_JOBS, "jobs"),
        ],
        runs=[("routes", TAIL_JOBS, "jobs", 0)],
        sources=[("routes", TAIL_PATH), ("routes", TAIL_JOBS)],
        refusal=(chain.ChainError, STAGED),
        crash=RED,
    ),
    Gate(
        function=builds.tested,
        ask=ask_tested,
        good=lambda: TIP,
        also={
            "an older commit is the newest tested one": ((), STRANGE),
            "it is not tested yet": ((), script("release_base").Wait("runs")),
            "its tests failed": ((), script("release_base").BaseError("red")),
            **{label: ((), failure) for label, failure in failures().items()},
        },
    ),
    Gate(
        function=cut.candidate_only,
        ask=lambda e, _: cut.candidate_only(e["tag"], e["channels"]) or "passed",
        good=lambda: Case(tag=NUMBER, channels="rc, beta"),
        also={
            "plain numbers are off": (("channels",), "rc"),
            "an rc while they are on": (("tag",), RC),
            "a build": (("tag",), "v0.9.100.dev1"),
            "no tag": (("tag",), ""),
        },
        refusal=cut.CutError,
    ),
    Gate(
        function=feed.verify_wheel,
        ask=ask_wheel,
        good=lambda: Case(bytes=b"wheel", commit=TIP, download="", attested=""),
        also={
            "other bytes": (("bytes",), b"other"),
            "no such tag": (("commit",), stages.StageError("no")),
            "gh can't load it": (("download",), chain.ChainError("gh")),
            "nobody attested it": (("attested",), chain.ChainError("gh")),
        },
        refusal=(feed.FeedError, chain.ChainError, stages.StageError),
    ),
    Gate(
        function=feed.entry,
        ask=ask_entry,
        good=lambda: Case(marker=dict(MARKER), digest="b" * 64, run=5, wheel=None),
        parts=[("marker", key) for key in MARKER] + [("digest",)],
        also={
            "no marker": (("marker",), None),
            "it was refused": (("marker", "accepted"), False),
            "no run accepted it": (("run",), chain.ChainError("no")),
            "the wheel is another": (("wheel",), feed.FeedError("no")),
        },
        refusal=(feed.FeedError, chain.ChainError),
    ),
    Gate(
        function=feed.content,
        ask=ask_content,
        good=lambda: Case(new={"version": "0.9.101"}, old={"version": "0.9.100"}, withdrawn=[], public=True),
        also={
            "a cut list": (("new",), None),
            "an older one": (("new",), {"version": "0.9.100rc1"}),
            "a withdrawn one": (("withdrawn",), ["0.9.101"]),
        },
        refusal=feed.FeedError,
    ),
    Gate(
        function=feed.verified,
        ask=ask_online,
        good=lambda: Case(file=online(), key=KEY),
        parts=[("file", "signatures")],
        also={
            "another key": (("key",), release_feed_test.TestKey(bytes(32))),
            "another payload": (("file", "payload"), "e30="),
            "nobody signed it": (("file", "signatures"), []),
            "another name of the key": (("file", "signatures", 0, "key"), "x"),
            "another signature": (("file", "signatures", 0, "signature"), "AAAA"),
        },
        refusal=feed.FeedError,
        crash=RED,
    ),
    Gate(
        function=feed.PemKey.verify,
        ask=ask_pem,
        good=lambda: Case(code=0, fails=None),
        also={
            "OpenSSL says no": (("code",), 1),
            "it was stopped": (("code",), -9),
            "it is not there": (("fails",), OSError("no openssl")),
        },
    ),
    Gate(
        function=builds.accepted,
        ask=lambda release, _: builds.accepted(release),
        good=lambda: {"assets": [{"name": "acceptance.json"}]},
        parts=[("assets",)],
        also={"another file": (("assets", 0, "name"), "x"), "no name": (("assets",), [{}])},
        crash="`main` then ends with an error and deletes nothing",
    ),
]

GATES = [*STAGES, *PROOFS, *PROMOTION, *UPLOAD, *CHANNELS]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_a_gate_on_the_way_to_stable_refuses_what_it_cannot_read(gate):
    assert_fails_closed(gate)
