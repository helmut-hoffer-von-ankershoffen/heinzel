"""The builds of the channel Dev: when main's head is built, under which version, and that only builds are deleted."""

import importlib.util
import json
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import yaml

from heinzel.testing import scaled

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


dev = _load("dev_build")
pypi_release = _load("pypi_release")
NOW = datetime(2026, 12, 30, 12, tzinfo=UTC)
HEAD, LAST = "a" * 40, "b" * 40


def build(number, *, hours, version="0.9.101", accepted=False, **changes):
    row = {
        "id": number,
        "tag_name": f"v{version}.dev{number}",
        "draft": False,
        "prerelease": True,
        "published_at": (NOW - timedelta(hours=hours)).isoformat(),
        "assets": [{"name": "acceptance.json"}] if accepted else [],
    }
    return row | changes


# ------------------------------------------------------------------------------------------------ plan
@pytest.mark.parametrize(
    ("paths", "expected"),
    [
        (["docs/guides/install.md"], False),
        (["tests/unit/x_test.py", ".github/workflows/ci.yml", ".claude/skills/a/SKILL.md"], False),
        (["README.md", "AGENTS.md", "mkdocs.yml"], False),
        ([], False),
        (["src/heinzel/__init__.py"], True),
        (["web/src/App.tsx"], True),
        (["docs/a.md", "uv.lock"], True),
        (["something-new/file"], True),
        (["src/heinzel/CHANGELOG.md"], True),
    ],
)
def test_only_known_non_shipping_paths_skip_a_build(paths, expected):
    assert dev.releasable(paths) is expected


class Checkout:
    """main's head with its tags; a test changes what differs."""

    def __init__(self):
        self.last, self.changed, self.count, self.why_not = LAST, "src/heinzel/x.py", 1234, ""
        self.tags, self.branches = "v0.9.99\nv0.9.99rc28\nv0.9.101.dev1200", "v0.9.100"

    def git(self, *arguments):
        if arguments[0] == "rev-parse":
            return HEAD if arguments[1] == "HEAD" else self.last
        return {
            "diff": self.changed,
            "tag": self.tags,
            "for-each-ref": self.branches,
            "rev-list": str(self.count),
        }[arguments[0]]

    def plan(self, found=None, *, channels="edge, dev", at_once=False):
        found = [build(1200, hours=2)] if found is None else found
        return dev.plan(channels, found, NOW, at_once=at_once, run=self.git, why_not=lambda _: self.why_not)


def test_mains_tested_head_is_built_under_the_next_number_after_every_candidate():
    assert Checkout().plan() == {"commit": HEAD, "version": "0.9.101.dev1234"}
    assert Checkout().plan([]) == {"commit": HEAD, "version": "0.9.101.dev1234"}  # the first one ever


def changed(**fields):
    checkout = Checkout()
    for name, value in fields.items():
        setattr(checkout, name, value)
    return checkout


@pytest.mark.parametrize(
    ("checkout", "given", "why"),
    [
        (Checkout(), {"channels": ""}, "does not name dev"),
        (Checkout(), {"channels": "edge beta devel"}, "does not name dev"),  # the exact word
        (Checkout(), {"found": [build(1200, hours=0.9)]}, "is 54 min old; one build an hour"),
        (changed(last=HEAD), {}, "nothing that ships changed since v0.9.101.dev1200"),
        (changed(changed="docs/a.md\ntests/unit/x_test.py"), {}, "nothing that ships changed"),
        (changed(why_not="main is known red"), {}, "main is known red"),
        (changed(count=1200), {}, "0.9.101.dev1200 is not above v0.9.101.dev1200"),
    ],
)
def test_nothing_is_built_and_the_reason_is_said(checkout, given, why):
    result = checkout.plan(**given)
    assert list(result) == ["nothing"]
    assert why in result["nothing"]


def test_a_person_may_skip_the_hour_and_nothing_else():
    recent = [build(1200, hours=0.1)]
    assert Checkout().plan(recent, at_once=True)["version"] == "0.9.101.dev1234"
    assert "main is known red" in changed(why_not="main is known red").plan(recent, at_once=True)["nothing"]
    assert "nothing that ships" in changed(last=HEAD).plan(recent, at_once=True)["nothing"]
    assert "does not name dev" in Checkout().plan(recent, at_once=True, channels="edge")["nothing"]


def test_the_head_is_built_only_by_the_base_rule_of_a_candidate(monkeypatch):
    rules = dev.script("release_base")
    answers = iter([rules.Commit(HEAD, "t"), rules.Commit(LAST, "t"), rules.BaseError("main is known red")])

    def decide(_read, _download, head, contains):
        assert (head, contains) == (HEAD, None)
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(rules, "decide", decide)
    assert dev.tested(HEAD) == ""
    assert "is not tested yet; the newest tested one is bbbbbbbbb" in dev.tested(HEAD)
    assert dev.tested(HEAD) == "main is known red"


def test_the_list_of_builds_is_read_to_its_end_or_not_at_all():
    page = [build(number, hours=1) for number in range(1, 101)]
    pages = {1: page, 2: [build(101, hours=1), {"tag_name": "v0.9.100"}, build(102, hours=1, draft=True)]}
    found = dev.builds(lambda path: pages[int(path.rpartition("=")[2])])
    assert [row["id"] for row in found] == list(range(101, 0, -1))
    for broken in (lambda _: page, lambda _: None):
        with pytest.raises(dev.BuildError, match="cannot be read to its end"):
            dev.builds(broken)


# ------------------------------------------------------------------------------------------------ stamp
def test_the_stamp_changes_the_core_version_in_both_files_and_takes_only_a_build(tmp_path):
    for name in ("pyproject.toml", "uv.lock"):
        (tmp_path / name).write_text('name = "other"\nversion = "1"\n\nname = "heinzel"\nversion = "0.9.99rc28"\n')
    dev.stamp("0.9.101.dev3", tmp_path)
    for name in ("pyproject.toml", "uv.lock"):
        assert (tmp_path / name).read_text().endswith('name = "heinzel"\nversion = "0.9.101.dev3"\n')
        assert '"other"\nversion = "1"' in (tmp_path / name).read_text()
    for version in ("0.9.101", "0.9.101rc1", "0.9.101.dev0", "0.9.101.dev3 "):
        with pytest.raises(dev.BuildError, match="no build tag"):
            dev.stamp(version, tmp_path)


# ------------------------------------------------------------------------------------------------ tidy
def test_the_newest_ten_the_young_and_the_newest_accepted_build_stay():
    found = [build(number, hours=24 * (31 - number), accepted=number in {5, 9}) for number in range(30, 0, -1)]
    gone = [row["id"] for row in dev.spare(found, NOW)]
    assert gone == [number for number in range(1, 21) if number != 9]  # 21 to 30 are the newest ten, 9 is accepted
    young = [build(number, hours=1) for number in range(60, 0, -1)]
    assert dev.spare(young, NOW) == []  # more than ten, but none is three days old
    assert dev.spare(found[:10], NOW) == []


class GitHub:
    """Releases by id, and what was deleted."""

    def __init__(self, *rows, latest="v0.9.99"):
        self.rows, self.latest, self.deleted = {row["id"]: row for row in rows}, latest, []

    def read(self, path):
        if path == "releases/latest":
            return {"tag_name": self.latest} if self.latest else None
        return self.rows.get(int(path.rpartition("/")[2]))

    def run(self, argv):
        assert argv[:4] == ["gh", "api", "--method", "DELETE"]
        self.deleted.append(argv[4])


def test_a_build_goes_with_its_release_first_and_its_tag_second():
    github, row = GitHub(build(7, hours=99)), build(7, hours=99)
    dev.delete(github.read, github.run, "o/r", row)
    assert github.deleted == ["repos/o/r/releases/7", "repos/o/r/git/refs/tags/v0.9.101.dev7"]


@pytest.mark.parametrize(
    "tag",
    [
        "v0.9.101",
        "v0.9.99rc28",
        "v0.9.101.dev0",
        "v0.9.101.dev07",
        "edge-v0.9.101.dev7",
        "v0.9.101.dev7-x",
        "v0.9.101.dev7\n",
        "xv0.9.101.dev7",
        "channels",
        "refs/tags/v0.9.101.dev7",
        "",
    ],
)
def test_nothing_that_is_not_exactly_a_build_is_ever_deleted(tag):
    row = build(7, hours=99, tag_name=tag)
    github = GitHub(row)
    with pytest.raises(dev.BuildError, match="is no build any more"):
        dev.delete(github.read, github.run, "o/r", row)
    assert dev.builds(lambda _: [row]) == []
    assert github.deleted == []


@pytest.mark.parametrize(
    ("github", "row"),
    [
        (GitHub(build(7, hours=99, prerelease=False)), build(7, hours=99)),  # a full release
        (GitHub(build(7, hours=99), latest="v0.9.101.dev7"), build(7, hours=99)),
        (GitHub(build(7, hours=99), latest=None), build(7, hours=99)),  # Latest cannot be read
        (GitHub(build(7, hours=99, tag_name="v0.9.101")), build(7, hours=99)),  # renamed since the list was read
        (GitHub(), build(7, hours=99)),
    ],
)
def test_a_build_is_read_again_before_it_goes(github, row):
    with pytest.raises(dev.BuildError, match="nothing is deleted"):
        dev.delete(github.read, github.run, "o/r", row)
    assert github.deleted == []


def test_tidy_deletes_only_with_apply(monkeypatch, capsys):
    chain = dev.script("release_chain")
    rows = [build(number, hours=24 * 40 - number) for number in range(12, 0, -1)]
    github = GitHub(*rows)
    monkeypatch.setattr(chain, "get", lambda path: rows if path.startswith("releases?") else github.read(path))
    monkeypatch.setattr(chain, "run", github.run)
    assert dev.main(["tidy"]) == 0
    assert github.deleted == []
    assert capsys.readouterr().out.count("would delete v0.9.101.dev") == 2
    assert dev.main(["tidy", "--apply"]) == 0
    assert [path for path in github.deleted if "/tags/" in path] == [
        "repos/helmut-hoffer-von-ankershoffen/heinzel/git/refs/tags/v0.9.101.dev1",
        "repos/helmut-hoffer-von-ankershoffen/heinzel/git/refs/tags/v0.9.101.dev2",
    ]


# ------------------------------------------------------------------------------------------------ the workflow
def _workflow(name="dev-build.yml") -> dict:
    return yaml.safe_load((ROOT / ".github/workflows" / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize("tag", ["v0.9.10.dev57", "0.9.10.dev57"])
def test_the_pypi_publisher_refuses_every_build(tag):
    with pytest.raises(pypi_release.ReleaseError):
        pypi_release.version_for(tag)


def test_builds_are_dark_until_the_owner_names_dev_and_only_follow_main():
    workflow = _workflow()
    triggers = workflow[True]  # YAML reads the key `on` as true
    assert set(triggers) == {"workflow_run", "schedule", "workflow_dispatch"}
    assert triggers["workflow_run"] == {"workflows": ["CI"], "types": ["completed"], "branches": ["main"]}
    assert triggers["workflow_dispatch"] is None  # no input can select what is built
    condition = workflow["jobs"]["plan"]["if"]
    for required in (
        "contains(vars.RELEASE_CHANNELS, 'dev')",
        "github.ref == 'refs/heads/main'",
        "github.event.workflow_run.conclusion == 'success'",
        "github.event.workflow_run.event == 'push'",
        "github.event.workflow_run.head_repository.full_name == github.repository",
    ):
        assert required in condition
    assert workflow["concurrency"] == {"group": "dev-build", "cancel-in-progress": False}


def test_every_job_after_the_plan_needs_a_planned_version_and_none_takes_another_ref():
    jobs = _workflow()["jobs"]
    assert jobs["notifier"]["if"] == "needs.plan.outputs.version != ''"  # and all others need it, one after the other
    needs = {name: job.get("needs") for name, job in jobs.items() if name != "plan"}
    assert needs == {
        "notifier": "plan",
        "build": ["plan", "notifier"],
        "tag": ["plan", "build"],
        "publish": ["plan", "tag"],
        "accept": ["plan", "publish"],
        "tidy": "publish",
    }
    assert jobs["tidy"]["if"] == "vars.DEV_CLEANUP == 'on'"  # building never switches deleting on
    for job in jobs.values():
        assert "always()" not in str(job.get("if", ""))
        for step in job["steps"]:
            if "actions/checkout" in step.get("uses", ""):
                assert "ref" not in step["with"]


def test_each_right_belongs_to_one_job():
    jobs = _workflow()["jobs"]
    assert {name for name, job in jobs.items() if job["permissions"].get("contents") == "write"} == {"publish", "tidy"}
    assert {name for name, job in jobs.items() if "RELEASE_DEPLOY_KEY" in str(job)} == {"tag"}
    assert {name: job["environment"] for name, job in jobs.items() if "environment" in job} == {"tag": "release"}
    assert jobs["tag"]["runs-on"] == "ubuntu-24.04"  # the key never reaches a self-hosted runner
    assert "checkout" not in str(jobs["publish"])
    text = (ROOT / ".github/workflows/dev-build.yml").read_text(encoding="utf-8")
    assert "--prerelease --latest=false" in text
    assert not re.search(r"gh-action-pypi-publish|pypi\.yml|macos-developer-id|MAC_CERTIFICATE", text)


@pytest.mark.parametrize(
    ("version", "there", "outcome"),
    [
        ("0.9.101.dev31", "", "pushed"),
        ("0.9.101.dev31", HEAD, "there already"),
        ("0.9.101.dev31", LAST, "names another commit"),
        ("0.9.101", "", "refused"),
        ("0.9.101rc1", "", "refused"),
        ("0.9.101.dev31 v0.9.101", "", "refused"),
    ],
)
def test_the_key_pushes_exactly_a_builds_tag(tmp_path, version, there, outcome):
    script = next(step["run"] for step in _workflow()["jobs"]["tag"]["steps"] if "DEPLOY_KEY" in step.get("env", {}))
    answer = f'[ "$1" != ls-remote ] || [ -z "{there}" ] || echo "{there}\tref"'
    (tmp_path / "git").write_text(f'#!/bin/sh\necho "$@" >> "$RUNNER_TEMP/calls"\n{answer}\n')
    (tmp_path / "git").chmod(0o755)
    env = {
        "PATH": f"{tmp_path}:/usr/bin:/bin",
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_SHA": HEAD,
        "GITHUB_REPOSITORY": "o/r",
        "COMMIT": HEAD,
        "VERSION": version,
        "DEPLOY_KEY": "k",
    }
    done = subprocess.run(
        ["bash", "-e", "-o", "pipefail", "-c", script],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(20),
    )
    calls = (tmp_path / "calls").read_text().splitlines() if (tmp_path / "calls").exists() else []
    pushes = [call for call in calls if call.startswith("push")]
    assert pushes == (
        [f"push --quiet git@github.com:o/r.git {HEAD}:refs/tags/v{version}"] if outcome == "pushed" else []
    )
    assert done.returncode == (0 if outcome in {"pushed", "there already"} else 1)
    if outcome != "refused":
        assert outcome == "pushed" or outcome in done.stdout + done.stderr
    assert not (tmp_path / "ssh").exists()  # the key is gone


def test_publish_leaves_builds_alone_and_their_acceptance_names_their_builder():
    assert _workflow("publish.yml")[True]["push"]["tags"] == ["v*", "!v*.dev*"]
    pins = str(_workflow("accept-build.yml")["jobs"]["pins"])
    assert "--signer-workflow" in pins
    assert ".github/workflows/dev-build.yml" in pins


def test_the_plan_command_reads_the_switch_from_the_environment(monkeypatch, capsys):
    monkeypatch.setattr(dev.script("release_chain"), "get", lambda _: [])
    monkeypatch.setenv("RELEASE_CHANNELS", "edge")
    assert dev.main(["plan"]) == 0
    assert json.loads(capsys.readouterr().out) == {"nothing": "RELEASE_CHANNELS does not name dev"}
