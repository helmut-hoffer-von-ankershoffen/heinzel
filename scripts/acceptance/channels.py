"""Prove that choosing another channel works by itself: a published hz on Stable gets the newest Dev, and goes back.

  channels.py --from X.Y.Z|X.Y.ZrcN|stable|previous --to X.Y.ZrcN|dev [--output FILE]

Everybody who chooses Dev in Settings relies on this path, and no other proof takes it: `scenario.py` moves from one
Stable to the next, `stable_update.py` updates by hand. hz 0.9.98 could not take it: it asked uv's record of a
downloaded wheel for a checksum that uv leaves out, so it refused every Dev version it had just installed.

One story in one private home, with the harness and the helpers of `scenario.py`:

- P0: both published apps are bound by sha256 to the wheels of their Core releases.
- B1, B2: the starting version is installed as published, with a person's plugins, settings and choices.
- S1: it follows Stable, and there it is not offered the Dev version.
- C1: the person chooses Dev, and does nothing else from here on.
- B3: two `hz ui serve` on the same state folder.
- B4: the automatic updater's own check installs the Dev version and both servers serve it.
- T1, B5: it answers a chat; the installed files are exactly the release's, settings and plugins are kept.
- D1: no unfinished installation is left behind.
- C2: the person chooses Stable again: hz keeps its version, says so, and an update changes nothing.
- T16: no forbidden error in any log.

`stable` is the newest release, `dev` the newest accepted candidate, `previous` the accepted candidate before `--to`.
Accepted is what the candidate's `acceptance.json` says, as for hz itself: a rejected candidate has that file too, and
hz never installs it. A verdict that cannot be read ends the proof and says so.
A `stable` from before `ABLE` proves nothing and fails nothing: the verdict says START_TOO_OLD. Named by its number it
runs, to show the fault.

The list that names an older Dev version is GitHub's, and hz asks it without a login: 60 requests an hour for all who
share the machine's address. When they are used up and nothing else is wrong (`only_the_limit`), nothing was tested: the
verdict is REFUSED. It is red, except with `--fresh-machine`: then the workflow runs the proof once more elsewhere.

A candidate may be accepted while the proof waits for the one before it. The servers then rightly take the newer one, so
with `--to dev` the story starts over with that one; asked for by its number, the older one can no longer be proven.
"""

import argparse
import http.client
import importlib.util
import json
import os
import re
import shutil
import stat
import sys
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

DIRECTORY = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("acceptance_scenario", DIRECTORY / "scenario.py")
SCENARIO = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(SCENARIO)
HARNESS = SCENARIO.HARNESS
reader = HARNESS.reader

STEPS = ("P0", "B1", "B2", "S1", "C1", "B3", "B4", "T1", "B5", "D1", "C2", "T16")
CASE = "C"
HARNESS.CASES[CASE] = "change_of_channel"  # this process's copy only
RESULT = Path("reports/acceptance/channels.json")
"""Where the result goes unless `--output` says otherwise, and what `--summary` shows on the job's page."""
ABLE = "0.9.99rc40"
"""The first version that can take this path by the channel's name of today. An earlier Stable refuses every Dev version
it has just installed, and no later release can change that: its people get the repaired updater with the next one."""
VERDICT = "acceptance.json"
NAMES = ("stable", "previous", "dev")
UNFINISHED = ("daemon/mutation-pending.json", "daemon/standard-install-pending.json")


TRIES = 2
"""How often the story may start: once more when a newer candidate was accepted meanwhile."""


class StartTooOld(Exception):
    """Today's Stable is from before `ABLE`: a known fault of that version, no news about the candidate."""


class Overtaken(HARNESS.StepFailed):
    """A newer candidate was accepted during the proof, and the servers took that one."""


def is_version(version):
    """Whether it names one published release or candidate."""
    return HARNESS.is_final_version(version) or bool(HARNESS.RC_VERSION.fullmatch(version))


def was_accepted(version):
    """The verdict in the candidate's `acceptance.json`. One that cannot be read is neither a yes nor a no."""
    url = f"{HARNESS.CORE_REPOSITORY}/releases/download/v{version}/{VERDICT}"
    try:
        verdict = json.loads(HARNESS.fetch(url, 4096))
    except (OSError, ValueError, http.client.HTTPException) as error:
        message = f"The verdict on {version} cannot be read: {type(error).__name__}: {error}"
        raise HARNESS.StepFailed(message) from error
    HARNESS.check(
        isinstance(verdict, dict)
        and (verdict.get("project"), verdict.get("version")) == ("heinzel", version)
        and type(verdict.get("accepted")) is bool,
        f"The verdict on {version} cannot be read: it does not say whether this version was accepted",
    )
    return verdict["accepted"]


def resolve(start, target, releases):
    """The two versions to use, from GitHub's list of releases; a name stands for what it means now.

    Verdicts are read from the newest candidate down, only until one accepts.
    """
    versions = {item["tag_name"].removeprefix("v"): item for item in releases if not item.get("draft")}
    judged = sorted(
        (
            version
            for version, item in versions.items()
            if HARNESS.RC_VERSION.fullmatch(version)
            and any(asset["name"] == VERDICT for asset in item.get("assets", []))
        ),
        key=HARNESS.release_key,
        reverse=True,
    )
    if target == "dev":
        target = next(filter(was_accepted, judged), None)
        HARNESS.check(target, "No accepted candidate is published")
    if start == "stable":
        finals = [v for v, item in versions.items() if HARNESS.is_final_version(v) and not item.get("prerelease")]
        HARNESS.check(finals, "No stable release is published")
        start = max(finals, key=HARNESS.release_key)
    elif start == "previous":
        earlier = (v for v in judged if HARNESS.release_key(v) < HARNESS.release_key(target))
        start = next(filter(was_accepted, earlier), None)
        HARNESS.check(start, f"No accepted candidate precedes {target}")
    HARNESS.check(
        HARNESS.release_key(start) < HARNESS.release_key(target),
        f"{start} is not older than {target}: nothing to prove",
    )
    return start, target


def bind_app(version, folder):
    """The published app of `version`, every file bound by sha256, its Core to the wheel of the Core release."""
    if HARNESS.is_final_version(version):
        return HARNESS.bind_old_app(version, folder)
    HARNESS.PRERELEASE = version
    url = f"{HARNESS.COLLECTION}/releases/download/app-v{version}/standard.json"
    raw = HARNESS.fetch(url, 1024 * 1024)
    profile = json.loads(raw)
    HARNESS.check(
        profile.get("format") == 2 and profile.get("core_version") == version, f"app-v{version} is not format 2"
    )
    folder.mkdir()
    bound = HARNESS.fetch_artifacts(profile, version, folder)
    wheel = HARNESS.fetch(f"{HARNESS.CORE_REPOSITORY}/releases/download/v{version}/heinzel-{version}-py3-none-any.whl")
    HARNESS.check(
        HARNESS.sha256(wheel) == bound["heinzel"]["sha256"], f"app-v{version}'s Core differs from its release's wheel"
    )
    return {
        "profile": profile,
        "accepted": folder,
        "version": version,
        "url": url,
        "profile_sha256": HARNESS.sha256(raw),
    }


def first_command(old):
    """How a person gets the starting version: from the package index, or a candidate by its own wheel."""
    if HARNESS.is_final_version(old["version"]):
        return ["uvx", f"heinzel@{old['version']}"]
    core = next(a for a in old["profile"]["artifacts"] if a["name"] == "heinzel")
    return ["uvx", "--from", str(old["accepted"] / core["filename"]), "heinzel"]


def choose(case, version, channel):
    """The person's choice, as Settings and the command line make it."""
    answer = HARNESS.hz(case, "system", "channel", "--to", channel, "--yes", label=f"choose-{channel}")
    HARNESS.check(answer["channel"] == channel, f"hz {version} did not choose {channel}: {answer.get('statement')}")
    return {"channel": answer["channel"], "statement": answer.get("statement")}


def preview(case, label):
    """What an update would do now; it changes nothing."""
    return HARNESS.hz(case, "system", "update", "--preview", label=label)


def stays_on_stable(case, old, new):
    """S1: on Stable the Dev version is not offered."""
    channel = HARNESS.hz(case, "system", "channel", label="channel-before")
    HARNESS.check(channel["channel"] == "stable", f"A new installation follows {channel['channel']}, not Stable")
    plan = preview(case, "preview-on-stable")
    target = (plan.get("plan") or {}).get("target")
    HARNESS.check(target != new["version"], f"hz {old['version']} on Stable offers {target}")
    return {"channel": "stable", "offered": target}


def choose_dev(case, old):
    """C1: the choice; what it wrote belongs to the settings that the update must keep."""
    evidence = choose(case, old["version"], "dev")
    case.notes["config_before"] = HARNESS.snapshot_files(case.root / "config_home")
    return evidence


def not_overtaken(target):
    """Ends the wait for `target` at once when a server already runs a newer version: `target` will not come any more."""

    def look(status):
        version = status.get("version") or ""
        if is_version(version) and HARNESS.release_key(version) > HARNESS.release_key(target):
            message = f"{version} was accepted while the proof waited for {target}, and hz took it"
            raise Overtaken(message)

    return look


def only_the_limit(case, servers, statuses, releases):
    """Whether GitHub's used-up limit for this address alone kept hz from the list that names the Dev version.

    hz held a newer release back and so needed that list; it was refused for the limit, and the address has nothing left
    now. Both servers still run, and in no answer had the updater found, tried or failed anything. Else it is a failure.
    """
    old, new = (release["version"] for release in releases)
    held = {status.get("core_held") for status in statuses} - {None}
    github = case.ctx.get("github")
    return bool(
        held
        and all(is_version(v) and HARNESS.release_key(v) > HARNESS.release_key(new) for v in held)
        and all((status.get("version"), status.get("phase")) == (old, "idle") for status in statuses)
        and not any(status.get(name) for status in statuses for name in ("core", "message", "error", "last_failure"))
        and all(server.process.status is None for server in servers)
        and not (github and github.limited)
        and HARNESS.limit_met(case)
        and (HARNESS.address_left(old) or {}).get("left") == 0
    )


def nothing_unfinished(case):
    """D1: no marker of an installation that began and did not end; it would stop every later update."""
    left = [name for name in UNFINISHED if os.path.lexists(case.root / "state_dir" / name)]
    HARNESS.check(not left, f"The update left an unfinished installation behind: {', '.join(left)}")
    return {"unfinished": []}


def back_to_stable(case, new):
    """C2: hz never downgrades: the version stays, is said, and an update leaves it alone."""
    evidence = choose(case, new["version"], "stable")
    plan = preview(case, "preview-back-on-stable")
    target = (plan.get("plan") or {}).get("target")
    HARNESS.check(target is None, f"Back on Stable, hz {new['version']} would go to {target}")
    result = HARNESS.hz(case, "system", "update", label="update-back-on-stable")
    HARNESS.check(
        result["before"] == result["after"] == new["version"],
        f"Back on Stable an update went from {result['before']} to {result['after']}",
    )
    return {**evidence, "core": (plan.get("plan") or {}).get("core"), "version": result["after"]}


def story(case, result, releases, servers, at, deadline, statuses):
    """Every step after the installation, in the order of the module's text; `statuses` gets the updater's answers."""
    old, new = releases
    overtaken = not_overtaken(new["version"])

    def look(status):
        statuses.append(status)
        overtaken(status)

    def step(ident, text, action):
        at(ident)
        case.step(text, action)
        SCENARIO.record(result, ident, "PASS", case)

    step("B2", "user state before the change", lambda: SCENARIO.prepare_state(case))
    step("S1", "on Stable, Dev is not offered", lambda: stays_on_stable(case, old, new))
    step("C1", "the person chooses Dev", lambda: choose_dev(case, old))
    at("B3")
    started, evidence = case.step(
        "two servers on one state folder", lambda: SCENARIO.start_servers(case, old["version"])
    )
    servers.extend(started)
    case.steps[-1]["evidence"] = evidence
    SCENARIO.record(result, "B3", "PASS", case)
    step(
        "B4",
        "the automatic update to Dev, no button",
        lambda: SCENARIO.await_update(case, servers, new["version"], deadline, look=look),
    )
    if not HARNESS.is_final_version(new["version"]):
        HARNESS.PRERELEASE = new["version"]
    step("T1", "web chat answered by the local test model", lambda: SCENARIO.chat(servers[0]))
    at("B5")
    case.step("stop both servers", lambda: SCENARIO.stop_all(case, servers))
    step("B5", "state after the update", lambda: SCENARIO.verify_after(case, old, new))
    step("D1", "no unfinished installation", lambda: nothing_unfinished(case))
    step("C2", "back on Stable nothing is downgraded", lambda: back_to_stable(case, new))


def run(args, parent, result, ctx_base):
    """Every step in order; the first failure ends the story, and every later step says it did not run."""
    releases = json.loads(ctx_base["read"](f"{HARNESS.RELEASES}?per_page=100"))
    start, target = resolve(args.start, args.target, releases)
    if args.start == "stable" and HARNESS.release_key(start) < HARNESS.release_key(ABLE):
        result["release"] = {"from_version": start, "target_version": target}
        raise StartTooOld(f"hz {start} cannot change to Dev by itself; versions from {ABLE} on can")
    new, old = bind_app(target, parent / "accepted"), bind_app(start, parent / "accepted-from")
    HARNESS.PRERELEASE = None if HARNESS.is_final_version(start) else start
    result["release"] = {
        "from_version": old["version"],
        "from_profile_sha256": old["profile_sha256"],
        "target_version": new["version"],
        "target_profile_sha256": new["profile_sha256"],
    }
    SCENARIO.record(result, "P0", "PASS")
    ctx = {
        **ctx_base,
        "args": SimpleNamespace(expect_version=old["version"]),
        "profile": old["profile"],
        "accepted": old["accepted"],
        "explicit_profile": None,
    }
    case = HARNESS.Case(CASE, parent, ctx)
    result["root"] = str(case.root)
    servers, statuses, progress = [], [], {"current": "B1"}

    def at(ident):
        progress["current"] = ident

    try:
        case.provide_uv()
        case.step("the user's default state folder, in the private home", lambda: SCENARIO.default_state_folder(case))
        HARNESS.install_published(case, old, first_command(old))
        SCENARIO.record(result, "B1", "PASS", case)
        story(case, result, (old, new), servers, at, args.deadline, statuses)
        at(None)
    except (HARNESS.StepFailed, HARNESS.Refused, HARNESS.Unprovable) as error:
        result["overtaken"] = isinstance(error, Overtaken)
        status = {HARNESS.Refused: "REFUSED", HARNESS.Unprovable: "UNPROVABLE"}.get(type(error), "FAIL")
        if progress["current"] == "B4" and only_the_limit(case, servers, statuses, (old, new)):
            status, result["used_up"] = "REFUSED", True
        limit = HARNESS.limit_met(case)
        why = HARNESS.redact(str(error))[:700] + (f" ({limit})" if limit else "")
        SCENARIO.record(result, progress["current"], status, why=why)
    finally:
        for server in servers:
            if not server.stopped:
                try:
                    server.stop()
                except HARNESS.StepFailed as error:
                    result.setdefault("cleanup_failures", []).append(HARNESS.redact(str(error))[:300])
    if progress["current"] is not None:
        for ident in STEPS[STEPS.index(progress["current"]) + 1 : -1]:
            SCENARIO.record(result, ident, "NOT_RUN", why=f"{progress['current']} did not pass")
    why = json.dumps(case.hits)[:800] if case.hits else None
    SCENARIO.record(result, "T16", "FAIL" if case.hits else "PASS", why=why)
    result["case"] = {
        "steps": case.steps,
        "first_failure": case.first_failure,
        "seconds": round(time.monotonic() - case.started, 1),
    }
    return case


def run_newest(args, parent, result, ctx_base):
    """The story with the newest Dev version, from the start again when a newer one came; every case it opened."""
    cases = []
    for attempt in range(1, TRIES + 1):
        folder = parent / f"try-{attempt}"
        folder.mkdir(mode=0o700)
        result.update(steps={}, overtaken=False, used_up=False)
        cases.append(run(args, folder, result, ctx_base))
        if not result["overtaken"] or args.target != "dev":
            break
        result.setdefault("started_over", []).append(result["steps"]["B4"]["why"])
    return cases


def parse_args(argv=None):
    """The command line; only published releases and candidates are taken."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--from", dest="start", required=True, help="X.Y.Z, X.Y.ZrcN, `stable` or `previous`")
    parser.add_argument("--to", dest="target", default="dev", help="X.Y.ZrcN or `dev`")
    parser.add_argument("--deadline", type=int, default=SCENARIO.UPDATE_DEADLINE, help="Seconds the update may take")
    parser.add_argument("--output", type=Path, default=RESULT)
    parser.add_argument(
        "--fresh-machine",
        action="store_true",
        help=f"When only this address's used-up GitHub limit refuses the proof, leave its result in "
        f"{HARNESS.HANDED_ON.parent} and end well: the workflow runs it once more on a fresh machine",
    )
    parser.add_argument("--diagnostics", type=Path, help="Copy logs, the updater's plan and receipts here")
    args = parser.parse_args(argv)
    if args.start not in NAMES[:2] and not is_version(args.start):
        parser.error("--from takes a published version, `stable` or `previous`")
    if args.target != "dev" and not HARNESS.RC_VERSION.fullmatch(args.target):
        parser.error("--to takes a candidate or `dev`")
    if not 60 <= args.deadline <= 3600:
        parser.error("--deadline must be between 60 and 3600 seconds")
    return args


def main(argv=None):
    """Run the story and write its result; 0 only when every step passed, or a fresh machine runs it once more."""
    token = HARNESS.take_token(os.environ, sys.argv)
    args = parse_args(argv)
    HARNESS.require_isolated_python()
    os.umask(0o077)
    os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
    parent = Path(tempfile.mkdtemp(prefix="hz-channels-")).resolve(strict=True)
    info = parent.stat()
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
        sys.exit("The proof root is not private.")
    github = HARNESS.GitHubLogin(token, parent) if token else None
    guardian = HARNESS.load_vendor("guardian.py", HARNESS.GUARDIAN_SHA256)
    provenance = HARNESS.load_vendor("artifact_provenance.py", HARNESS.PROVENANCE_SHA256)
    result = {
        "schema": "acceptance-channels/v1",
        "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "ci": HARNESS.ci_record(),
        "platform": sys.platform,
        "verdict": "INCOMPLETE",
        "steps": {},
    }
    live = HARNESS.live_snapshot()
    cases, secrets = [], set()
    try:
        ctx = {
            "Guarded": guardian["Guarded"],
            "check_runtime": provenance["check_runtime"],
            "github": github,
            "read": reader(github),
        }
        cases = run_newest(args, parent, result, ctx)
        secrets = set().union(*(case.secrets for case in cases))
    except StartTooOld as error:
        result["verdict"], result["why"] = "START_TOO_OLD", str(error)
    except (HARNESS.StepFailed, OSError, ValueError, KeyError) as error:
        why = HARNESS.redact(f"{type(error).__name__}: {error}")[:500]
        SCENARIO.record(result, "P0", "FAIL", why=why)
    leaked = sum(HARNESS.secrets_in_logs(case.root, secrets) for case in cases)
    token_files = [found for case in cases for found in github.reached(case.root)] if github else []
    untouched = live == HARNESS.live_snapshot()
    result["isolation"] = {"live_untouched": untouched, "logs_with_session_tokens": leaked, "token_files": token_files}
    states = [result["steps"].get(ident, {}).get("status") for ident in STEPS]
    clean = untouched and not leaked and not token_files
    proven = all(state == "PASS" for state in states) and clean
    refused = bool(result.get("used_up")) and result["steps"]["T16"]["status"] == "PASS" and clean
    on = refused and args.fresh_machine
    too_old = result["verdict"] == "START_TOO_OLD"
    if not too_old:
        result["verdict"] = "CHANNELS_PROVEN" if proven else "REFUSED" if refused else "CHANNELS_NOT_PROVEN"
    if on:
        result["fresh_machine"] = "Nothing was tested here; the proof runs once more on a fresh machine."
    result["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    if cases and args.diagnostics:
        result["diagnostics"] = SCENARIO.save_diagnostics(cases[-1], args.diagnostics, secrets)
    path = parent / "channels.json"
    HARNESS.write_result(path, result, secrets)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, args.output)
    if on:
        HARNESS.copy_result(path, HARNESS.HANDED_ON)
        print(f"::warning title=Refused here, runs once more on a fresh machine::{result['steps']['B4']['why']}")
    print(summary(path))
    return 0 if proven or too_old or on else 1


def summary(path):
    """The result as a table for the job's page."""
    try:
        result = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return "## Change of channel\n\nNo result was written.\n"
    release = result.get("release", {})
    way = f"{release.get('from_version', '?')} on Stable to {release.get('target_version', '?')} on Dev"
    lines = [f"## {way}: {result.get('verdict')}", ""]
    if result.get("verdict") == "START_TOO_OLD":
        return "\n".join([*lines, f"{result.get('why')}. Nothing was run."]) + "\n"
    if result.get("fresh_machine"):
        lines += [result["fresh_machine"], ""]
    lines += [f"Started over: {why}.\n" for why in result.get("started_over", [])]
    lines += ["| Step | Status | Why |", "|---|---|---|"]
    for ident in STEPS:
        step = result.get("steps", {}).get(ident, {})
        why = re.sub(r"[|\n]", " ", str(step.get("why") or ""))[:500]
        lines.append(f"| {ident} | {step.get('status', 'NOT_RUN')} | {why} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    if sys.argv[1:] == ["--summary"]:
        print(summary(RESULT))
        sys.exit(0)
    sys.exit(main())
