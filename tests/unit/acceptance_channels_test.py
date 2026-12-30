"""The proof that a change of channel works by itself: its decisions and its workflow, without network or installs."""

import http.client
import importlib.util
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from heinzel.testing import scaled

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts/acceptance/channels.py"


def load():
    spec = importlib.util.spec_from_file_location("acceptance_channels_under_test", SCRIPT)
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


channels = load()


REJECTED = {"0.9.99rc68"}


@pytest.fixture(autouse=True)
def verdicts(monkeypatch):
    """Each candidate's `acceptance.json`, served instead of GitHub's; the versions whose verdict was read, in order."""
    read = []

    def fetch(url, _limit):
        version = url.split("/")[-2].removeprefix("v")
        assert url == f"{channels.HARNESS.CORE_REPOSITORY}/releases/download/v{version}/acceptance.json"
        read.append(version)
        return json.dumps({"project": "heinzel", "version": version, "accepted": version not in REJECTED}).encode()

    monkeypatch.setattr(channels.HARNESS, "fetch", fetch)
    return read


def release(version, *, accepted=True, prerelease=None, draft=False):
    return {
        "tag_name": f"v{version}",
        "draft": draft,
        "prerelease": "rc" in version if prerelease is None else prerelease,
        "assets": [{"name": "acceptance.json"}] if accepted else [],
    }


LIST = [
    release("0.9.99rc72", accepted=False),
    release("0.9.99rc71"),
    release("0.9.99rc70", accepted=False),
    release("0.9.99rc69"),
    release("0.9.99rc68"),
    release("0.9.99rc9"),
    release("0.9.98"),
    release("0.9.97"),
]


def test_names_mean_the_newest_accepted_candidate_the_one_before_it_and_todays_stable():
    assert channels.resolve("previous", "dev", LIST) == ("0.9.99rc69", "0.9.99rc71")
    assert channels.resolve("stable", "dev", LIST) == ("0.9.98", "0.9.99rc71")
    assert channels.resolve("previous", "0.9.99rc69", LIST) == ("0.9.99rc9", "0.9.99rc69")
    assert channels.resolve("0.9.99rc70", "0.9.99rc72", LIST) == ("0.9.99rc70", "0.9.99rc72")


def test_a_rejected_candidate_is_not_dev_and_no_verdict_is_read_in_vain(verdicts):
    """rc94 had an acceptance.json that said no. hz rightly left it alone, and the proof waited for it in vain."""
    rejected = [release("0.9.99rc68"), release("0.9.99rc9"), release("0.9.98")]
    assert channels.resolve("stable", "dev", rejected) == ("0.9.98", "0.9.99rc9")
    assert verdicts == ["0.9.99rc68", "0.9.99rc9"]
    verdicts.clear()
    assert channels.resolve("previous", "0.9.99rc69", LIST)[0] == "0.9.99rc9"
    assert verdicts == ["0.9.99rc68", "0.9.99rc9"]
    verdicts.clear()
    assert channels.resolve("previous", "dev", LIST) == ("0.9.99rc69", "0.9.99rc71")
    assert verdicts == ["0.9.99rc71", "0.9.99rc69"]
    with pytest.raises(channels.HARNESS.StepFailed, match="No accepted candidate"):
        channels.resolve("stable", "dev", [release("0.9.99rc68"), release("0.9.98")])


@pytest.mark.parametrize(
    "answer",
    [
        OSError("no network"),
        http.client.IncompleteRead(b""),
        b"<html>",
        b"[]",
        b"{}",
        b'{"project": "heinzel", "version": "0.9.99rc70", "accepted": true}',
        b'{"project": "heinzel", "version": "0.9.99rc71", "accepted": "true"}',
    ],
)
def test_a_verdict_that_cannot_be_read_is_neither_a_yes_nor_skipped(monkeypatch, answer):
    def fetch(*_):
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(channels.HARNESS, "fetch", fetch)
    with pytest.raises(channels.HARNESS.StepFailed, match=r"verdict on 0\.9\.99rc71 cannot be read"):
        channels.resolve("stable", "dev", LIST)


def test_a_draft_and_a_final_that_is_still_a_candidate_are_no_stable():
    newer = [release("0.9.100", prerelease=True), release("0.9.99", draft=True), *LIST]
    assert channels.resolve("stable", "dev", newer)[0] == "0.9.98"


@pytest.mark.parametrize(
    ("start", "target", "releases", "words"),
    [
        ("stable", "dev", [release("0.9.98")], "No accepted candidate"),
        ("previous", "dev", [release("0.9.99rc1")], "No accepted candidate precedes"),
        ("stable", "dev", [release("0.9.99rc1")], "No stable release"),
        ("0.9.99rc71", "0.9.99rc69", LIST, "is not older"),
        ("stable", "dev", [release("0.9.99"), *LIST], "is not older"),
    ],
)
def test_a_pair_that_proves_nothing_is_refused(start, target, releases, words):
    with pytest.raises(channels.HARNESS.StepFailed, match=words):
        channels.resolve(start, target, releases)


def test_a_newer_version_ends_the_wait_and_an_older_one_does_not():
    look = channels.not_overtaken("0.9.99rc71")
    for version in ("0.9.99rc70", "0.9.99rc71", "", None, "0.9.99.dev1"):
        look({"version": version, "phase": "applying"})
    with pytest.raises(channels.Overtaken, match=r"0\.9\.99rc72 was accepted while the proof waited for 0\.9\.99rc71"):
        look({"version": "0.9.99rc72", "phase": "idle"})


@pytest.mark.parametrize(
    ("asked_for", "overtaken", "runs"),
    [("dev", [False], 1), ("dev", [True, False], 2), ("dev", [True, True], 2), ("0.9.99rc71", [True], 1)],
)
def test_a_newer_candidate_starts_the_story_over_once(monkeypatch, tmp_path, asked_for, overtaken, runs):
    """The older one can never be installed any more: waiting for it made a good release's proof red."""
    folders = []

    def story(_args, folder, result, _ctx):
        assert result["steps"] == {}  # nothing of the first try counts for the second
        folders.append(folder.name)
        result["overtaken"] = overtaken[len(folders) - 1]
        result["steps"]["B4"] = {"status": "FAIL" if result["overtaken"] else "PASS", "why": "0.9.99rc72 came"}
        return folder

    monkeypatch.setattr(channels, "run", story)
    result = {"steps": {}}
    assert len(channels.run_newest(SimpleNamespace(target=asked_for), tmp_path, result, {})) == runs
    assert folders == [f"try-{number}" for number in range(1, runs + 1)]
    assert result["steps"]["B4"]["status"] == ("FAIL" if overtaken[-1] else "PASS")
    assert ("started_over" in result) == (asked_for == "dev" and overtaken[0])


def start(monkeypatch, tmp_path, argument, *words):
    """`main` with GitHub's list as above; the installation is never reached."""
    harness = channels.HARNESS
    monkeypatch.setattr(harness, "take_token", lambda *_: "")
    monkeypatch.setattr(harness, "require_isolated_python", lambda: None)
    monkeypatch.setattr(channels.os, "dup2", lambda *_: 0)
    monkeypatch.setattr(channels.os, "umask", lambda _: 0)
    monkeypatch.setattr(channels.tempfile, "mkdtemp", lambda prefix: str(private))
    monkeypatch.setattr(harness, "live_snapshot", dict)
    monkeypatch.setattr(channels, "reader", lambda _: lambda _path: json.dumps(LIST).encode())
    asked = []

    def bind(version, folder):
        asked.append(version)
        msg = "stopped by the test"
        raise harness.StepFailed(msg)

    monkeypatch.setattr(channels, "bind_app", bind)
    private = tmp_path / "root"
    private.mkdir(mode=0o700)
    output = tmp_path / "channels.json"
    code = channels.main(["--from", argument, "--output", str(output), *words])
    return code, json.loads(output.read_text()), asked


def test_a_stable_that_cannot_do_it_is_no_fault_of_the_candidate(monkeypatch, tmp_path, capsys):
    code, result, asked = start(monkeypatch, tmp_path, "stable")
    assert (code, result["verdict"], asked) == (0, "START_TOO_OLD", [])
    assert "0.9.98 cannot change to Dev by itself" in capsys.readouterr().out


def test_named_by_its_number_the_same_version_runs_and_may_fail(monkeypatch, tmp_path):
    code, result, asked = start(monkeypatch, tmp_path, "0.9.98")
    assert (code, result["verdict"]) == (1, "CHANNELS_NOT_PROVEN")
    assert asked  # it began, so the fault would show


RESTING = {"version": "0.9.99rc69", "phase": "idle", "core": None, "core_held": None, "message": None}
WAITING = RESTING | {"core_held": "0.9.99rc72"}


def drained(monkeypatch, tmp_path, left=0):
    """A case as run 52689069717 left it: hz noted the limit, both servers run, the address has `left` requests."""
    root = tmp_path / "case"
    (root / "cache_dir").mkdir(parents=True)
    (root / "logs").mkdir()
    (root / "cache_dir/github-limit.json").write_text('{"until": 1798096139.0}', encoding="utf-8")
    monkeypatch.setattr(channels.HARNESS, "_release_quota", lambda *_: (left, 1798096139))
    servers = [SimpleNamespace(process=SimpleNamespace(status=None), stopped=True) for _ in range(2)]
    return SimpleNamespace(root=root, ctx={"github": SimpleNamespace(limited=False)}), servers


def only_the_limit(case, servers, statuses):
    return channels.only_the_limit(case, servers, statuses, ({"version": "0.9.99rc69"}, {"version": "0.9.99rc71"}))


def test_the_used_up_limit_is_the_cause_when_hz_needed_the_list_and_nothing_else_is_wrong(monkeypatch, tmp_path):
    assert only_the_limit(*drained(monkeypatch, tmp_path), [RESTING, WAITING, WAITING])


@pytest.mark.parametrize(
    "other",
    [
        {"core_held": "0.9.99rc71"},  # hz refused the very version it should install
        {"core": "0.9.99rc71"},  # it had found it, so it had the list
        {"phase": "countdown"},
        {"version": "0.9.99rc71"},
        {"message": "The update didn't work."},
        {"error": "hz: no answer"},
        {"last_failure": {"reason": "no checksum"}},
    ],
)
def test_with_the_limit_used_up_any_other_trouble_is_still_a_failure(monkeypatch, tmp_path, other):
    assert not only_the_limit(*drained(monkeypatch, tmp_path), [WAITING, WAITING | other, WAITING])


def test_without_proof_that_the_limit_did_it_the_failure_stands(monkeypatch, tmp_path):
    case, servers = drained(monkeypatch, tmp_path)
    assert not only_the_limit(case, servers, [])
    assert not only_the_limit(case, servers, [RESTING])  # nothing was held back, so hz needed no list
    servers[1].process.status = 1
    assert not only_the_limit(case, servers, [WAITING])
    servers[1].process.status = None
    case.ctx["github"].limited = True  # the job's token, not the address
    assert not only_the_limit(case, servers, [WAITING])
    case.ctx["github"].limited = False
    monkeypatch.setattr(channels.HARNESS, "_release_quota", lambda *_: (1, 1798096139))
    assert not only_the_limit(case, servers, [WAITING])
    monkeypatch.setattr(channels.HARNESS, "_release_quota", lambda *_: (0, 1798096139))
    assert only_the_limit(case, servers, [WAITING])
    (case.root / "cache_dir/github-limit.json").unlink()  # the address is drained, but hz never met it
    assert not only_the_limit(case, servers, [WAITING])


@pytest.mark.parametrize(("step", "left", "status"), [("B4", 0, "REFUSED"), ("B4", 9, "FAIL"), ("B5", 0, "FAIL")])
def test_only_the_wait_for_the_update_is_refused_for_the_limit(monkeypatch, tmp_path, step, left, status):
    harness = channels.HARNESS
    case, servers = drained(monkeypatch, tmp_path, left)
    case.__dict__.update(hits=[], steps=[], first_failure=None, started=0.0, provide_uv=lambda: None)
    case.step = lambda *_: None

    def story(_case, _result, _releases, started, at, _deadline, statuses):
        started.extend(servers)
        statuses.append(WAITING)
        at(step)
        harness.fail("Not both servers settled")

    monkeypatch.setattr(channels, "resolve", lambda *_: ("0.9.99rc69", "0.9.99rc71"))
    monkeypatch.setattr(channels, "bind_app", lambda version, _folder: APP | {"version": version})
    monkeypatch.setattr(channels, "first_command", lambda _old: [])
    monkeypatch.setattr(harness, "Case", lambda *_: case)
    monkeypatch.setattr(harness, "install_published", lambda *_: None)
    monkeypatch.setattr(channels, "story", story)
    result = {"steps": {}}
    args = SimpleNamespace(start="previous", target="dev", deadline=900)
    channels.run(args, tmp_path, result, {"read": lambda _path: b"[]"})
    assert result["steps"][step]["status"] == status
    assert "used up" in result["steps"][step]["why"]  # named either way
    assert result.get("used_up", False) == (status == "REFUSED")


APP = {"profile_sha256": "a" * 64, "profile": {}, "accepted": None}


@pytest.mark.parametrize(
    ("words", "used_up", "hits", "expected", "verdict"),
    [
        (["--fresh-machine"], True, "PASS", 0, "REFUSED"),
        ([], True, "PASS", 1, "REFUSED"),  # the fresh machine itself: final and red
        (["--fresh-machine"], False, "PASS", 1, "CHANNELS_NOT_PROVEN"),
        (["--fresh-machine"], True, "FAIL", 1, "CHANNELS_NOT_PROVEN"),
    ],
)
def test_only_a_proven_refusal_moves_to_a_fresh_machine(  # noqa: PLR0913, PLR0917 - one row per ending
    monkeypatch, tmp_path, capsys, words, used_up, hits, expected, verdict
):
    def story(_args, folder, result, _ctx):
        steps = {"B4": {"status": "REFUSED" if used_up else "FAIL", "why": "the limit"}, "T16": {"status": hits}}
        result.update(steps=steps, used_up=used_up)
        return SimpleNamespace(root=folder, secrets=set())

    monkeypatch.setattr(channels, "run", story)
    monkeypatch.chdir(tmp_path)
    code, result, _ = start(monkeypatch, tmp_path, "previous", *words)
    assert (code, result["verdict"]) == (expected, verdict)
    handed = tmp_path / channels.HARNESS.HANDED_ON
    assert handed.is_file() == (expected == 0)
    said = capsys.readouterr().out
    assert ("::warning title=Refused here" in said) == ("runs once more on a fresh machine" in said) == (expected == 0)


def test_nothing_after_the_choice_asks_for_the_update():
    """The updater has to find it alone; only the way back asks, to see that nothing is downgraded."""
    text = SCRIPT.read_text(encoding="utf-8")
    assert "/api/auto-update/check" not in text
    assert text.count('"system", "update", label=') == 1
    assert '"system", "update", label="update-back-on-stable"' in text


def test_back_on_stable_a_downgrade_or_an_offer_fails(monkeypatch):
    new = {"version": "0.9.99rc71"}
    answers = {
        "choose-stable": {"channel": "stable", "statement": "It stays on 0.9.99rc71."},
        "preview-back-on-stable": {"plan": {"target": None, "core": "up to date"}},
        "update-back-on-stable": {"before": "0.9.99rc71", "after": "0.9.99rc71"},
    }
    monkeypatch.setattr(channels.HARNESS, "hz", lambda _case, *_words, label: answers[label])
    assert channels.back_to_stable(SimpleNamespace(), new)["version"] == "0.9.99rc71"
    answers["update-back-on-stable"] = {"before": "0.9.99rc71", "after": "0.9.98"}
    with pytest.raises(channels.HARNESS.StepFailed, match=r"went from 0.9.99rc71 to 0.9.98"):
        channels.back_to_stable(SimpleNamespace(), new)
    answers["preview-back-on-stable"] = {"plan": {"target": "0.9.98"}}
    with pytest.raises(channels.HARNESS.StepFailed, match=r"would go to 0.9.98"):
        channels.back_to_stable(SimpleNamespace(), new)


def test_an_unfinished_installation_fails(tmp_path):
    case = SimpleNamespace(root=tmp_path)
    (tmp_path / "state_dir/daemon").mkdir(parents=True)
    assert channels.nothing_unfinished(case) == {"unfinished": []}
    (tmp_path / "state_dir" / channels.UNFINISHED[0]).symlink_to("nowhere")
    with pytest.raises(channels.HARNESS.StepFailed, match="unfinished installation"):
        channels.nothing_unfinished(case)


def test_the_summary_names_every_step_and_survives_a_missing_result(tmp_path):
    assert "No result was written" in channels.summary(tmp_path / "missing.json")
    path = tmp_path / "channels.json"
    path.write_text(json.dumps({"verdict": "CHANNELS_NOT_PROVEN", "steps": {"B4": {"status": "FAIL", "why": "a|b"}}}))
    text = channels.summary(path)
    assert "| B4 | FAIL | a b |" in text
    assert "| C2 | NOT_RUN |" in text


def test_the_workflow_follows_every_release_and_its_failure_is_red():
    workflow = yaml.safe_load((ROOT / ".github/workflows/channel-proof.yml").read_text(encoding="utf-8"))
    events = workflow.get("on", workflow.get(True))
    tail = yaml.safe_load((ROOT / ".github/workflows/release-tail.yml").read_text(encoding="utf-8"))
    assert events["workflow_run"] == {"workflows": [tail["name"]], "types": ["completed"]}
    assert workflow["permissions"] == {}
    job = workflow["jobs"]["change"]
    assert job["permissions"] == {"contents": "read"}
    assert "conclusion == 'success'" in job["if"]
    assert '["previous", "stable"]' in job["strategy"]["matrix"]["start"]
    assert not any("continue-on-error" in step for step in job["steps"])
    assert "secrets." not in json.dumps(workflow)


def test_a_start_moves_to_a_fresh_machine_once_and_never_again():
    jobs = yaml.safe_load((ROOT / ".github/workflows/channel-proof.yml").read_text(encoding="utf-8"))["jobs"]
    first, fresh = jobs["change"], jobs["fresh-machine"]
    steps = {step.get("name", step.get("run")): step for step in first["steps"]}
    prove = "Choose Dev and let hz update itself"
    assert "--release-quota-host" in steps["Check this address's GitHub limit for requests without a login"]["run"]
    assert steps[prove]["if"] == "steps.host.outputs.second_host != 'true'"
    assert steps[prove]["run"].endswith("--fresh-machine")
    hand = steps["Hand this start to a fresh machine"]
    # No status function: a red step before it keeps the start here, and red.
    assert hand["if"] == (
        f"steps.host.outputs.second_host == 'true' || hashFiles('{channels.HARNESS.HANDED_ON.as_posix()}') != ''"
    )
    assert first["outputs"] == {f"start_{n}": f"${{{{ steps.hand.outputs.start_{n} }}}}" for n in (0, 1)}
    assert fresh["needs"] == "change"
    assert all(f"needs.change.outputs.start_{n}" in fresh["if"] for n in (0, 1))
    assert fresh["permissions"] == {"contents": "read"}
    again = {step.get("name", step.get("run")): step for step in fresh["steps"]}
    assert steps[prove]["run"] == again[prove]["run"] + " --fresh-machine"
    assert steps[prove]["env"] == again[prove]["env"]
    assert "if" not in again[prove]
    assert not any("continue-on-error" in step for step in fresh["steps"])
    names = [
        step["with"]["name"] for job in (first, fresh) for step in job["steps"] if "upload" in step.get("uses", "")
    ]
    assert len(set(names)) == len(names) == 4


def test_the_handed_over_start_is_a_json_string(tmp_path):
    jobs = yaml.safe_load((ROOT / ".github/workflows/channel-proof.yml").read_text(encoding="utf-8"))["jobs"]
    run = next(step["run"] for step in jobs["change"]["steps"] if step.get("id") == "hand")
    output = tmp_path / "output"
    env = {"INDEX": "1", "START": "stable", "GITHUB_OUTPUT": str(output)}
    subprocess.run(["bash", "-e", "-c", run], env=env, check=True, timeout=scaled(30))
    assert output.read_text() == 'start_1="stable"\n'
