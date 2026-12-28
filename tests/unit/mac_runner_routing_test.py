"""Every macOS job routes to the VM runners only on trusted events; fork pull requests stay hosted."""

import json
import re
from pathlib import Path

import pytest
import yaml

from tests._mac_runner import (
    FAST_OR_HOSTED,
    HOSTED_OR_SELF_HOSTED,
    RELEASE,
    RELEASE_HOSTED_OR_SELF_HOSTED,
    TRUSTED,
    TRUSTED_FAST,
    release_first,
    selected,
)

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO / ".github" / "workflows"
SELF_HOSTED = ["self-hosted", "heinzel-mac"]  # release jobs: the hosts allowed to run them
CI_SELF_HOSTED = ["self-hosted", "heinzel-mac-ci"]  # CI jobs: every host
FAST_SELF_HOSTED = [*CI_SELF_HOSTED, "heinzel-mac-fast"]  # long end-to-end jobs: the fast hosts only
FAST_JOBS = {("ci.yml", "macos-web"), ("ci.yml", "macos-supervised")}
SAME = "helmut-hoffer-von-ankershoffen/heinzel"
OWNER = "helmut-hoffer-von-ankershoffen"


def _runs_on() -> list[tuple[str, str, object]]:
    found = []
    for path in sorted(WORKFLOWS.glob("*.yml")):
        jobs = yaml.safe_load(path.read_text(encoding="utf-8")).get("jobs") or {}
        found += [(path.name, name, job["runs-on"]) for name, job in jobs.items() if "runs-on" in job]
    return found


def evaluate(expression: str, **case: str):
    """Evaluate one runs-on expression the way Actions does: && and || return operands, '' is falsy."""
    body = expression.removeprefix("${{ ").removesuffix(" }}")
    event = case.get("event", "pull_request")
    os = case.get("os", "macos-latest")
    names = {
        "vars.SELF_HOSTED_MAC": case.get("gate", "on"),
        "github.event_name": event,
        "github.event.pull_request.head.repo.full_name": case.get("head", SAME) if event == "pull_request" else "",
        "vars.MAC_FAST_LABEL": case.get("fast", "on"),
        "vars.MAC_ORDER_LABELS": case.get("order", ""),
        "github.head_ref": case.get("branch", "feat/x") if event == "pull_request" else "",
        "github.repository": case.get("repo", SAME),
        "github.ref": case.get("ref", "refs/heads/main"),
        "github.repository_owner": OWNER,
        "github.triggering_actor": case.get("actor", OWNER),
        "matrix.os": os,
        "inputs.os": os,
    }
    for name in sorted(names, key=len, reverse=True):
        body = body.replace(name, repr(names[name]))
    body = re.sub(r"!(?!=)", " not ", body.replace("&&", " and ").replace("||", " or "))
    functions = {
        "fromJSON": json.loads,
        "startsWith": str.startswith,
        "format": lambda text, *a: text.replace("{0}", *a),
    }
    return eval(body, {"__builtins__": {}, **functions})  # noqa: S307 - test-only


RELEASE_SECRETS = ("publish.yml", "release-ios.yml")  # signing and publishing: main or a release tag only
RELEASE_PROOF = ("acceptance.yml", "shard")  # a release's proof: no secret, but served before main's CI jobs


def test_no_macos_job_names_a_hosted_or_self_hosted_label_outside_the_routing():
    for workflow, job, runs_on in _runs_on():
        if workflow == "ci.yml" and job in {"admission", "changes"}:
            # "macos" selects the dispatch lane. Both possible runners must stay on hosted Linux.
            assert runs_on == (
                "${{ (github.event_name == 'push' || (github.event_name == 'workflow_dispatch' && "
                "inputs.lane == 'macos')) && 'ubuntu-24.04-arm' || 'ubuntu-24.04' }}"
            ), (workflow, job)
            continue
        text = json.dumps(runs_on)
        if "macos" not in text and "matrix.os" not in text and "inputs.os" not in text:
            continue
        if workflow in RELEASE_SECRETS:
            assert runs_on == RELEASE_HOSTED_OR_SELF_HOSTED, (workflow, job)
            continue
        if (workflow, job) == RELEASE_PROOF:
            assert runs_on == release_first("matrix.os")
            continue
        allowed = (HOSTED_OR_SELF_HOSTED, selected("matrix.os"), selected("inputs.os"), FAST_OR_HOSTED)
        assert runs_on in allowed, (workflow, job)


def test_every_known_macos_job_without_release_secrets_is_routed():
    routed = {(w, j) for w, j, r in _runs_on() if isinstance(r, str) and (TRUSTED in r or TRUSTED_FAST in r)}
    assert len(routed) == 20
    assert {("ci.yml", "macos-tests"), ("ci.yml", "macos-smoke"), ("dev-build.yml", "notifier")} <= routed
    assert {("ci.yml", "macos-web"), ("ci.yml", "macos-supervised"), ("ci.yml", "macos-apps")} <= routed
    assert {("ci.yml", "macos-units"), ("ci.yml", "macos-units-second")} <= routed
    assert {("acceptance.yml", "shard"), ("focused-job.yml", "focused"), ("stable-update.yml", "prove")} <= routed


def test_jobs_with_signing_or_publishing_secrets_use_only_the_release_routing():
    """Owner rule 2026-12-10: signing, notarization and TestFlight run on the VMs too, only on main or a release tag."""
    release = {(w, j) for w, j, r in _runs_on() if isinstance(r, str) and RELEASE in r} - {RELEASE_PROOF}
    assert {w for w, _ in release} == set(RELEASE_SECRETS)
    assert len(release) == 4
    assert {("publish.yml", "swift-developer-id"), ("release-ios.yml", "testflight")} <= release
    for path in sorted(WORKFLOWS.glob("*.yml")):
        for name, job in (yaml.safe_load(path.read_text(encoding="utf-8")).get("jobs") or {}).items():
            if TRUSTED in str(job.get("runs-on", "")):  # the pull-request routing never holds a secret
                secrets = set(re.findall(r"secrets\.(\w+)", json.dumps(job))) - {"GITHUB_TOKEN"}
                assert (secrets, job.get("environment")) == (set(), None), (path.name, name)


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ({"event": "push"}, SELF_HOSTED),  # release-tag.yml on main calls publish.yml
        ({"event": "push", "ref": "refs/tags/v1.2.3"}, SELF_HOSTED),
        ({"event": "workflow_dispatch", "actor": OWNER}, SELF_HOSTED),
        (
            {"event": "workflow_dispatch", "actor": "github-actions[bot]"},
            SELF_HOSTED,
        ),  # this repository's own workflows
        ({"event": "workflow_dispatch", "actor": "a-collaborator"}, "macos-latest"),
        ({"event": "push", "ref": "refs/heads/feature"}, "macos-latest"),
        ({"event": "workflow_dispatch", "actor": OWNER, "ref": "refs/heads/feature"}, "macos-latest"),
        ({"event": "pull_request", "head": SAME}, "macos-latest"),
        ({"event": "pull_request", "head": "someone/heinzel"}, "macos-latest"),
        ({"event": "pull_request_target", "head": "someone/heinzel"}, "macos-latest"),
        ({"event": "schedule"}, "macos-latest"),
        ({"event": "push", "repo": "someone/heinzel"}, "macos-latest"),  # a fork's own Actions
        ({"event": "push", "gate": "off"}, "macos-latest"),  # only the owner's manual switch
        ({"event": "push", "gate": ""}, SELF_HOSTED),  # unset: no hosted fallback
    ],
)
def test_release_routing_by_event(case, expected):
    assert evaluate(RELEASE_HOSTED_OR_SELF_HOSTED, **case) == expected


@pytest.mark.parametrize("expression", [HOSTED_OR_SELF_HOSTED, selected("matrix.os")])
@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ({"event": "pull_request", "head": SAME}, CI_SELF_HOSTED),
        ({"event": "pull_request", "head": "someone/heinzel"}, "macos-latest"),  # a fork
        ({"event": "push"}, CI_SELF_HOSTED),
        ({"event": "workflow_dispatch", "actor": OWNER}, CI_SELF_HOSTED),
        ({"event": "workflow_dispatch", "actor": "github-actions[bot]"}, CI_SELF_HOSTED),
        ({"event": "workflow_dispatch", "actor": "a-collaborator"}, "macos-latest"),
        ({"event": "schedule"}, CI_SELF_HOSTED),  # this repository's code on main
        ({"event": "workflow_run"}, CI_SELF_HOSTED),
        ({"event": "pull_request_target", "head": "someone/heinzel"}, "macos-latest"),
        ({"event": "push", "gate": ""}, CI_SELF_HOSTED),  # unset: no hosted fallback, the job waits for a VM
        ({"event": "push", "gate": "on"}, CI_SELF_HOSTED),
        ({"event": "push", "gate": "off"}, "macos-latest"),  # only the owner's manual switch
    ],
)
def test_routing_by_event(expression, case, expected):
    assert evaluate(expression, **case) == expected


@pytest.mark.parametrize(
    ("case", "urgency"),
    [
        ({"event": "push"}, []),  # main names none: a machine started for it can be given nothing less urgent
        ({"event": "workflow_dispatch", "actor": "github-actions[bot]"}, []),  # main's Mac lane
        ({"event": "workflow_run"}, []),
        ({"event": "pull_request", "branch": "release/v1.2.3"}, []),
        ({"event": "pull_request", "branch": "batch/abc-1-2"}, ["heinzel-mac-batch"]),
        ({"event": "pull_request", "branch": "feat/x"}, ["heinzel-mac-pr"]),
        ({"event": "workflow_dispatch", "actor": OWNER, "ref": "refs/heads/feature"}, ["heinzel-mac-pr"]),
        ({"event": "schedule"}, ["heinzel-mac-later"]),
    ],
)
def test_a_job_names_its_urgency_once_the_hosts_know_the_labels(case, urgency):
    """The order of the hosts: a release, main, batches, single pull requests, schedules."""
    assert evaluate(HOSTED_OR_SELF_HOSTED, order="on", **case) == [*CI_SELF_HOSTED, *urgency]
    assert evaluate(FAST_OR_HOSTED, order="on", **case) == [*FAST_SELF_HOSTED, *urgency]
    assert evaluate(FAST_OR_HOSTED, order="on", fast="", **case) == [*CI_SELF_HOSTED, *urgency]
    for off in ("", "off"):  # no host registers the labels yet: a job that asked for one would wait for ever
        assert evaluate(HOSTED_OR_SELF_HOSTED, order=off, **case) == CI_SELF_HOSTED


def test_the_urgency_never_reaches_a_hosted_runner_or_a_release_job():
    assert evaluate(HOSTED_OR_SELF_HOSTED, event="pull_request", head="someone/heinzel", order="on") == "macos-latest"
    assert evaluate(RELEASE_HOSTED_OR_SELF_HOSTED, event="push", order="on") == SELF_HOSTED
    assert evaluate(release_first("matrix.os"), event="workflow_dispatch", order="on") == SELF_HOSTED
    dry_run = evaluate(release_first("matrix.os"), event="pull_request", ref="refs/pull/1/merge", order="on")
    assert dry_run == [*CI_SELF_HOSTED, "heinzel-mac-pr"]


def test_only_the_long_end_to_end_jobs_ask_for_the_fast_hosts():
    """The Air is slower: macos-web and macos-supervised ran near their limit on it while faster VMs idled."""
    fast = {(w, j) for w, j, r in _runs_on() if isinstance(r, str) and TRUSTED_FAST in r}
    assert fast == FAST_JOBS


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ({"event": "pull_request", "head": SAME}, FAST_SELF_HOSTED),
        ({"event": "push"}, FAST_SELF_HOSTED),
        ({"event": "schedule"}, FAST_SELF_HOSTED),
        ({"event": "workflow_dispatch", "actor": "github-actions[bot]"}, FAST_SELF_HOSTED),
        ({"event": "push", "fast": ""}, CI_SELF_HOSTED),  # the switch is unset: every host, as before
        ({"event": "push", "fast": "off"}, CI_SELF_HOSTED),
        ({"event": "pull_request", "head": "someone/heinzel"}, "macos-latest"),  # a fork stays hosted
        ({"event": "workflow_dispatch", "actor": "a-collaborator"}, "macos-latest"),
        ({"event": "push", "gate": "off"}, "macos-latest"),  # the owner's manual switch still wins
    ],
)
def test_fast_routing_by_event(case, expected):
    assert evaluate(FAST_OR_HOSTED, **case) == expected


@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ({"event": "workflow_dispatch", "actor": "github-actions[bot]"}, SELF_HOSTED),  # the tail, started by Publish
        ({"event": "workflow_dispatch", "actor": OWNER}, SELF_HOSTED),  # the tail again, by a person
        ({"event": "workflow_dispatch", "actor": OWNER, "ref": "refs/tags/v1.2.3"}, SELF_HOSTED),  # a final, by sm
        ({"event": "pull_request", "head": SAME, "ref": "refs/pull/1/merge"}, CI_SELF_HOSTED),  # a dry run: a CI job
        ({"event": "workflow_dispatch", "actor": OWNER, "ref": "refs/heads/feature"}, CI_SELF_HOSTED),
        ({"event": "pull_request", "head": "someone/heinzel", "ref": "refs/pull/1/merge"}, "macos-latest"),  # a fork
        ({"event": "workflow_dispatch", "actor": "a-collaborator"}, "macos-latest"),
        ({"event": "workflow_dispatch", "actor": OWNER, "gate": "off"}, "macos-latest"),
        ({"event": "workflow_dispatch", "actor": OWNER, "gate": ""}, SELF_HOSTED),  # unset: wait for a VM
    ],
)
def test_a_releases_mac_shards_are_served_before_mains_ci_jobs(case, expected):
    """The hosts give a freed machine first to a waiting job that asks for heinzel-mac and not for heinzel-mac-ci."""
    ((_, _, shard),) = [found for found in _runs_on() if found[:2] == RELEASE_PROOF]
    assert evaluate(shard, **case) == expected


def test_linux_cells_of_a_routed_matrix_stay_on_their_runner():
    for os in ("ubuntu-24.04", "ubuntu-24.04-arm"):
        assert evaluate(selected("matrix.os"), event="push", os=os) == os
        assert evaluate(release_first("matrix.os"), event="workflow_dispatch", os=os) == os


def test_release_jobs_never_reach_ci_only_hosts():
    """A CI-only host registers heinzel-mac-ci alone, so release jobs require heinzel-mac, never heinzel-mac-ci."""
    assert "heinzel-mac-ci" not in RELEASE
    assert "heinzel-mac-ci" in TRUSTED


def test_plugin_template_routes_macos_to_the_vms_only_in_the_owners_repositories():
    """Owner rule 12-11: the owner's plugins (heinzel-*) use the VM runners; another author's plugin stays hosted."""
    template = (REPO / "template" / ".github" / "workflows" / "ci.yml.jinja").read_text(encoding="utf-8")
    lines = [line for line in template.splitlines() if line.strip().startswith("runs-on:") and "macos" in line]
    assert lines
    for line in lines:
        expression = line.split("runs-on:", 1)[1].split(" # ", 1)[0].strip()
        assert "github.repository_owner == 'helmut-hoffer-von-ankershoffen'" in expression, line
        assert evaluate(expression, event="push") == ["self-hosted", "heinzel-mac-ci"]
        assert evaluate(expression.replace("'helmut-hoffer-von-ankershoffen'", "'someone-else'"), event="push") == (
            "macos-latest"
        )
