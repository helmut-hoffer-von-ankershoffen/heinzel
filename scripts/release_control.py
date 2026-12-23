# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""The release's hold gate and its status ledger (ADR 0172).

  release_control.py gate STAGE
      exit 0 unless the repository variable RELEASE_HOLD (passed as the environment variable) holds STAGE: `all`,
      or a comma or space separated list naming it. A held stage exits HELD before it writes anything; a rerun of
      the job, or a dispatch, after the owner clears RELEASE_HOLD resumes it.
  release_control.py status STAGE STATE --commit SHA --description TEXT
      post the commit status `release/STAGE` (pending, success, failure) on the release commit, linking this run.

  release_control.py control ACTION --version X.Y.Z|X.Y.ZrcN [--stage S] [--reason R] [--bead B]
      the operator surface of release-control.yml: status, hold, resume, retry, waive, abort, replace-tag. Only an
      actor in RELEASE_OPERATORS may act; waive, abort and replace-tag need a bead and a reason, hold a reason.
      Waivable: iOS, and the candidate's third attempt (stage rerun). Never waivable: candidate identity, signing
      and notarization, wheel digests, first-attempt acceptance.

Statuses are a display and an audit trail: anyone with write access can set one, so no irreversible step ever reads
them as proof; every such step re-reads its primary fact (tag, release assets, PyPI, App Store Connect).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

HELD = 78
STAGES = frozenset(
    {
        "tag",
        "sign-swift",
        "sign-electron",
        "github",
        "tail",
        "pypi",
        "compose",
        "acceptance",
        "verdict",
        "ios",
        "rerun",
        "control",
        "hold",
        "plugins",
    }
)
STATES = frozenset({"pending", "success", "failure"})
SHA = re.compile(r"[0-9a-f]{40}")
REPOSITORY = "helmut-hoffer-von-ankershoffen/heinzel"
DESCRIPTION = 140  # GitHub's limit for a status description


class ControlError(Exception):
    """The command cannot run as asked."""


def held(stage: str, hold: str) -> bool:
    """RELEASE_HOLD names this stage, or all stages.

    Raises:
        ControlError: The stage or a held name is unknown (a typo must not silently release).
    """
    if stage not in STAGES:
        msg = f"unknown release stage {stage!r}"
        raise ControlError(msg)
    names = {name for name in re.split(r"[,\s]+", hold.strip()) if name}
    unknown = names - STAGES - {"all"}
    if unknown:
        msg = f"RELEASE_HOLD names unknown stages: {', '.join(sorted(unknown))}"
        raise ControlError(msg)
    return "all" in names or stage in names


WAIT_POLL = 60


def live_hold(commit: str, env: Mapping[str, str], api: Callable[[str], Any]) -> str:
    """RELEASE_HOLD as it is now, not as the job started.

    `vars.*` is frozen at job start, so a waiting gate reads the variable (a token with Variables read), else Release
    control's `release/hold` status mirror on the release commit, else the value the job started with.
    """
    variable = api("actions/variables/RELEASE_HOLD")
    if isinstance(variable, dict) and isinstance(variable.get("value"), str):
        return str(variable["value"])
    if SHA.fullmatch(commit):
        for item in api(f"commits/{commit}/statuses?per_page=100") or []:  # newest first
            if item.get("context") == "release/hold":
                # A hold that does not say what it holds, holds everything.
                return "" if item.get("state") == "success" else str(item.get("description") or "all")
    return env.get("RELEASE_HOLD", "")


def gate(  # noqa: PLR0913 - the readers, the clock and the poster are injected for tests
    stage: str,
    *,
    env: Mapping[str, str],
    commit: str = "",
    wait: float = 0,
    api: Callable[[str], Any] | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    post: Callable[[str], None] | None = None,
) -> int:
    """0 when the stage is not held; HELD when it is (after waiting up to `wait` seconds for the hold to clear).

    A held gate posts `release/STAGE` pending "held ..." on the release commit, so `resume` without a stage finds it.
    A wait keeps the job, and with it this run's first-attempt evidence, instead of failing it (the verdict).
    """
    hold = env.get("RELEASE_HOLD", "")
    if not held(stage, hold):
        return 0
    if post is not None:
        post(f"held by RELEASE_HOLD ({hold}); resume in Release control")
    deadline = clock() + wait
    while wait and clock() < deadline and api is not None:
        sleep(min(WAIT_POLL, max(0.0, deadline - clock())))
        hold = live_hold(commit, env, api)
        if not held(stage, hold):
            return 0
    return HELD


def status_payload(stage: str, state: str, description: str, env: Mapping[str, str]) -> list[str]:
    """The `gh api` fields of one commit status.

    Raises:
        ControlError: Unknown stage or state.
    """
    if stage not in STAGES or state not in STATES:
        msg = f"unknown stage {stage!r} or state {state!r}"
        raise ControlError(msg)
    url = f"{env.get('GITHUB_SERVER_URL', 'https://github.com')}/{env['GITHUB_REPOSITORY']}/actions/runs/{env['GITHUB_RUN_ID']}"
    text = " ".join(description.split())[:DESCRIPTION]
    return [
        "-f",
        f"state={state}",
        "-f",
        f"context=release/{stage}",
        "-f",
        f"description={text}",
        "-f",
        f"target_url={url}",
    ]


def candidate_module() -> Any:  # noqa: ANN401 - the reviewed evidence reader, loaded by path
    """scripts/release_candidate.py, for its `gh` calls that ask again."""
    key = "_release_control_candidate"
    if key not in sys.modules:
        spec = importlib.util.spec_from_file_location(key, Path(__file__).with_name("release_candidate.py"))
        assert spec  # noqa: S101 - the file is part of this checkout
        assert spec.loader  # noqa: S101
        module = importlib.util.module_from_spec(spec)
        sys.modules[key] = module
        spec.loader.exec_module(module)
    return sys.modules[key]


def send(argv: list[str]) -> str:
    """Post one commit status, asked again as `release_candidate.command` does; why it failed, or nothing."""
    candidate = candidate_module()
    try:
        candidate.command(argv)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        return str(candidate.said(error))
    except candidate.CandidateError as error:
        return str(error)
    return ""


def post_status(  # noqa: PLR0913 - the runner is injected for tests
    stage: str,
    state: str,
    commit: str,
    description: str,
    *,
    env: Mapping[str, str],
    run: Callable[[list[str]], str] | None = None,
) -> None:
    """Post one commit status on the release commit; `run` sends it and returns why it failed, or nothing.

    Raises:
        ControlError: The commit is no full SHA or GitHub did not take the status; with GitHub's own words.
    """
    if not SHA.fullmatch(commit):
        msg = "a status needs the release commit's full SHA"
        raise ControlError(msg)
    argv = ["gh", "api", "--method", "POST", f"repos/{env['GITHUB_REPOSITORY']}/statuses/{commit}"]
    argv += status_payload(stage, state, description, env)
    if why := (run or send)(argv):
        msg = f"posting release/{stage} failed. {why}"
        raise ControlError(msg)


def notary_text(record: str) -> str:
    """` notary ID STATUS` from a notary record (apple/scripts/notary.py), or nothing when there is none."""
    path = Path(record)
    if not record or not path.is_file():
        return ""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    submission, state = str(data.get("id", "")), str(data.get("status", ""))
    return f" notary {submission} {state}" if re.fullmatch(r"[0-9a-f-]{36}", submission) else ""


ACTIONS = frozenset({"status", "hold", "resume", "retry", "waive", "abort", "replace-tag"})
WAIVABLE = frozenset({"ios", "rerun"})
NEEDS_BEAD = frozenset({"waive", "abort", "replace-tag"})
NEEDS_REASON = NEEDS_BEAD | {"hold"}
BEAD = re.compile(r"(?:heinzel-management-)?[a-z0-9]{2,6}")
VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:rc[1-9][0-9]*)?")
"""An exact version: the final X.Y.Z or its release candidate X.Y.ZrcN (N from 1); both can be held and resumed."""
FINAL = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
"""A final version: only a final becomes the plugins' Core floor, so stable installs never resolve a candidate."""
RERUN_STAGES = frozenset({"tag", "sign-swift", "sign-electron", "github"})  # one Release tag run, rerun its failed jobs
TAIL_STAGES = frozenset({"tail", "pypi", "compose", "acceptance", "verdict"})  # the tail, dispatched again
MAX_ATTEMPTS = 3


@dataclass(frozen=True)
class Facts:
    """What the control needs to read from GitHub."""

    tag_commit: str = ""
    release_tag_run: dict[str, Any] | None = None  # the newest Release tag run of the tag's commit
    candidate_run: dict[str, Any] | None = None  # the newest CI run on release/vX.Y.Z
    main_tip: str = ""
    main_message: str = ""
    release_commit: str = ""  # the merged `chore(release): vX.Y.Z` commit on main, found also before any tag
    held: tuple[str, ...] = ()  # stages whose newest status on the release commit says a gate held them
    active_runs: tuple[int, ...] = ()  # running Release tag, tail and iOS runs of this version

    @property
    def commit(self) -> str:
        """The commit the release's statuses live on: the tag's, else the merged release commit."""
        return self.tag_commit or self.release_commit


def authorize(action: str, actor: str, operators: str, reason: str, bead: str) -> None:
    """Refuse anyone outside RELEASE_OPERATORS, and an act without its reason or bead.

    Raises:
        ControlError: The act is not allowed.
    """
    if action not in ACTIONS:
        msg = f"unknown action {action!r}"
        raise ControlError(msg)
    allowed = {name for name in re.split(r"[,\s]+", operators.strip()) if name}
    if action != "status" and actor not in allowed:
        msg = f"{actor or '?'} is not a release operator (RELEASE_OPERATORS)"
        raise ControlError(msg)
    if action in NEEDS_REASON and not reason.strip():
        msg = f"{action} needs a reason"
        raise ControlError(msg)
    if action in NEEDS_BEAD and not BEAD.fullmatch(bead):
        msg = f"{action} needs the bead it is recorded under"
        raise ControlError(msg)


def new_hold(current: str, action: str, stage: str) -> str:
    """RELEASE_HOLD after hold, resume or abort."""
    names = [name for name in re.split(r"[,\s]+", current.strip()) if name]
    if action == "abort" or (action == "hold" and not stage):
        return "all"
    if action == "hold":
        return ",".join(dict.fromkeys([*names, stage]))
    if not stage or stage == "all":
        return ""
    return ",".join(name for name in names if name != stage)


def _retry(stage: str, version: str, facts: Facts) -> list[tuple[Any, ...]]:
    if stage in TAIL_STAGES:
        return [("dispatch", "release-tail.yml", {"version": version})]
    if stage == "ios":
        return [("dispatch", "release-ios.yml", {"version": version})]
    if stage in RERUN_STAGES:
        run = facts.release_tag_run or {}
        failed = run.get("status") == "completed" and run.get("conclusion") in {"failure", "cancelled"}
        attempts_left = int(run.get("run_attempt", MAX_ATTEMPTS)) < MAX_ATTEMPTS
        if not facts.tag_commit and not (failed and attempts_left):
            # A held tag stage never created the tag: run Release tag again on the release commit, while it is main.
            if facts.release_commit and facts.main_tip == facts.release_commit:
                return [("dispatch", "release-tag.yml", {"sha": facts.release_commit})]
            msg = "no tag, no failed Release tag run, and main moved on: merge a recovery release commit"
            raise ControlError(msg)
        if not failed:
            msg = "no failed Release tag run of the tag's commit to rerun"
            raise ControlError(msg)
        if int(run.get("run_attempt", MAX_ATTEMPTS)) >= MAX_ATTEMPTS:
            msg = f"run {run.get('id')} used its {MAX_ATTEMPTS} attempts: a recovery release commit replaces the tag"
            raise ControlError(msg)
        return [("rerun", int(run["id"]))]
    msg = f"stage {stage or '?'} cannot be retried here"
    raise ControlError(msg)


def _waive(stage: str, facts: Facts, text: str) -> list[tuple[Any, ...]]:
    if stage not in WAIVABLE:
        msg = f"stage {stage or '?'} is never waived (only {', '.join(sorted(WAIVABLE))})"
        raise ControlError(msg)
    if stage == "ios":
        return [("status", "ios", "success", facts.tag_commit, text)]
    run = facts.candidate_run or {}
    if run.get("run_attempt") != MAX_ATTEMPTS - 1 or run.get("conclusion") != "failure":
        msg = "only a failed second candidate attempt is waived into its third"
        raise ControlError(msg)
    return [("rerun", int(run["id"])), ("status", "rerun", "pending", str(run.get("head_sha", "")), text)]


def _hold(  # noqa: PLR0913 - one act: its inputs, the facts and the current hold
    action: str, stage: str, version: str, facts: Facts, *, current_hold: str, text: str
) -> list[tuple[Any, ...]]:
    """Hold, resume (a stage, or every stage a gate held) or abort (hold all and cancel the version's runs)."""
    hold = new_hold(current_hold, action, stage)
    ops: list[tuple[Any, ...]] = [("set-hold", hold)]
    if facts.commit:  # the live copy a waiting gate reads (`gate --wait`)
        ops.append(("status", "hold", "pending" if hold else "success", facts.commit, hold or "clear"))
    if action == "abort":
        ops += [("cancel", run_id) for run_id in facts.active_runs]
        if facts.commit:
            ops.append(("status", "control", "failure", facts.commit, text))
    if action == "resume":
        for name in [stage] if stage else list(facts.held):
            ops.extend(op for op in _retry(name, version, facts) if op not in ops)
    return ops


def plan(  # noqa: PLR0913 - one act: its inputs, the facts and the current hold
    action: str, stage: str, version: str, facts: Facts, *, current_hold: str, text: str
) -> list[tuple[Any, ...]]:
    """The operations one control act performs, in order.

    Raises:
        ControlError: The act is not possible for these facts.
    """
    if not VERSION.fullmatch(version):
        msg = "version must be X.Y.Z or X.Y.ZrcN"
        raise ControlError(msg)
    if stage and stage not in STAGES:
        msg = f"unknown release stage {stage!r}"
        raise ControlError(msg)
    if action == "status":
        return [("summary",)]
    if action in {"hold", "resume", "abort"}:
        return _hold(action, stage, version, facts, current_hold=current_hold, text=text)
    if action == "retry":
        return _retry(stage, version, facts)
    if action == "waive":
        return _waive(stage, facts, text)
    if not facts.main_message.startswith(f"chore(release): v{version}"):
        msg = f"main's tip is no release commit of v{version}: merge the recovery release commit first"
        raise ControlError(msg)
    return [("dispatch", "release-tag.yml", {"sha": facts.main_tip})]


def gh(args: Sequence[str], *, token: str = "") -> str:
    """One gh call; RELEASE_TOKEN only where GitHub needs more than the job token (repository variables).

    Raises:
        ControlError: gh failed.
    """
    env = dict(os.environ, GH_TOKEN=token) if token else None
    done = subprocess.run(["gh", *args], capture_output=True, text=True, check=False, timeout=120, env=env)  # noqa: S603, S607
    if done.returncode:
        msg = f"gh {' '.join(args[:3])} failed: {done.stderr.strip()[-300:]}"
        raise ControlError(msg)
    return done.stdout


def gather(version: str, repository: str) -> Facts:
    """Read the tag, the newest Release tag and candidate runs and main's tip."""

    def api(path: str) -> Any:  # noqa: ANN401 - JSON
        try:
            return json.loads(gh(["api", f"repos/{repository}/{path}"]) or "{}")
        except ControlError:
            return None

    return read_facts(version, api)


def read_facts(version: str, api: Callable[[str], Any]) -> Facts:
    """The facts from GitHub reads (`api(path)` returns JSON, None when absent)."""
    tag = f"v{version}"
    ref = api(f"git/ref/tags/{tag}") or {}
    target = ref.get("object") or {}
    commit = str(target.get("sha", ""))
    if target.get("type") == "tag":
        commit = str(((api(f"git/tags/{commit}") or {}).get("object") or {}).get("sha", ""))
    commit = commit if SHA.fullmatch(commit) else ""
    recent = api("commits?sha=main&per_page=50") or []
    release = next(
        (
            str(row.get("sha", ""))
            for row in recent
            if str((row.get("commit") or {}).get("message", "")).startswith(f"chore(release): {tag}")
        ),
        "",
    )
    anchor = commit or release
    runs = (api(f"actions/workflows/release-tag.yml/runs?head_sha={anchor}&per_page=20") or {}).get("workflow_runs", [])
    candidates = (api(f"actions/workflows/ci.yml/runs?branch=release/{tag}&per_page=20") or {}).get("workflow_runs", [])
    tip = api("commits/main") or {}
    held_stages: list[str] = []
    if anchor:
        seen: set[str] = set()
        for item in api(f"commits/{anchor}/statuses?per_page=100") or []:  # newest first
            context = str(item.get("context", ""))
            if context.startswith("release/") and context not in seen:
                seen.add(context)
                if str(item.get("description") or "").startswith("held") and context[8:] in STAGES:
                    held_stages.append(context[8:])
    active = [int(row["id"]) for row in runs if row.get("status") != "completed"]
    for workflow in ("release-tail.yml", "release-ios.yml"):
        rows = (api(f"actions/workflows/{workflow}/runs?per_page=30") or {}).get("workflow_runs", [])
        active.extend(
            int(row["id"])
            for row in rows
            if row.get("status") != "completed" and str(row.get("display_title", "")).endswith(f" {tag}")
        )

    def newest(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
        return max(rows, key=lambda row: int(row.get("id", 0)), default=None)

    return Facts(
        tag_commit=commit,
        release_tag_run=newest(runs) if anchor else None,
        candidate_run=newest(candidates),
        main_tip=str(tip.get("sha", "")),
        main_message=str((tip.get("commit") or {}).get("message", "")),
        release_commit=release,
        held=tuple(held_stages),
        active_runs=tuple(active),
    )


def execute(ops: list[tuple[Any, ...]], *, version: str, env: Mapping[str, str]) -> list[str]:
    """Perform the planned operations; returns one line per operation.

    Raises:
        ControlError: A write failed, or setting RELEASE_HOLD lacks its token.
    """
    repository = env["GITHUB_REPOSITORY"]
    done = []
    for op in ops:
        kind = op[0]
        if kind == "set-hold":
            token = env.get("RELEASE_TOKEN", "")
            if not token:
                msg = "RELEASE_TOKEN (Variables: write) is needed to set RELEASE_HOLD"
                raise ControlError(msg)
            gh(["variable", "set", "RELEASE_HOLD", "-R", repository, "--body", op[1]], token=token)
            done.append(f"RELEASE_HOLD={op[1] or '(empty)'}")
        elif kind == "dispatch":
            fields = [item for key, value in op[2].items() for item in ("-f", f"{key}={value}")]
            gh(["workflow", "run", op[1], "-R", repository, "--ref", "main", *fields])
            done.append(f"dispatched {op[1]} {op[2]}")
        elif kind == "rerun":
            gh(["api", "--method", "POST", f"repos/{repository}/actions/runs/{op[1]}/rerun-failed-jobs"])
            done.append(f"reran the failed jobs of run {op[1]}")
        elif kind == "cancel":
            gh(["api", "--method", "POST", f"repos/{repository}/actions/runs/{op[1]}/cancel"])
            done.append(f"cancelled run {op[1]}")
        elif kind == "status":
            post_status(op[1], op[2], op[3], op[4], env=env)
            done.append(f"release/{op[1]} {op[2]}: {op[4]}")
        else:
            done.append(f"stage table: scripts/release_status.py {version}")
    return done


PLUGINS = "helmut-hoffer-von-ankershoffen/heinzel-plugins"
DIGEST = re.compile(r"[0-9a-f]{64}")


def core_released_payload(version: str, wheel_url: str, wheel_sha256: str) -> dict[str, Any]:
    """The `core-released` repository_dispatch body the plugins' gallery-refresh.yml reads.

    Raises:
        ControlError: An input is not the accepted release's exact identity.
    """
    tag = f"v{version}"
    if (
        not FINAL.fullmatch(version)
        or not DIGEST.fullmatch(wheel_sha256)
        or not wheel_url.startswith(f"https://github.com/{REPOSITORY}/releases/download/{tag}/")
        or not wheel_url.endswith(".whl")
    ):
        msg = "core-released needs a final X.Y.Z, the release's own wheel URL and its SHA-256"
        raise ControlError(msg)
    return {
        "event_type": "core-released",
        "client_payload": {"version": version, "tag": tag, "wheel_url": wheel_url, "wheel_sha256": wheel_sha256},
    }


def notify_plugins(  # noqa: PLR0913 - the runner and poster are injected for tests
    version: str,
    wheel_url: str,
    wheel_sha256: str,
    *,
    env: Mapping[str, str],
    send: Callable[[dict[str, Any], str], None] | None = None,
    post: Callable[[str, str], None] | None = None,
) -> str:
    """Tell the plugins repository an accepted Core release exists; never fails the release.

    Returns the line for the log. A missing token or a failed dispatch is logged and posted as `release/plugins`
    failure, so the operator sees it and can dispatch the plugins' gallery-refresh.yml by hand.

    Raises:
        ControlError: Never to the caller: every refusal becomes the failure line.
    """
    token = env.get("RELEASE_TOKEN", "")

    def dispatch(body: dict[str, Any], key: str) -> None:
        done = subprocess.run(  # noqa: S603
            ["gh", "api", "--method", "POST", f"repos/{PLUGINS}/dispatches", "--input", "-"],  # noqa: S607
            input=json.dumps(body),
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
            env=dict(os.environ, GH_TOKEN=key),
        )
        if done.returncode:
            msg = f"dispatch failed: {done.stderr.strip()[-200:]}"
            raise ControlError(msg)

    def send_with_token(body: dict[str, Any]) -> None:
        if not token:
            msg = "RELEASE_TOKEN is missing (Contents: write on heinzel-plugins)"
            raise ControlError(msg)
        (send or dispatch)(body, token)

    try:
        send_with_token(core_released_payload(version, wheel_url, wheel_sha256))
    except ControlError as exc:
        line = f"plugins not told of v{version}: {exc}"
        state = "failure"
    else:
        line = f"plugins told: core-released v{version}"
        state = "success"
    if post is not None:
        try:
            post(state, line)
        except (ControlError, KeyError) as exc:
            line += f" (status not posted: {exc})"
    return line


def gate_command(stage: str, commit: str, wait: float, env: Mapping[str, str]) -> int:
    """The gate step of a workflow job."""
    repository = env.get("GITHUB_REPOSITORY", "")

    def api(path: str) -> Any:  # noqa: ANN401 - JSON
        try:
            return json.loads(gh(["api", f"repos/{repository}/{path}"]) or "{}")
        except (ControlError, ValueError, OSError):
            return None

    def post(text: str) -> None:
        if SHA.fullmatch(commit) and env.get("GH_TOKEN"):
            try:
                post_status(stage, "pending", commit, text, env=env)
            except (ControlError, KeyError) as exc:
                print(f"note: {exc}", file=sys.stderr)

    code = gate(stage, env=env, commit=commit, wait=wait, api=api if wait else None, post=post)
    if code:
        print(f"held: RELEASE_HOLD holds {stage}; clear it and resume in Release control", file=sys.stderr)
    else:
        print(f"ok   release stage {stage} not held")
    return code


def main(argv: Sequence[str] | None = None) -> int:
    """The command line."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    gate_cmd = sub.add_parser("gate")
    gate_cmd.add_argument("stage")
    gate_cmd.add_argument("--commit", default="", help="the release commit: post the held status there")
    gate_cmd.add_argument("--wait", type=float, default=0, help="seconds to wait for the hold to clear")
    status = sub.add_parser("status")
    status.add_argument("stage")
    status.add_argument("state")
    status.add_argument("--commit", required=True)
    status.add_argument("--description", required=True)
    status.add_argument("--record", default="", help="a notary record whose submission id and status join the text")
    tell = sub.add_parser("notify-plugins", help="send core-released to the plugins repository; never fails")
    tell.add_argument("--version", required=True)
    tell.add_argument("--wheel-url", required=True)
    tell.add_argument("--wheel-sha256", required=True)
    tell.add_argument("--commit", default="", help="the release commit: post release/plugins there")
    act = sub.add_parser("control")
    act.add_argument("action", choices=sorted(ACTIONS))
    act.add_argument("--version", required=True)
    act.add_argument("--stage", default="")
    act.add_argument("--reason", default="")
    act.add_argument("--bead", default="")
    args = parser.parse_args(argv)
    try:
        if args.command == "gate":
            return gate_command(args.stage, args.commit, args.wait, os.environ)
        if args.command == "notify-plugins":
            commit = args.commit

            def post(state: str, text: str) -> None:
                if SHA.fullmatch(commit):
                    post_status("plugins", state, commit, text, env=os.environ)

            print(notify_plugins(args.version, args.wheel_url, args.wheel_sha256, env=os.environ, post=post))
            return 0
        if args.command == "control":
            env = os.environ
            actor = env.get("GITHUB_ACTOR", "")
            authorize(args.action, actor, env.get("RELEASE_OPERATORS", ""), args.reason, args.bead)
            text = f"{args.action} {args.stage or 'all'} by {actor}: {args.bead} {args.reason}".strip()
            facts = gather(args.version, env["GITHUB_REPOSITORY"])
            ops = plan(
                args.action, args.stage, args.version, facts, current_hold=env.get("RELEASE_HOLD", ""), text=text
            )
            lines = execute(ops, version=args.version, env=env)
            print("\n".join(lines))
            if summary := env.get("GITHUB_STEP_SUMMARY"):
                with Path(summary).open("a", encoding="utf-8") as stream:
                    stream.write(
                        f"Release control v{args.version}: {text}\n\n" + "\n".join(f"- {line}" for line in lines) + "\n"
                    )
            return 0
        description = args.description + notary_text(args.record)
        post_status(args.stage, args.state, args.commit, description, env=os.environ)
    except (ControlError, KeyError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"ok   release/{args.stage} {args.state}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
