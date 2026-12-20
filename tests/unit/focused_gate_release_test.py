"""The merge gate admits a focused release candidate only as an rc of the release bump on a fully tested base."""

from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit
BASE, HEAD = "a" * 40, "b" * 40


@pytest.fixture
def gate(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from scripts import focused_gate

    return focused_gate


def _plan(gate, focused=True, version="0.9.34rc1"):
    from scripts import release_candidate

    full = tuple(sorted(release_candidate.expected_jobs("pull_request").items()))
    jobs = tuple(sorted(release_candidate.focused_jobs("pull_request").items())) if focused else ()
    return gate.CandidatePlan(version, full, focused_jobs=jobs)


def _run(gate, monkeypatch, inventory, *, base_ok=True, plan=None):
    """Judge a run whose jobs are `inventory`; returns the notes, the checked jobs and the bases read."""
    jobs = [
        {"id": n, "name": name, "conclusion": state} for n, (name, state) in enumerate(sorted(inventory.items()), 1)
    ]
    checked, bases = [], []

    def base(_get, _download, parent):
        bases.append(parent)
        if not base_ok:
            message = f"the base {parent[:9]} of a focused candidate has no passed main push run and macOS lane"
            raise gate.CandidateError(message)

    monkeypatch.setattr(gate, "jobs_for", lambda _gate, _source: jobs)
    monkeypatch.setattr(gate, "_check", lambda _gate, _source, job: checked.append(job["name"]))
    monkeypatch.setattr(gate, "focused_base", base)
    source = SimpleNamespace(run={"id": 7}, source=SimpleNamespace(base=BASE, head=HEAD))
    github = SimpleNamespace(github=lambda path: {})
    notes = gate.focused_candidate(github, source, plan or _plan(gate), lambda path: b"")
    return notes, checked, bases


def test_a_focused_rc_run_on_a_fully_tested_base_passes_without_a_coverage_job(gate, monkeypatch):
    from scripts import release_candidate

    inventory = release_candidate.focused_jobs("pull_request")
    notes, checked, bases = _run(gate, monkeypatch, inventory)
    assert notes
    assert "0.9.34rc1" in notes[0]
    assert set(checked) == {name for name, state in inventory.items() if state == "success"}
    assert bases == [BASE]


def test_a_focused_rc_run_on_an_untested_or_red_base_is_refused(gate, monkeypatch):
    from scripts import release_candidate

    with pytest.raises(gate.CandidateError, match="base"):
        _run(gate, monkeypatch, release_candidate.focused_jobs("pull_request"), base_ok=False)


def test_a_full_run_is_judged_by_the_coverage_path_as_before(gate, monkeypatch):
    from scripts import release_candidate

    notes, checked, bases = _run(gate, monkeypatch, release_candidate.expected_jobs("pull_request"))
    assert (notes, checked, bases) == (None, [], [])


def test_a_final_or_any_other_diff_has_no_focused_inventory_to_match(gate, monkeypatch):
    """The plan names no focused inventory for a final or a wider diff: the focused run falls to the coverage path,
    which demands the Coverage job a focused run lacks."""
    from scripts import release_candidate

    plan = _plan(gate, focused=False, version="0.9.34")
    notes, _, bases = _run(gate, monkeypatch, release_candidate.focused_jobs("pull_request"), plan=plan)
    assert (notes, bases) == (None, [])


def test_a_focused_rc_job_that_did_not_meet_its_conclusion_is_refused(gate, monkeypatch):
    from scripts import release_candidate

    inventory = release_candidate.focused_jobs("pull_request") | {"Build": "skipped"}
    with pytest.raises(gate.CandidateError, match="focused candidate job"):
        _run(gate, monkeypatch, inventory)
