"""The full-candidate inventory follows ci.yml: a new job or a moved consumer pin fails here, not at a release cut.

0.9.99rc1 cut 3 was refused as "missing, extra or short-matrix candidate jobs": ci.yml had gained the Browser
image job (#1294) and the consumer pin had moved to a plugins commit with the sm plugin (#1311); expected_jobs had
neither.
"""

import importlib.util
import sys
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("release_candidate_inventory", ROOT / "scripts/release_candidate.py")
assert SPEC is not None
assert SPEC.loader is not None
candidate = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = candidate
SPEC.loader.exec_module(candidate)
JOBS = yaml.safe_load((ROOT / candidate.WORKFLOW).read_text(encoding="utf-8"))["jobs"]


def accounted(event: str) -> set[str]:
    """Every job name a full candidate may show: the inventory, the non-blocking jobs and the quarantine lane."""
    quarantine = {
        candidate.QUARANTINE_IDLE,
        candidate.QUARANTINE_PLAN,
        candidate.QUARANTINE_REGISTRY,
        *candidate.QUARANTINE_RUNS,
    }
    return set(candidate.expected_jobs(event)) | set(candidate.NONBLOCKING_JOBS) | quarantine


def test_every_literal_ci_job_name_is_in_the_candidate_inventory():
    """A job with a fixed name runs or skips in every full candidate, so expected_jobs must name it."""
    literal = {job.get("name", key) for key, job in JOBS.items() if "${{" not in job.get("name", key)}
    for event in ("pull_request", "workflow_dispatch"):
        assert literal - accounted(event) == set(), f"{event}: ci.yml jobs missing from expected_jobs"
    assert candidate.expected_jobs("pull_request")["Browser image"] == "success"


def test_the_consumer_matrix_pin_is_the_one_consumers_was_checked_against():
    """The Consumer matrix is the plugins plan at ci.yml's pinned checkout: moving the pin must update CONSUMERS too."""
    steps = JOBS["consumer-check"]["steps"]
    refs = [
        step["with"]["ref"] for step in steps if step.get("with", {}).get("repository", "").endswith("/heinzel-plugins")
    ]
    assert refs == [candidate.CONSUMERS_PLUGINS_REF], (
        "consumer pin moved: check CONSUMERS against that commit's make plan"
    )
    names = {f"Consumer (heinzel-{name})" for name in candidate.CONSUMERS}
    assert len(names) == len(candidate.CONSUMERS) == 13
    assert "Consumer (heinzel-sm)" in names
    for event in ("pull_request", "workflow_dispatch"):
        assert {name for name in candidate.expected_jobs(event) if name.startswith("Consumer (")} == names
