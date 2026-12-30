# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Make a candidate on Beta the Stable release: the very same files, nothing built and nothing signed (ADR 0114).

  release_promote.py X.Y.Z                    dry run, here or in CI: judge every proof, say what would happen
  release_promote.py X.Y.Z --apply            steps 1 and 2; writes the record to promotion.json here too
  release_promote.py X.Y.Z --finish           steps 3 and 4, once 1 and 2 are done
      --open-bugs JSON    who knows the bugs says so: {"version": "X.Y.Z", "checked_at": "ISO time", "open": []}
      --urgent REASON     an urgent fix needs URGENT_MINUTES on Beta, not BETA_HOURS; it replaces no other proof

Only `promote.yml` applies: PyPI takes the wheel only with a record that one of its runs wrote (`promoted_by` in
`scripts/release_stage.py`). Every proof is about exactly this version and is read now; a missing one refuses by name:

  files          every file on the release is the signed original of the tag's own build, the Mac apps like the wheel
  tests          the one CI run on the candidate's commit ran the complete inventory, every job green
  acceptance     the release's accepted `acceptance.json`, bound to the wheel, from a trusted tail run
  fresh install  that tail run installed the app on clean Macs and Linux machines (case 2 of its receipts)
  standard app   app-vX.Y.Z is the pre-release that was accepted, by its profile's digest
  time on Beta   BETA_HOURS since the candidate was accepted and public
  stable update  a run of `stable-update.yml` by an operator: a copy of today's Stable went to it, and back
  performance    the same run: start, quiet CPU and memory are not worse than Stable's, measured beside it
  open bugs      no open P0 or P1 against it, said at most BUGS_MINUTES ago
  order          it is newer than Latest
  PyPI space     the wheel fits into PyPI's storage limit; above 80 % of it, where rc candidates stop, a warning

Then, each step skipped when it is done already, so a stopped promotion is resumed by running it again:

  1. `promotion.json` on the release: the proofs, who promoted it, and the digest of every file
  2. the pre-release flag cleared and Latest set, in one call; never while Latest is newer
  3. `pypi.yml` at the tag uploads the same wheel; PyPI must then serve the same sha256
  4. the plugins repository makes app-vX.Y.Z, unchanged, its Latest

Judging is skipped only for a record that `promoted_by` accepts already. Whatever else lies on the release, a record
made by hand and a flag cleared by hand too, is judged as if it were not there, and a new record is written: a run
never vouches for something it did not judge. Exit 0 done or promotable, 1 refused.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
BETA_HOURS = 24
URGENT_MINUTES = 60
BUGS_MINUTES = 60
STABLE_UPDATE = "stable-update.json"
PERFORMANCE = "performance.json"
STABLE_UPDATE_WORKFLOW = ".github/workflows/stable-update.yml"
"""The workflow whose run keeps both files, each as an artifact of its own name. They are read from the run itself, so
nothing of them lies on the release. `judge` of scripts/release_performance.py is asked again here."""
FRESH_INSTALL_CASE = "2"
"""`uvx heinzel` on a machine without hz, in scripts/acceptance/run_acceptance.py."""
RECORD = Path("promotion.json")
"""Where `--apply` leaves the record for promote.yml to keep as its artifact; no argument names it."""
CHANGING = frozenset({"promotion.json", "release-record.json"})
"""Records that a later run may write again: the promotion's own and the tail's stage table."""
UNSIGNED = CHANGING | {"acceptance.json", "provenance.intoto.jsonl", "provenance.sigstore.json"}
"""What Publish's provenance can not cover: later records and the provenance itself. Nobody installs any of them."""
KEPT_VERDICT = re.compile(r"acceptance-run-[1-9][0-9]*\.json")
PYPI_WORKFLOW = "pypi.yml"
PYPI_WAIT, PYPI_SERVES_WAIT, APP_WAIT, POLL = 1800, 300, 2400, 15
UNREADABLE = (ValueError, RuntimeError, LookupError, TypeError, AttributeError, OSError, subprocess.SubprocessError)


class PromotionError(RuntimeError):
    """The promotion must not go on: the reason is in the message."""


def script(name: str) -> ModuleType:
    """`scripts/NAME.py` of this checkout, loaded by path once.

    Raises:
        PromotionError: It cannot be loaded.
    """
    key = f"_release_promote_{name}"
    if key not in sys.modules:
        spec = importlib.util.spec_from_file_location(key, Path(__file__).with_name(f"{name}.py"))
        if spec is None or spec.loader is None:  # pragma: no cover - a file path always has a source loader
            msg = f"scripts/{name}.py cannot be loaded"
            raise PromotionError(msg)
        module = importlib.util.module_from_spec(spec)
        sys.modules[key] = module
        spec.loader.exec_module(module)
    return sys.modules[key]


@dataclass(frozen=True)
class World:
    """Everything outside this script; the tests replace it."""

    read: Callable[[str], Any]
    fetch: Callable[[str], bytes]
    download: Callable[[int], bytes]
    run: Callable[[list[str]], str]
    pypi: Callable[[str], str | None]
    signed: Callable[[str, dict[str, Any], str], tuple[dict[str, Any], dict[str, str]]]
    """The signed manifest, and the sha256 of each release file whose provenance was verified."""
    read_app: Callable[[str], dict[str, Any] | None]
    run_plugins: Callable[[list[str]], str]
    pypi_used: Callable[[], int]
    """The bytes PyPI holds of the project."""
    operators: str = ""
    """RELEASE_OPERATORS: who may have started the runs that count."""
    now: Callable[[], datetime] = lambda: datetime.now(UTC)
    sleep: Callable[[float], None] = time.sleep


@dataclass(frozen=True)
class Request:
    """What the caller asks for."""

    version: str
    open_bugs: str = ""
    urgent: str = ""
    actor: str = ""


@dataclass
class Facts:
    """The release as GitHub shows it now."""

    commit: str
    release: dict[str, Any]
    latest: str
    """What Stable users have; the one before, when this version is Latest without a promotion that counts."""
    wheel: str
    marker: dict[str, Any] = field(default_factory=dict)


def need(condition: object, message: str) -> None:
    """Refuse with `message` unless `condition` holds.

    Raises:
        PromotionError: The condition does not hold.
    """
    if not condition:
        raise PromotionError(message)


def digests(release: dict[str, Any]) -> dict[str, str]:
    """The provider sha256 of every file of the release, without the records that a later run may write again.

    Raises:
        PromotionError: A file has no unique digest.
    """
    found: dict[str, str] = {}
    for asset in release.get("assets") or []:
        name = str(asset.get("name"))
        digest = script("release_chain").asset_digest(release, name)
        need(digest and asset.get("state", "uploaded") == "uploaded", f"{name} has no unique digest on GitHub")
        if name not in CHANGING:
            found[name] = digest
    return found


def raw_document(world: World, facts: Facts, name: str) -> bytes:
    """The bytes of the file `name` of the release, bound to the provider digest.

    Raises:
        PromotionError: It is missing or differs from its digest.
    """
    chain = script("release_chain")
    tag = facts.release["tag_name"]
    digest = chain.asset_digest(facts.release, name)
    need(digest, f"{tag} has no {name}")
    raw = world.fetch(f"https://github.com/{chain.REPOSITORY}/releases/download/{tag}/{name}")
    need(chain.hashlib.sha256(raw).hexdigest() == digest, f"{name} differs from its digest on GitHub")
    return raw


def document(world: World, facts: Facts, name: str) -> dict[str, Any]:
    """The JSON file `name` of the release.

    Raises:
        PromotionError: It is missing, differs from its digest or is no JSON object.
    """
    data = json.loads(raw_document(world, facts, name))
    need(isinstance(data, dict), f"{name} is no JSON object")
    return dict(data)


def moment(text: object) -> datetime:
    """An ISO time with its zone.

    Raises:
        PromotionError: It is none.
    """
    try:
        found = datetime.fromisoformat(str(text))
    except ValueError:
        found = datetime.min  # noqa: DTZ901 - refused just below
    need(found.tzinfo is not None, f"{text!r} is no time with a time zone")
    return found


# ------------------------------------------------------------------------------------------------ the proofs
def prove_files(world: World, facts: Facts, request: Request) -> str:
    """Every published file is the signed original of the tag's own build; only the known records are not signed."""
    manifest, verified = world.signed(f"v{request.version}", facts.release, facts.commit)
    wheel = f"heinzel-{request.version}-py3-none-any.whl"
    need(manifest.get("files", {}).get(wheel) == facts.wheel, "the signed manifest names another wheel")
    need(
        manifest.get("producer", {}).get("source_ref") == f"refs/tags/v{request.version}",
        "the files were not built at the candidate's own tag",
    )
    published = digests(facts.release)
    foreign = sorted(
        name
        for name, digest in published.items()
        if verified.get(name) != digest and name not in UNSIGNED and not KEPT_VERDICT.fullmatch(name)
    )
    need(not foreign, f"not the files Publish built and signed: {', '.join(foreign[:5])}")
    need(verified.get(wheel) == facts.wheel, "the wheel's provenance was not verified")
    return f"wheel {facts.wheel[:12]}, {len(verified)} signed files"


def prove_tests(world: World, facts: Facts, request: Request) -> str:
    """The one CI run on the candidate's commit passed the complete inventory; a rerun counts as for a final."""
    rules = script("release_candidate")
    head = facts.commit
    listed = world.read(f"actions/workflows/ci.yml/runs?head_sha={head}&per_page=100&page=1") or {}
    need(listed.get("total_count") != 0, f"no CI run on {head[:9]}: dispatch ci.yml on release/v{request.version}")
    number = rules.discover(world.read, head)
    run = world.read(f"actions/runs/{number}")
    need(run.get("status") == "completed", f"CI run {number} is still running")
    need(run.get("conclusion") == "success", f"CI run {number} ended {run.get('conclusion')}")
    need(
        run.get("path") == rules.WORKFLOW
        and run.get("event") == "workflow_dispatch"
        and run.get("head_sha") == head
        and run.get("head_branch") == f"release/v{request.version}"
        and all((run.get(key) or {}).get("full_name") == rules.REPOSITORY for key in ("repository", "head_repository")),
        f"CI run {number} is not the dispatched run of release/v{request.version}",
    )
    attempt = run["run_attempt"]
    every = rules.job_inventory(world.read, number, attempt)
    jobs = {job["name"]: job for job in rules.quarantine_lane(every, number, head, attempt)}
    wanted = rules.expected_jobs("workflow_dispatch")
    odd = sorted(set(jobs) ^ set(wanted))
    need(not odd, f"CI run {number} is not the complete inventory: {', '.join(odd[:5])}")
    bad = sorted(
        name
        for name, conclusion in wanted.items()
        if jobs[name].get("status") != "completed"
        or jobs[name].get("conclusion") != conclusion
        or jobs[name].get("head_sha") != head
        or (conclusion == "success" and not jobs[name].get("runner_id"))
    )
    need(not bad, f"CI run {number}: {', '.join(bad[:5])} did not run and pass")
    attempts = {
        earlier: {
            "run": world.read(f"actions/runs/{number}/attempts/{earlier}"),
            "jobs": rules.job_inventory(world.read, number, earlier),
        }
        for earlier in range(1, attempt)
    }
    rules.rerun_history(run, every, attempts, head)
    return f"CI run {number} attempt {attempt}, {len(jobs)} jobs on {head[:9]}"


def prove_acceptance(world: World, facts: Facts, request: Request) -> str:
    """The accepted marker of exactly this wheel, written by a trusted first-attempt tail run."""
    chain = script("release_chain")
    marker = document(world, facts, chain.MARKER)
    need(
        marker.get("schema") == 1
        and marker.get("project") == "heinzel"
        and marker.get("version") == request.version
        and marker.get("wheel_sha256") == facts.wheel,
        "the acceptance marker is about other files",
    )
    run = chain.accepting_run(world.read, request.version, marker)
    facts.marker = marker
    return f"accepted in run {run}"


def app_profile(app: dict[str, Any] | None, facts: Facts, version: str) -> dict[str, Any]:
    """The published standard app of `version`, whose profile is the accepted one.

    The profile binds each plugin and the core wheel by digest, so its own digest stands for the whole app.

    Raises:
        PromotionError: It is not published, or it is another one than was accepted.
    """
    need(app and app.get("draft") is False, f"app-v{version} is not published in the plugins repository")
    found = script("release_chain").asset_digest(app, "standard.json")
    need(found and found == facts.marker.get("profile_sha256"), f"app-v{version} is not the app that was accepted")
    return dict(app or {})


def prove_app(world: World, facts: Facts, request: Request) -> str:
    """The standard app that was accepted with these files is published, ready for step 4."""
    need(facts.marker, "hz is not accepted, so no app was accepted with it")
    app = app_profile(world.read_app(request.version), facts, request.version)
    need(app.get("draft") is False, f"app-v{request.version} is a draft")
    return f"app-v{request.version}, profile {facts.marker['profile_sha256'][:12]}"


def prove_beta(world: World, facts: Facts, request: Request) -> str:
    """BETA_HOURS on Beta: public and accepted, since no Beta installation takes it before.

    With a reason in `urgent`, URGENT_MINUTES are enough: also an urgent fix has run on the Beta Macs.
    """
    need(facts.marker, "it is not accepted, so no Mac on Beta was offered it")
    since = max(moment(facts.release.get("published_at")), moment(facts.marker.get("at")))
    age = world.now() - since
    need(age >= timedelta(0), "its times lie in the future")
    hours = age.total_seconds() / 3600
    if hours < BETA_HOURS and request.urgent.strip():
        need(
            age >= timedelta(minutes=URGENT_MINUTES),
            f"{age.total_seconds() / 60:.0f} min on Beta; also an urgent fix needs {URGENT_MINUTES}",
        )
        return f"{hours:.1f} h of {BETA_HOURS} h, shortened as urgent: {' '.join(request.urgent.split())}"
    ready = since + timedelta(hours=BETA_HOURS)
    need(hours >= BETA_HOURS, f"{hours:.1f} h of {BETA_HOURS} h on Beta; ready at {ready:%Y-%m-%d %H:%M} UTC")
    return f"{hours:.1f} h"


def prove_fresh(world: World, facts: Facts, request: Request) -> str:
    """The accepted run installed these files on a clean machine of each system."""
    need(facts.marker, "it is not accepted, so no fresh install was proven")
    run = facts.marker["acceptance_run"]
    for system, artifact in script("release_chain").RECEIPTS.items():
        raw = script("release_stage").run_file(world.read, world.download, run, artifact, "result.json")
        need(raw, f"{system}: tail run {run} has no receipt any more")
        receipt = json.loads(raw or b"{}")
        identity = receipt.get("candidate_release") or {}
        need(
            (identity.get("expect_version"), identity.get("core_wheel_sha256")) == (request.version, facts.wheel),
            f"{system}: the receipt is about other files",
        )
        status = ((receipt.get("cases") or {}).get(FRESH_INSTALL_CASE) or {}).get("status")
        need(status == "PASS", f"{system}: the fresh install is {status or 'missing'}")
    return f"on {' and '.join(script('release_chain').RECEIPTS)} in run {run}"


def from_update_run(world: World, facts: Facts, request: Request, name: str) -> dict[str, Any]:
    """The file `name` that the newest good run of STABLE_UPDATE_WORKFLOW about exactly these files kept.

    Good is: by main's own code (`ran_on_main`), started by a release operator, and finished without a failure.

    Raises:
        PromotionError: There is none, or what it kept is about other files or another Stable.
    """
    stages, title = script("release_stage"), f"Stable update v{request.version}"
    since = stages.base_on_main(world.read, facts.commit)
    run = next(
        (
            row
            for row in stages.runs_titled(world.read, STABLE_UPDATE_WORKFLOW, title)
            if (row.get("status"), row.get("conclusion")) == ("completed", "success")
            and stages.ran_on_main(world.read, row, STABLE_UPDATE_WORKFLOW, title, since)
            and stages.by_operator(row, world.operators)
        ),
        None,
    )
    need(run, f"no successful run of {STABLE_UPDATE_WORKFLOW} for v{request.version} by a release operator")
    number = dict(run or {})["id"]
    raw = stages.run_file(world.read, world.download, number, name.removesuffix(".json"), name)
    need(raw, f"run {number} has no {name} any more")
    found = json.loads(raw)
    need(
        isinstance(found, dict)
        and found.get("schema") == 1
        and found.get("project") == "heinzel"
        and found.get("version") == request.version
        and found.get("commit") == facts.commit
        and found.get("wheel_sha256") == facts.wheel
        and found.get("run_id") == number,
        f"{name} of run {number} is about other files",
    )
    need(found.get("from") == facts.latest, f"it started from {found.get('from')}, but Stable is {facts.latest}")
    return dict(found)


def prove_stable_update(world: World, facts: Facts, request: Request) -> str:
    """A copy of a real Stable installation went from today's Latest to these files and back, in the official run."""
    found = from_update_run(world, facts, request, STABLE_UPDATE)
    need(found.get("updated") is True, "the update from Stable failed")
    need(found.get("returned") is True, "the way back to Stable failed")
    return f"{found['from']} to {request.version} and back in run {found['run_id']}"


def prove_performance(world: World, facts: Facts, request: Request) -> str:
    """The candidate is not slower, larger or busier than Stable was beside it on the same Mac."""
    found = from_update_run(world, facts, request, PERFORMANCE)
    stable, candidate = ((found.get("variants") or {}).get(name) or {} for name in ("stable", "candidate"))
    missing, worse = script("release_performance").judge(stable, candidate)
    need(not missing, f"not measured: {', '.join(missing)}")
    need(not worse, f"worse than {found['from']}: {'; '.join(worse)}")
    return f"not worse than {found['from']} beside it in run {found['run_id']}"


def prove_bugs(world: World, _: Facts, request: Request) -> str:
    """The caller read the bug list just now and names the open P0 and P1 against this version: none."""
    need(request.open_bugs.strip(), "nobody said whether a P0 or P1 is open against it (--open-bugs)")
    said = json.loads(request.open_bugs)
    need(isinstance(said, dict) and said.get("version") == request.version, "the bug list is about another version")
    age = world.now() - moment(said.get("checked_at"))
    need(timedelta(0) <= age <= timedelta(minutes=BUGS_MINUTES), f"the bug list is not of the last {BUGS_MINUTES} min")
    bugs = said.get("open")
    need(isinstance(bugs, list), "the bug list names no list `open`")
    need(not bugs, f"open P0 or P1: {', '.join(map(str, bugs))}")
    how = " ".join(str(said.get("query") or "said by hand").split())
    return f"none open at {said['checked_at']}, {how}"


def prove_order(_: World, facts: Facts, request: Request) -> str:
    """Stable only moves up."""
    key = script("release_chain").vkey
    need(key(request.version) > key(facts.latest), f"Latest is {facts.latest}, not older")
    return f"Latest is {facts.latest}"


def prove_space(world: World, facts: Facts, request: Request) -> str:
    """The upload after the promotion will fit: a wheel PyPI refuses would leave a Stable that PyPI does not have."""
    if world.pypi(request.version) is not None:
        return "PyPI has this version already"
    cut, name = script("release_cut"), f"heinzel-{request.version}-py3-none-any.whl"
    size = next(asset.get("size") for asset in facts.release["assets"] if asset.get("name") == name)
    need(type(size) is int and size > 0, f"the size of {name} is not known")
    used = world.pypi_used()
    room = f"{used / 1_000_000:.0f} of {cut.PYPI_LIMIT_MB} MB used"
    need(used + size <= cut.PYPI_LIMIT_MB * 1_000_000, f"{room}; the wheel ({size / 1_000_000:.1f} MB) does not fit")
    warned = used >= cut.PYPI_STOP_MB * 1_000_000
    return f"WARNING: {room}; ask PyPI for more or delete old candidates (ADR 0114)" if warned else room


PROOFS: tuple[tuple[str, Callable[[World, Facts, Request], str]], ...] = (
    ("files", prove_files),
    ("tests", prove_tests),
    ("acceptance", prove_acceptance),
    ("fresh install", prove_fresh),
    ("standard app", prove_app),
    ("time on Beta", prove_beta),  # after acceptance: it reads the marker that one checked
    ("stable update", prove_stable_update),
    ("performance", prove_performance),
    ("open bugs", prove_bugs),
    ("order", prove_order),
    ("PyPI space", prove_space),
)


@dataclass(frozen=True)
class Verdict:
    """One proof: its name, whether it holds, and what was found or is missing."""

    name: str
    good: bool
    detail: str


def judge(world: World, facts: Facts, request: Request) -> list[Verdict]:
    """Every proof, all of them also after a missing one; one that cannot be read is missing."""
    found = []
    for name, prove in PROOFS:
        try:
            found.append(Verdict(name, good=True, detail=prove(world, facts, request)))
        except (PromotionError, script("release_chain").ChainError, script("release_stage").StageError) as exc:
            found.append(Verdict(name, good=False, detail=str(exc)))
        except UNREADABLE as exc:
            found.append(Verdict(name, good=False, detail=f"cannot be read ({type(exc).__name__}: {exc})"))
    return found


# ------------------------------------------------------------------------------------------------ the steps
def gather(world: World, version: str) -> Facts:
    """The published release and its commit.

    Raises:
        PromotionError: There is no public release of this version, or its wheel has no digest.
    """
    chain = script("release_chain")
    need(script("release_stage").PLAIN.fullmatch(f"v{version}"), f"{version} is no plain number X.Y.Z")
    release = chain.release_of(world.read, version)
    need(release, f"v{version} is not published")
    commit = script("release_stage").tag_commit(world.read, f"v{version}")
    wheel = chain.asset_digest(release, f"heinzel-{version}-py3-none-any.whl")
    need(wheel, f"v{version} has no wheel with a digest")
    latest = chain.latest_final_version(world.read)
    return Facts(commit, release, chain.final_below(world.read, version) if latest == version else latest, wheel)


def write_record(world: World, facts: Facts, request: Request, verdicts: list[Verdict]) -> None:
    """Step 1: `promotion.json`, written new by each run that judged; it replaces whatever lies there."""
    name = script("release_stage").PROMOTION
    data = {
        "schema": 1,
        "project": "heinzel",
        "version": request.version,
        "commit": facts.commit,
        "wheel_sha256": facts.wheel,
        "from": facts.latest,
        "at": world.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
        "run": os.environ.get("GITHUB_RUN_ID", ""),
        "actor": request.actor,
        "proofs": {verdict.name: verdict.detail for verdict in verdicts},
        "files": digests(facts.release),
    }
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / name
        path.write_text(json.dumps(data, sort_keys=True) + "\n", encoding="utf-8")
        repository = script("release_chain").REPOSITORY
        world.run(["gh", "release", "upload", f"v{request.version}", str(path), "-R", repository, "--clobber"])


def make_latest(world: World, version: str) -> None:
    """Step 2: a full release and Latest, in one call; never over a newer Latest.

    Raises:
        PromotionError: GitHub does not show it.
    """
    chain = script("release_chain")
    release = chain.release_of(world.read, version) or {}
    latest = chain.latest_final_version(world.read)
    if release.get("prerelease") is False and chain.vkey(latest) >= chain.vkey(version):
        return
    need(chain.vkey(latest) <= chain.vkey(version), f"Stable moved to {latest} meanwhile; v{version} stays on Beta")
    world.run(["gh", "release", "edit", f"v{version}", "--prerelease=false", "--latest", "-R", chain.REPOSITORY])
    release = chain.release_of(world.read, version) or {}
    need(release.get("prerelease") is False, f"v{version} still has the pre-release flag")
    need(chain.latest_final_version(world.read) == version, f"v{version} is still not Latest")


def upload_to_pypi(world: World, version: str, wheel: str) -> None:
    """Step 3: `pypi.yml` at the tag uploads the same wheel, unless PyPI has it.

    A run that is still going is waited for; nothing is dispatched beside it.

    Raises:
        PromotionError: PyPI has another wheel, the run failed or never came, or PyPI does not serve the wheel.
    """
    repository = script("release_chain").REPOSITORY
    path = f"actions/workflows/{PYPI_WORKFLOW}/runs?branch=v{version}&event=workflow_dispatch&per_page=1"

    def newest() -> dict[str, Any]:
        rows = (world.read(path) or {}).get("workflow_runs") or [{}]
        return dict(rows[0])

    def served(waiting: float) -> bool:
        deadline = world.now() + timedelta(seconds=waiting)
        while (found := world.pypi(version)) is None and world.now() < deadline:
            world.sleep(POLL)
        need(found in {None, wheel}, f"PyPI serves another wheel of {version}: {str(found)[:12]}, not {wheel[:12]}")
        return found is not None

    if served(0):
        return
    run = newest()
    if not run or run.get("status") == "completed":
        before = run.get("id", 0)
        world.run(["gh", "workflow", "run", PYPI_WORKFLOW, "-R", repository, "--ref", f"v{version}"])
    else:
        before = run["id"] - 1
    deadline = world.now() + timedelta(seconds=PYPI_WAIT)
    while (run := newest()).get("id", 0) <= before or run.get("status") != "completed":
        need(world.now() < deadline, f"no finished run of {PYPI_WORKFLOW} at v{version}; run the promotion again")
        world.sleep(POLL)
    need(run.get("conclusion") == "success", f"{PYPI_WORKFLOW} run {run['id']} ended {run.get('conclusion')}")
    need(served(PYPI_SERVES_WAIT), f"PyPI does not serve heinzel {version} yet; run the promotion again")


def promote_app(world: World, facts: Facts, version: str) -> None:
    """Step 4: the plugins repository makes the accepted app its Latest, once PyPI has its core.

    Its composition does that by itself when it is started without inputs (`held_to_finalize` in its `next_app.py`).

    Raises:
        PromotionError: The app is another one than was accepted, or it did not become a full release in time.
    """
    if app_profile(world.read_app(version), facts, version).get("prerelease") is False:
        return
    plugins = script("release_chain").PLUGINS
    world.run_plugins(["gh", "workflow", "run", "compose.yml", "-R", plugins, "--ref", "main"])
    deadline = world.now() + timedelta(seconds=APP_WAIT)
    while app_profile(world.read_app(version), facts, version).get("prerelease") is not False:
        need(world.now() < deadline, f"app-v{version} is still a pre-release; run the promotion again")
        world.sleep(POLL)


def standing(world: World, version: str) -> tuple[Facts, bool]:
    """The facts, and whether a promotion that counts was made already: its record is one `promoted_by` accepts.

    Raises:
        PromotionError: The version was released from main; there is nothing to promote.
    """
    stages, chain = script("release_stage"), script("release_chain")
    facts = gather(world, version)
    need(
        stages.origin_on_github(world.read, f"v{version}") == stages.BRANCH,
        f"v{version} was not cut on its release branch; there is nothing to promote",
    )
    if facts.release.get("prerelease") is not False or chain.asset_digest(facts.release, stages.PROMOTION) is None:
        return facts, False
    try:
        stages.promoted_by(
            world.read,
            world.download,
            raw_document(world, facts, stages.PROMOTION),
            version=version,
            commit=facts.commit,
            wheel=facts.wheel,
            operators=world.operators,
        )
    except (
        UNREADABLE
    ):  # made by hand, or by a run that stopped before it kept the record: judged as if it were not there
        return facts, False
    return facts, True


def promote(world: World, request: Request, *, record: Path | None, say: Callable[[str], None] = print) -> bool:
    """Judge, then do steps 1 and 2 (`record`: where to put the record) or say what would happen.

    Raises:
        PromotionError: A step failed; the steps done stay, and running it again goes on from there.
    """
    version, stages = request.version, script("release_stage")
    facts, promoted = standing(world, version)
    verdicts: list[Verdict] = []
    if promoted:
        say(f"ok   v{version} was promoted by a run that counts; only what is left is done")
    else:
        verdicts = judge(world, facts, request)
        for verdict in verdicts:
            say(f"{'ok  ' if verdict.good else 'MISSING'} {verdict.name}: {verdict.detail}")
        if missing := [verdict.name for verdict in verdicts if not verdict.good]:
            say(f"refused: v{version} stays on Beta; missing: {', '.join(missing)}")
            return False
    if record is None:
        for text in (
            "record the proofs and digests in promotion.json",
            "clear the pre-release flag and set Latest",
            f"upload the same wheel {facts.wheel[:12]} to PyPI",
            f"make app-v{version} the Latest standard app",
        ):
            say(f"dry  would {text}, unless it is done")
        return True
    if not promoted:
        write_record(world, facts, request, verdicts)
        say("ok   the proofs and digests are in promotion.json")
    make_latest(world, version)
    say(f"ok   v{version} is a full release; Latest is {script('release_chain').latest_final_version(world.read)}")
    after = gather(world, version)
    released = stages.from_github(world.read, f"v{version}") == stages.RELEASE
    need(released, f"v{version} is no release after its promotion")
    kept = document(world, after, stages.PROMOTION)
    need(promoted or kept.get("run") == os.environ.get("GITHUB_RUN_ID", ""), "another record lies on the release")
    record.write_bytes(raw_document(world, after, stages.PROMOTION))
    return True


def finish(world: World, version: str, *, say: Callable[[str], None] = print) -> None:
    """Steps 3 and 4 for a version that is a release by its promotion.

    Raises:
        PromotionError: It is none, or a step failed; running the promotion again goes on from there.
    """
    chain = script("release_chain")
    facts, promoted = standing(world, version)
    need(promoted, f"v{version} has no promotion that counts; nothing goes to PyPI")
    facts.marker = document(world, facts, chain.MARKER)
    upload_to_pypi(world, version, facts.wheel)
    say(f"ok   PyPI serves the same wheel {facts.wheel[:12]}")
    promote_app(world, facts, version)
    say(f"ok   app-v{version} is the standard app, unchanged")
    say(f"ok   v{version} is Stable: the files of its Beta")


# ------------------------------------------------------------------------------------------------ the real world
def signed_files(tag: str, release: dict[str, Any], commit: str) -> tuple[dict[str, Any], dict[str, str]]:
    """The signed manifest and the digest of every signed release file, after verifying the provenance of each.

    The core's three files are checked like PyPI does; every other one, the Mac apps first, by the same provenance.
    """
    rule, chain = script("pypi_release"), script("release_chain")
    version = tag.removeprefix("v")
    core = ("artifact-manifest.json", f"heinzel-{version}-py3-none-any.whl", f"heinzel-{version}.tar.gz")
    others = [name for name in digests(release) if name not in {*core, *UNSIGNED} and not KEPT_VERDICT.fullmatch(name)]
    with tempfile.TemporaryDirectory() as folder:
        tree, files, rest = (Path(folder) / name for name in ("tag", "files", "rest"))
        chain.run(["git", "-C", str(ROOT), "worktree", "add", "--quiet", "--detach", str(tree), f"refs/tags/{tag}"])
        try:
            need(rule.verify_checkout(tree, tag) == commit, f"{tag} names another commit here than on GitHub")
            rule.verify_remote_tag(tree, tag, commit)
            for target, names in ((files, core), (rest, others)):
                wanted = [part for name in names for part in ("--pattern", name)]
                if names:
                    into = ("--dir", str(target), "--clobber")
                    chain.run(["gh", "release", "download", tag, "-R", chain.REPOSITORY, *into, *wanted])
            manifest = dict(rule.verify_signed(files, tag, release, commit))
            verified = {name: chain.hashlib.sha256((files / name).read_bytes()).hexdigest() for name in core}
            verified |= {name: rule.verify_file(rest / name, manifest, commit, tag) for name in others}
            return manifest, verified
        finally:
            chain.run(["git", "-C", str(ROOT), "worktree", "remove", "--force", str(tree)])


def allowed(actor: str, operators: str) -> bool:
    """A release operator (RELEASE_OPERATORS)."""
    return bool(actor) and actor in {name for name in re.split(r"[,\s]+", operators) if name}


def main(argv: list[str] | None = None) -> int:
    """The command line."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("version")
    acting = parser.add_mutually_exclusive_group()
    acting.add_argument("--apply", action="store_true", help="do steps 1 and 2; promote.yml only")
    acting.add_argument("--finish", action="store_true", help="do steps 3 and 4; promote.yml only")
    parser.add_argument("--open-bugs", default="")
    parser.add_argument("--urgent", default="")
    args = parser.parse_args(argv)
    chain, env = script("release_chain"), os.environ
    world = World(
        read=chain.get,
        fetch=chain.fetch,
        download=chain.download_artifact,
        run=chain.run,
        pypi=chain.pypi_wheel_digest,
        pypi_used=script("release_cut").pypi_used,
        signed=signed_files,
        read_app=chain.get_app,
        operators=env.get("RELEASE_OPERATORS", ""),
        run_plugins=lambda command: str(chain.run(command, env=chain.gh_env(env.get("RELEASE_TOKEN")))),
    )
    actor = env.get("GITHUB_TRIGGERING_ACTOR", "")
    try:
        if args.apply or args.finish:
            workflow = f"{chain.REPOSITORY}/.github/workflows/promote.yml@refs/heads/main"
            need(env.get("GITHUB_WORKFLOW_REF") == workflow, "only promote.yml on main promotes; here it is a dry run")
            need(allowed(actor, env.get("RELEASE_OPERATORS", "")), f"{actor or '?'} is no release operator")
        if args.finish:
            finish(world, args.version)
            return 0
        request = Request(args.version, args.open_bugs, args.urgent, actor)
        good = promote(world, request, record=RECORD if args.apply else None)
    except UNREADABLE as exc:  # every refusal here is a RuntimeError or ValueError with its reason
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
