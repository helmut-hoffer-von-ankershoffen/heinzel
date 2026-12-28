"""scripts/fetch_history.py: a job gets the history it reads, not every branch, and a dead fetch is tried once more."""

import os
import runpy
import signal
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from heinzel.testing import process_hang, scaled
from tests._git import git, git_environment

pytestmark = pytest.mark.unit

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "fetch_history.py"
REAL_GIT = subprocess.run(["which", "git"], capture_output=True, text=True, check=True, timeout=process_hang())


def commit(folder: Path, name: str) -> str:
    (folder / name).write_text(name, encoding="utf-8")
    git(folder, "add", name)
    git(folder, "commit", "--quiet", "-m", name)
    return git(folder, "rev-parse", "HEAD").stdout.strip()


@pytest.fixture
def job(tmp_path, monkeypatch):
    """GitHub with main, a pull request's head, somebody's branch and a tag; and a job's checkout of one commit."""
    hub = tmp_path / "hub"
    hub.mkdir()
    git(hub, "init", "--quiet", "-b", "main")
    git(hub, "config", "uploadpack.allowAnySHA1InWant", "true")
    base = commit(hub, "one")
    git(hub, "tag", "v1")
    git(hub, "checkout", "--quiet", "-b", "other")
    other = commit(hub, "other")
    git(hub, "checkout", "--quiet", "-b", "change", "main")
    commit(hub, "two")
    head = commit(hub, "three")
    git(hub, "checkout", "--quiet", "main")
    main = commit(hub, "later")
    git(hub, "branch", "--quiet", "-D", "change")  # as a pull request's merge commit: no branch names it
    checkout = tmp_path / "checkout"
    git(tmp_path, "init", "--quiet", str(checkout))
    git(checkout, "remote", "add", "origin", f"file://{hub}")
    git(checkout, "fetch", "--quiet", "--depth=1", "origin", head)
    git(checkout, "checkout", "--quiet", "--detach", head)
    for key in [key for key in os.environ if key.startswith("GIT_")]:
        monkeypatch.delenv(key)
    for key, value in git_environment().items():
        monkeypatch.setenv(key, value)
    monkeypatch.chdir(checkout)
    return SimpleNamespace(checkout=checkout, base=base, other=other, head=head, main=main, bin=tmp_path / "bin")


def run(*arguments: str, limit: float | None = None) -> int:
    script = runpy.run_path(str(SCRIPT))
    if limit is not None:
        script["LIMITS"].update(dict.fromkeys(script["LIMITS"], limit))
    return script["main"](list(arguments))


def known(job, commit: str) -> bool:
    return git(job.checkout, "cat-file", "-e", f"{commit}^{{commit}}", check=False).returncode == 0


def failing_first(job, monkeypatch, *, body: str, times: int = 1) -> Path:
    """A git whose first fetches do `body` instead; it notes each fetch it was asked for."""
    job.bin.mkdir()
    calls = job.bin / "calls"
    calls.write_text("", encoding="utf-8")
    fake = job.bin / "git"
    fake.write_text(
        f'#!/bin/bash\nif [[ " $* " == *" fetch "* ]]; then\n  echo x >> "{calls}"\n'
        f'  if [ "$(wc -l < "{calls}")" -le {times} ]; then {body}; fi\nfi\nexec {REAL_GIT.stdout.strip()} "$@"\n',
        encoding="utf-8",
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{job.bin}{os.pathsep}{os.environ['PATH']}")
    return calls


def test_a_job_gets_the_history_of_main_and_its_head_and_no_other_branch(job, capsys):
    assert not known(job, job.base)
    assert run() == 0
    assert git(job.checkout, "merge-base", "HEAD", "origin/main").stdout.strip() == job.base
    assert git(job.checkout, "rev-list", "--count", "HEAD").stdout.strip() == "3"
    assert git(job.checkout, "rev-parse", "origin/main").stdout.strip() == job.main
    assert not known(job, job.other)
    assert not git(job.checkout, "tag").stdout
    assert "history of main and this commit" in capsys.readouterr().out


def test_tags_come_only_when_asked_for(job):
    assert run("--tags") == 0
    assert git(job.checkout, "tag").stdout.split() == ["v1"]
    assert not known(job, job.other)


def test_the_secret_scan_still_gets_every_branch_and_tag(job):
    assert run("--all") == 0
    assert known(job, job.other)
    assert git(job.checkout, "rev-parse", "origin/other").stdout.strip() == job.other
    assert git(job.checkout, "tag").stdout.split() == ["v1"]


def test_a_second_run_in_a_complete_checkout_is_no_error(job):
    assert run() == 0
    assert run() == 0


def test_a_fetch_without_an_answer_ends_and_is_tried_once_more(job, monkeypatch, capsys):
    pids = job.checkout.parent / "pids"
    calls = failing_first(job, monkeypatch, body=f'sleep 600 & echo "$$ $!" > "{pids}"; wait')
    assert run(limit=scaled(2)) == 0
    assert len(calls.read_text(encoding="utf-8").splitlines()) == 2
    out = capsys.readouterr().out
    assert "::warning title=Fetched once more::" in out
    assert "no end after" in out
    for pid in pids.read_text(encoding="utf-8").split():  # git and what it started: nothing is left to hold a lock
        with pytest.raises(ProcessLookupError):
            os.kill(int(pid), signal.SIGCONT)
    assert known(job, job.base)


def test_a_fetch_that_fails_is_tried_once_more_and_says_why(job, monkeypatch, capsys):
    failing_first(job, monkeypatch, body='echo "fatal: unable to access" >&2; exit 128')
    assert run() == 0
    captured = capsys.readouterr()
    assert "exit 128" in captured.out
    assert known(job, job.base)


def test_there_is_no_third_try_and_the_job_is_red(job, monkeypatch, capsys):
    calls = failing_first(job, monkeypatch, body="exit 128", times=9)
    assert run() == 1
    assert len(calls.read_text(encoding="utf-8").splitlines()) == 2
    assert "::error title=No history::" in capsys.readouterr().out


def test_only_the_secret_scan_and_sonar_fetch_every_branch_on_linux():
    """Whoever reads main or its own commits asks for those; 330 MiB for each of nine jobs was one old branch's."""
    workflow = yaml.safe_load((SCRIPT.parents[1] / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    asks = {}
    for name, job in workflow["jobs"].items():
        for step in job["steps"]:
            if step.get("with", {}).get("fetch-depth") == 0:
                asks[name] = "checkout"
            elif "fetch_history.py" in step.get("run", ""):
                asks[name] = step["run"].partition(".py")[2].strip()
    assert {name for name, how in asks.items() if how in {"checkout", "--all"}} == {
        "secrets",  # gitleaks reads every commit of every branch
        "sonar-scan",  # runs no script of the pull request before the step that holds its token
        *("macos-web", "macos-supervised", "macos-apps"),  # our own Macs
    }
    assert {name for name, how in asks.items() if how in {"", "--tags"}} == {
        *("changes", "commits", "e2e", "template", "local-plugin-plan"),
        *("release-candidate-source", "quarantine", "focused-tests"),
    }
