# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Make a candidate on Beta the Stable release: the very same files, nothing built and nothing signed (ADR 0114).

  release_promote.py X.Y.Z                 dry run: judge every proof, print what a promotion would do
  release_promote.py X.Y.Z --apply         promote (promote.yml, or a release operator by hand)
      --open-bugs JSON    who knows the bugs says so: {"version": "X.Y.Z", "checked_at": "ISO time", "open": []}
      --urgent REASON     an urgent fix may shorten the time on Beta; it never replaces another proof

Every proof is about exactly this version and is read now; a missing one refuses by its name:

  files          the GitHub wheel, source distribution and manifest are the signed originals of the tag's own build
  tests          the one CI run on the candidate's commit ran the complete inventory, every job green
  acceptance     the release's accepted `acceptance.json`, bound to the wheel, from a trusted tail run
  time on Beta   BETA_HOURS since the candidate was accepted and public
  stable update  `stable-update.json`: a copy of a Stable installation went from today's Latest to it, and back
  open bugs      no open P0 or P1 against it, said at most BUGS_MINUTES ago
  order          it is newer than Latest

Then, each step skipped when it is done already, so a stopped promotion is resumed by running it again:

  1. `promotion.json` on the release: the proofs and the digest of every file
  2. the pre-release flag cleared and Latest set, in one call
  3. `pypi.yml` at the tag uploads the same wheel; PyPI must then serve the same sha256

From step 2 on the version is a release (`scripts/release_stage.py`) and a second run only finishes what is left.
Exit 0 done or promotable, 1 refused.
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
BUGS_MINUTES = 60
STABLE_UPDATE = "stable-update.json"
STABLE_UPDATE_WORKFLOW = ".github/workflows/stable-update.yml"
"""The workflow whose run proves the update from Stable and back; its run-name is `Stable update vX.Y.Z`."""
STATUS_RECORD = "release-record.json"
"""The stage table the tail attaches, and replaces when it runs again; no file anybody installs."""
PYPI_WORKFLOW = "pypi.yml"
PYPI_WAIT, PYPI_SERVES_WAIT, POLL = 1800, 300, 15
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
    run: Callable[[list[str]], str]
    pypi: Callable[[str], str | None]
    signed: Callable[[str, dict[str, Any], str], dict[str, Any]]
    now: Callable[[], datetime] = lambda: datetime.now(UTC)
    sleep: Callable[[float], None] = time.sleep


@dataclass(frozen=True)
class Request:
    """What the caller asks for."""

    version: str
    open_bugs: str = ""
    urgent: str = ""


@dataclass
class Facts:
    """The release as GitHub shows it now."""

    commit: str
    release: dict[str, Any]
    latest: str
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
    """The provider sha256 of every file of the release, without the two records its workflows write on it.

    Raises:
        PromotionError: A file has no unique digest.
    """
    found: dict[str, str] = {}
    for asset in release.get("assets") or []:
        name = str(asset.get("name"))
        digest = script("release_chain").asset_digest(release, name)
        need(digest and asset.get("state", "uploaded") == "uploaded", f"{name} has no unique digest on GitHub")
        if name not in {script("release_stage").PROMOTION, STATUS_RECORD}:
            found[name] = digest
    return found


def document(world: World, facts: Facts, name: str) -> dict[str, Any]:
    """The JSON file `name` of the release, its bytes bound to the provider digest.

    Raises:
        PromotionError: It is missing, differs from its digest or is no JSON object.
    """
    chain = script("release_chain")
    tag = facts.release["tag_name"]
    digest = chain.asset_digest(facts.release, name)
    need(digest, f"{tag} has no {name}")
    raw = world.fetch(f"https://github.com/{chain.REPOSITORY}/releases/download/{tag}/{name}")
    need(chain.hashlib.sha256(raw).hexdigest() == digest, f"{name} differs from its digest on GitHub")
    data = json.loads(raw)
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
    """The published files are the signed originals of the tag's own build."""
    manifest = world.signed(f"v{request.version}", facts.release, facts.commit)
    wheel = f"heinzel-{request.version}-py3-none-any.whl"
    need(manifest.get("files", {}).get(wheel) == facts.wheel, "the signed manifest names another wheel")
    need(
        manifest.get("producer", {}).get("source_ref") == f"refs/tags/v{request.version}",
        "the files were not built at the candidate's own tag",
    )
    return f"wheel {facts.wheel[:12]}, {len(digests(facts.release))} files with a digest"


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
    need(marker.get("accepted") is True, f"NOT ACCEPTED in run {marker.get('acceptance_run')}")
    run = marker.get("acceptance_run")
    need(
        type(run) is int and chain.trusted_tail_run(world.read, request.version, run),
        "the acceptance marker names no trusted tail run",
    )
    facts.marker = marker
    return f"accepted in run {run}"


def prove_beta(world: World, facts: Facts, request: Request) -> str:
    """BETA_HOURS on Beta: public and accepted, since no Beta installation takes it before. `urgent` shortens it."""
    need(facts.marker, "it is not accepted, so no Mac on Beta was offered it")
    since = max(moment(facts.release.get("published_at")), moment(facts.marker.get("at")))
    age = world.now() - since
    need(age >= timedelta(0), "its times lie in the future")
    hours = age.total_seconds() / 3600
    if hours < BETA_HOURS and request.urgent.strip():
        return f"{hours:.1f} h of {BETA_HOURS} h, shortened as urgent: {' '.join(request.urgent.split())}"
    ready = since + timedelta(hours=BETA_HOURS)
    need(hours >= BETA_HOURS, f"{hours:.1f} h of {BETA_HOURS} h on Beta; ready at {ready:%Y-%m-%d %H:%M} UTC")
    return f"{hours:.1f} h"


def prove_stable_update(world: World, facts: Facts, request: Request) -> str:
    """A copy of a real Stable installation went from today's Latest to these files and back, in the official run."""
    found = document(world, facts, STABLE_UPDATE)
    need(
        found.get("schema") == 1
        and found.get("project") == "heinzel"
        and found.get("version") == request.version
        and found.get("commit") == facts.commit
        and found.get("wheel_sha256") == facts.wheel,
        f"{STABLE_UPDATE} is about other files",
    )
    need(found.get("from") == facts.latest, f"it started from {found.get('from')}, but Stable is {facts.latest}")
    need(found.get("updated") is True, "the update from Stable failed")
    need(found.get("returned") is True, "the way back to Stable failed")
    number, chain = found.get("run_id"), script("release_chain")
    run = (world.read(f"actions/runs/{number}") if type(number) is int else None) or {}
    need(
        run.get("id") == number
        and run.get("path") == STABLE_UPDATE_WORKFLOW
        and run.get("event") == "workflow_dispatch"
        and run.get("head_branch") == "main"
        and run.get("display_title") == f"Stable update v{request.version}"
        and run.get("status") == "completed"
        and run.get("conclusion") == "success"
        and all((run.get(key) or {}).get("full_name") == chain.REPOSITORY for key in ("repository", "head_repository")),
        f"{STABLE_UPDATE} names no successful run of {STABLE_UPDATE_WORKFLOW} on main",
    )
    return f"{found['from']} to {request.version} and back in run {number}"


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
    return f"none open at {said['checked_at']}"


def prove_order(_: World, facts: Facts, request: Request) -> str:
    """Stable only moves up."""
    key = script("release_chain").vkey
    need(key(request.version) > key(facts.latest), f"Latest is {facts.latest}, not older")
    return f"Latest is {facts.latest}"


PROOFS: tuple[tuple[str, Callable[[World, Facts, Request], str]], ...] = (
    ("files", prove_files),
    ("tests", prove_tests),
    ("acceptance", prove_acceptance),
    ("time on Beta", prove_beta),  # after acceptance: it reads the marker that one checked
    ("stable update", prove_stable_update),
    ("open bugs", prove_bugs),
    ("order", prove_order),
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
        except PromotionError as exc:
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
    commit = (world.read(f"commits/v{version}") or {}).get("sha")
    need(isinstance(commit, str) and chain.SHA.fullmatch(commit), f"the commit of v{version} cannot be read")
    wheel = chain.asset_digest(release, f"heinzel-{version}-py3-none-any.whl")
    need(wheel, f"v{version} has no wheel with a digest")
    return Facts(str(commit), release, chain.latest_final_version(world.read), wheel)


def check_record(record: dict[str, Any], facts: Facts, version: str) -> None:
    """The promotion record on the release is about exactly these files.

    Raises:
        PromotionError: It is about others, or a file changed since.
    """
    need(
        record.get("schema") == 1
        and record.get("project") == "heinzel"
        and record.get("version") == version
        and record.get("commit") == facts.commit
        and record.get("wheel_sha256") == facts.wheel,
        "promotion.json is about other files",
    )
    now, then = digests(facts.release), record.get("files")
    need(isinstance(then, dict) and then, "promotion.json lists no files")
    changed = sorted(name for name, digest in dict(then or {}).items() if now.get(name) != digest)
    need(not changed, f"changed since the promotion began: {', '.join(changed)}")


def write_record(world: World, facts: Facts, request: Request, verdicts: list[Verdict]) -> None:
    """Step 1: `promotion.json`, once."""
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
        "proofs": {verdict.name: verdict.detail for verdict in verdicts},
        "files": digests(facts.release),
    }
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / name
        path.write_text(json.dumps(data, sort_keys=True) + "\n", encoding="utf-8")
        repository = script("release_chain").REPOSITORY
        world.run(["gh", "release", "upload", f"v{request.version}", str(path), "-R", repository])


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


def promote(world: World, request: Request, *, apply: bool, say: Callable[[str], None] = print) -> bool:
    """Judge, then promote (`apply`) or print what would happen; whether it is done or could be.

    Raises:
        PromotionError: A step failed; the steps done stay, and running it again goes on from there.
    """
    version = request.version
    stages = script("release_stage")
    facts = gather(world, version)
    stage = stages.from_github(world.read, f"v{version}")
    recorded = script("release_chain").asset_digest(facts.release, stages.PROMOTION) is not None
    if recorded:
        check_record(document(world, facts, stages.PROMOTION), facts, version)
    verdicts: list[Verdict] = []
    if stage == stages.CANDIDATE:
        verdicts = judge(world, facts, request)
        for verdict in verdicts:
            say(f"{'ok  ' if verdict.good else 'MISSING'} {verdict.name}: {verdict.detail}")
        if missing := [verdict.name for verdict in verdicts if not verdict.good]:
            say(f"refused: v{version} stays on Beta; missing: {', '.join(missing)}")
            return False
    else:
        need(recorded, f"v{version} was released from main; there is nothing to promote")
        say(f"ok   v{version} is promoted already; finishing what is left")
    steps: tuple[tuple[str, Callable[[], None]], ...] = (
        ("record the proofs and digests in promotion.json", lambda: write_record(world, facts, request, verdicts)),
        ("clear the pre-release flag and set Latest", lambda: make_latest(world, version)),
        (f"upload the same wheel {facts.wheel[:12]} to PyPI", lambda: upload_to_pypi(world, version, facts.wheel)),
    )
    for text, step in steps[1:] if recorded else steps:
        if not apply:
            say(f"dry  would {text}")
            continue
        step()
        say(f"ok   {text}")
    if apply:
        after = gather(world, version)
        check_record(document(world, after, stages.PROMOTION), after, version)
        need(
            stages.from_github(world.read, f"v{version}") == stages.RELEASE,
            f"v{version} is no release after its promotion",
        )
        say(f"ok   v{version} is Stable: the files of its Beta, unchanged")
    return True


# ------------------------------------------------------------------------------------------------ the real world
def signed_files(tag: str, release: dict[str, Any], commit: str) -> dict[str, Any]:
    """The signed manifest, after checking the tag's checkout, the downloaded bytes and their provenance."""
    rule, chain = script("pypi_release"), script("release_chain")
    version = tag.removeprefix("v")
    names = ("artifact-manifest.json", f"heinzel-{version}-py3-none-any.whl", f"heinzel-{version}.tar.gz")
    with tempfile.TemporaryDirectory() as folder:
        tree, files = Path(folder) / "tag", Path(folder) / "files"
        chain.run(["git", "-C", str(ROOT), "worktree", "add", "--quiet", "--detach", str(tree), f"refs/tags/{tag}"])
        try:
            need(rule.verify_checkout(tree, tag) == commit, f"{tag} names another commit here than on GitHub")
            rule.verify_remote_tag(tree, tag, commit)
            wanted = [part for name in names for part in ("--pattern", name)]
            chain.run(["gh", "release", "download", tag, "-R", chain.REPOSITORY, "--dir", str(files), *wanted])
            return dict(rule.verify_signed(files, tag, release, commit))
        finally:
            chain.run(["git", "-C", str(ROOT), "worktree", "remove", "--force", str(tree)])


def allowed(actor: str, operators: str) -> bool:
    """In CI only a release operator (RELEASE_OPERATORS) promotes; by hand GitHub's own rights decide."""
    return not os.environ.get("GITHUB_ACTIONS") or actor in {name for name in re.split(r"[,\s]+", operators) if name}


def main(argv: list[str] | None = None) -> int:
    """The command line."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("version")
    parser.add_argument("--apply", action="store_true", help="promote; without it nothing is written")
    parser.add_argument("--open-bugs", default="")
    parser.add_argument("--urgent", default="")
    args = parser.parse_args(argv)
    chain = script("release_chain")
    world = World(chain.get, chain.fetch, chain.run, chain.pypi_wheel_digest, signed_files)
    try:
        if args.apply:
            actor = os.environ.get("GITHUB_TRIGGERING_ACTOR", "")
            need(allowed(actor, os.environ.get("RELEASE_OPERATORS", "")), f"{actor or '?'} is no release operator")
        good = promote(world, Request(args.version, args.open_bugs, args.urgent), apply=args.apply)
    except UNREADABLE as exc:  # every refusal here is a RuntimeError or ValueError with its reason
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
