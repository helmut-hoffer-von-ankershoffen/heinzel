"""Every macOS job routes to the Mini Pro VM runner only on trusted events; fork pull requests stay hosted."""

import json
import re
from pathlib import Path

import pytest
import yaml

from tests._mac_runner import HOSTED_OR_SELF_HOSTED, TRUSTED, selected

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
WORKFLOWS = REPO / ".github" / "workflows"
SELF_HOSTED = ["self-hosted", "heinzel-mac"]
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
        "github.repository": SAME,
        "github.repository_owner": OWNER,
        "github.triggering_actor": case.get("actor", OWNER),
        "matrix.os": os,
        "inputs.os": os,
    }
    body = re.sub(r"fromJSON\('([^']*)'\)", lambda m: repr(json.loads(m.group(1))), body)
    for name in sorted(names, key=len, reverse=True):
        body = body.replace(name, repr(names[name]))
    return eval(body.replace("&&", " and ").replace("||", " or "), {"__builtins__": {}})  # noqa: S307 - test-only


RELEASE_SECRETS = ("publish.yml", "release-ios.yml")  # signing and publishing: hosted only


def test_no_macos_job_names_a_hosted_or_self_hosted_label_outside_the_routing():
    for workflow, job, runs_on in _runs_on():
        text = json.dumps(runs_on)
        if "macos" not in text and "matrix.os" not in text and "inputs.os" not in text:
            continue
        if workflow in RELEASE_SECRETS:
            assert runs_on == "macos-latest", (workflow, job)
            continue
        assert runs_on in (HOSTED_OR_SELF_HOSTED, selected("matrix.os"), selected("inputs.os")), (workflow, job)


def test_every_known_macos_job_without_release_secrets_is_routed():
    routed = {(w, j) for w, j, r in _runs_on() if isinstance(r, str) and TRUSTED in r}
    assert len(routed) == 15
    assert {("ci.yml", "macos-specific"), ("ci.yml", "macos-smoke"), ("edge.yml", "notifier")} <= routed
    assert {("acceptance.yml", "shard"), ("focused-job.yml", "focused")} <= routed


def test_jobs_with_signing_or_publishing_secrets_stay_hosted():
    """Owner decision 2026-12-09: Developer ID signing, notarization, TestFlight and PyPI publish keep macos-latest."""
    for workflow, job, runs_on in _runs_on():
        if workflow in RELEASE_SECRETS:
            assert "heinzel-mac" not in json.dumps(runs_on), (workflow, job)
    for path in sorted(WORKFLOWS.glob("*.yml")):
        for name, job in (yaml.safe_load(path.read_text(encoding="utf-8")).get("jobs") or {}).items():
            if TRUSTED in str(job.get("runs-on", "")):
                secrets = set(re.findall(r"secrets\.(\w+)", json.dumps(job))) - {"GITHUB_TOKEN"}
                assert (secrets, job.get("environment")) == (set(), None), (path.name, name)


@pytest.mark.parametrize("expression", [HOSTED_OR_SELF_HOSTED, selected("matrix.os")])
@pytest.mark.parametrize(
    ("case", "expected"),
    [
        ({"event": "pull_request", "head": SAME}, SELF_HOSTED),
        ({"event": "pull_request", "head": "someone/heinzel"}, "macos-latest"),  # a fork
        ({"event": "push"}, SELF_HOSTED),
        ({"event": "workflow_dispatch", "actor": OWNER}, SELF_HOSTED),
        ({"event": "workflow_dispatch", "actor": "github-actions[bot]"}, SELF_HOSTED),
        ({"event": "workflow_dispatch", "actor": "a-collaborator"}, "macos-latest"),
        ({"event": "schedule"}, "macos-latest"),
        ({"event": "pull_request_target", "head": "someone/heinzel"}, "macos-latest"),
        ({"event": "push", "gate": ""}, "macos-latest"),  # the variable unset: hosted
        ({"event": "push", "gate": "off"}, "macos-latest"),  # the offline fallback
    ],
)
def test_routing_by_event(expression, case, expected):
    assert evaluate(expression, **case) == expected


def test_linux_cells_of_a_routed_matrix_stay_on_their_runner():
    for os in ("ubuntu-24.04", "ubuntu-24.04-arm"):
        assert evaluate(selected("matrix.os"), event="push", os=os) == os
