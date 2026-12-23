"""Once uv has replaced the files nothing leaves the rest undone: services restart, and the proof is made up for later.

The Pro, 23 Dec 00:25: `hz system update` ended with exit 1 after uv, "Installation changed during inspection (snapshot
mismatch)", and web server, daemon and Mac app stayed on the old version over replaced files.
"""

import json
from datetime import UTC, datetime, timedelta

import pytest

from heinzel import HeinzelError
from heinzel.kernel import HeadRefresh
from heinzel.modules.system._render import render_update
from heinzel.modules.system._startup_adoption import Adoption
from heinzel.modules.system.updater import _update_core
from heinzel.modules.system.updater._adapter_state import FileInstallationState
from heinzel.modules.system.updater._left_proof import LeftProof, left_proof, write_left_proof
from heinzel.modules.system.updater._update import UpdateService
from heinzel.services.install._unsettled import UNPROVEN, UnsettledError
from tests.unit.runtime.updater.system_update_test import (
    REPO,
    FakeMutationLifecycle,
    FakeReleases,
    FakeUv,
    _isolate_desktop_installation,  # noqa: F401 - the same tool and home as those tests have
    installation,
    isolated_python,  # noqa: F401 - as above
    plugin_refresh,
)

pytestmark = pytest.mark.unit
NOW = datetime(2026, 12, 23, 0, 25, tzinfo=UTC)
SAME = "a" * 64
MISMATCH = "Installation changed during inspection (snapshot mismatch)."


class Web:
    def __init__(self):
        self.asked = []

    def refresh(self, target):
        self.asked.append(target)
        return HeadRefresh(head="web", status="verified", version=target, detail="It restarted into it.")


def world(tmp_path, *, recorded=True, unsettled=lambda _number, _uv: True, checks=None):
    """hz 0.2.0 that updates to 0.4.0; `unsettled` says for each comparison whether something writes meanwhile."""
    uv, events, asked = FakeUv("0.2.0"), [], []
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv)

    def fingerprint():
        asked.append(len(uv.commands))
        if uv.commands and unsettled(len(asked), uv):
            raise UnsettledError(MISMATCH)
        return SAME

    def verify(_requirements, *, settled=True, **_expected):
        if settled:
            fingerprint()
        if checks is not None:
            raise HeinzelError(checks)
        events.append("checked")
        return {"heinzel": "0.4.0", **uv.plugins}

    target.startup_fingerprint = fingerprint
    target.startup_state_matches = target.repaired_startup_state_matches = lambda: recorded
    target.record_startup_state = lambda *, expected: events.append(f"recorded {expected[0]}")
    target.drop_startup_pending = lambda: events.append("dropped")
    target.verify_installed_requirements = verify
    lifecycle, web = FakeMutationLifecycle(events, checkpoint_matched=recorded), Web()
    state = tmp_path / "state"
    state.mkdir()
    service = UpdateService(
        target, FakeReleases("0.4.0"), lifecycle=lifecycle, web=web, state=FileInstallationState(state)
    )
    return service, lifecycle, web, events, state


def test_an_update_whose_files_never_hold_still_restarts_everything_and_says_so(tmp_path):
    service, lifecycle, web, events, state = world(tmp_path)
    result = service.update(current="0.2.0")
    assert (result.updated, result.after) == (True, "0.4.0")
    assert events.count("checked") == 1  # versions and sources are checked all the same
    assert not lifecycle.pending  # nothing holds the services
    assert "unproven" in events
    assert not any(event.startswith("recorded") for event in events)  # and nothing takes it for proven
    assert web.asked == ["0.4.0"]
    assert (
        "The update is installed, but hz could not compare its files yet, because something kept writing there. Its "
        "background service does that within an hour of running; `hz system doctor fix` does it now." in result.message
    )
    assert left_proof(state) == LeftProof("0.4.0")


@pytest.mark.parametrize("recorded", [True, False])
def test_the_terminal_says_that_the_proof_is_missing_and_who_makes_up_for_it(tmp_path, recorded):
    service, *_ = world(tmp_path, recorded=recorded)
    shown = str(render_update(service.update(current="0.2.0")))
    later = "; the background service does it within an hour" if recorded else ""
    row = f" ! {'File check':<27}still missing, something kept writing there{later}"
    assert row in shown.splitlines()
    assert "Finished with warnings: the lines marked ! or ✗ say what finishes the job." in shown


def test_the_terminal_says_nothing_of_a_proof_that_is_there(tmp_path):
    service, *_ = world(tmp_path, unsettled=lambda *_: False)
    assert "File check" not in str(render_update(service.update(current="0.2.0")))


@pytest.mark.parametrize("disturbed", range(2, 9))
def test_a_disturbance_at_any_comparison_after_uv_leaves_nothing_undone(tmp_path, disturbed):
    service, lifecycle, web, _, _ = world(tmp_path, unsettled=lambda number, _uv: number == disturbed)
    result = service.update(current="0.2.0")
    assert (result.updated, web.asked, lifecycle.pending) == (True, ["0.4.0"], False)


@pytest.mark.parametrize("error", [HeinzelError("the record could not be written"), OSError(28, "No space left")])
def test_whatever_fails_when_it_is_recorded_leaves_nothing_undone(tmp_path, monkeypatch, error):
    service, lifecycle, web, events, state = world(tmp_path, unsettled=lambda *_: False)

    def fails(**_expected):
        raise error

    monkeypatch.setattr(service._installation, "record_startup_state", fails)
    result = service.update(current="0.2.0")
    assert (result.updated, web.asked, lifecycle.pending) == (True, ["0.4.0"], False)
    assert "dropped" in events  # the record's own marker would hold the services as well
    assert left_proof(state) is not None


def test_a_wrong_version_is_no_matter_of_waiting_and_starts_nothing(tmp_path):
    service, lifecycle, web, _, _ = world(tmp_path, checks="heinzel 0.3.0 is not the selected version")
    with pytest.raises(HeinzelError, match="not the selected version"):
        service.update(current="0.2.0")
    assert lifecycle.pending
    assert web.asked == []


def test_a_tool_that_never_had_a_record_owes_none(tmp_path):
    service, _, web, _, state = world(tmp_path, recorded=False)
    result = service.update(current="0.2.0")
    assert web.asked == ["0.4.0"]
    assert left_proof(state) is None
    assert "could not compare its files yet" in result.message
    assert "background service" not in result.message


def test_no_daemon_restarts_nothing_then_either(tmp_path):
    service, lifecycle, web, _, _ = world(tmp_path)
    result = service.update(current="0.2.0", daemon=False)
    assert (result.updated, web.asked, lifecycle.pending) == (True, [], False)


def test_an_update_of_plugins_alone_leaves_nothing_undone_either(tmp_path):
    events = []
    target = plugin_refresh(tmp_path, events, newer="1.2.0")
    plain = target.verify_installed_requirements
    uv = target._runner

    def fingerprint():
        if uv.commands:
            raise UnsettledError(MISMATCH)
        return SAME

    target.startup_fingerprint = fingerprint
    target.verify_installed_requirements = lambda requirements, *, settled=True, **expected: (
        fingerprint() if settled else plain(requirements, **expected)
    )
    lifecycle, web = FakeMutationLifecycle(events, checkpoint_matched=False), Web()
    result = UpdateService(target, FakeReleases("0.4.0"), lifecycle=lifecycle, web=web).update(current="0.4.0")
    assert (result.updated, web.asked, lifecycle.pending) == (True, ["0.4.0"], False)


# What is owed is made up for ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("proven", [True, False])
def test_what_is_owed_is_made_up_for_or_tried_again_in_an_hour(tmp_path, monkeypatch, proven):
    service, _, _, _, state = world(tmp_path)
    service.update(current="0.2.0")
    holds = [False]
    service._installation.startup_state_matches = lambda: holds[0]

    def adopt(_installation, folder, _data):
        assert folder == state
        holds[0] = proven
        return Adoption(adopted=proven, reason="")

    monkeypatch.setattr("heinzel.modules.system._startup_adoption.adopt", adopt)
    assert service.prove_left(NOW) is proven
    if proven:
        assert left_proof(state) is None
        assert service.prove_left(NOW) is None  # asked for once
        return
    assert left_proof(state) == LeftProof("0.4.0", 1, NOW + timedelta(hours=1))
    assert service.prove_left(NOW + timedelta(minutes=59)) is None
    for hours in range(1, 40):  # every hour until it holds
        assert service.prove_left(NOW + hours * timedelta(hours=1)) is False
    assert left_proof(state) == LeftProof("0.4.0", 40, NOW + timedelta(hours=40))


def test_an_update_that_was_proven_owes_nothing_any_more(tmp_path):
    service, _, _, _, state = world(tmp_path, unsettled=lambda *_: False)
    write_left_proof(state, LeftProof("0.3.0"))
    service.update(current="0.2.0")
    assert left_proof(state) is None


@pytest.mark.parametrize("settled", [True, False])
def test_a_second_change_forgets_no_proof_it_did_not_bring(tmp_path, settled):
    """The record is still the one from before the first update: nothing the second one compares it with."""
    service, _, web, events, state = world(tmp_path, recorded=False, unsettled=lambda *_: not settled)
    write_left_proof(state, LeftProof("0.3.0", 2, NOW))
    result = service.update(current="0.2.0")
    assert (result.updated, web.asked) == (True, ["0.4.0"])
    assert not any(event.startswith("recorded") for event in events)
    assert left_proof(state) == (LeftProof("0.3.0", 2, NOW) if settled else LeftProof("0.4.0"))
    assert ("background service does that" in result.message) is not settled


@pytest.mark.parametrize("text", ["", "[]", "{", '{"due": "soon"}', '{"tries": "many"}'])
def test_an_unreadable_note_is_tried_and_written_afresh(tmp_path, text):
    (tmp_path / UNPROVEN).write_text(text)
    assert left_proof(tmp_path).open(NOW)
    write_left_proof(tmp_path, left_proof(tmp_path).later(NOW))
    assert json.loads((tmp_path / UNPROVEN).read_text())["tries"] == 1


def test_a_note_from_a_clock_that_was_ahead_holds_nothing():
    assert LeftProof("0.4.0", 1, NOW + timedelta(days=400)).open(NOW)
    assert not LeftProof("0.4.0", 1, NOW + timedelta(hours=1)).open(NOW)
    assert _update_core.LeftProof is LeftProof
