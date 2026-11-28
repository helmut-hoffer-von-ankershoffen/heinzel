"""Approval proofs keep their kernel path, record homes and patch seams after moving to services (K4d, ADR 0068).

The journal stays behind the `ApprovalJournalRepository` port: the service never opens storage itself, so the owning
action's writer lock is the only place a proof is consumed.
"""

import contextlib
import pickle
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest

import heinzel.kernel
from heinzel.kernel import _approval as published
from heinzel.services.core import _approval as service
from heinzel.services.core import _identity
from heinzel.spec._session import SessionRead

pytestmark = pytest.mark.unit

MODULE = "heinzel.kernel._approval"
OWNER = "u-" + "3" * 32
PROOF = "p" * 43


def _intent(**changes: object) -> service.ApprovalIntent:
    values: dict[str, object] = {
        "owner": OWNER,
        "audience": "cli",
        "session": "s-1",
        "action": "schedule.enable",
        "resource": "job",
        "arguments_hash": "0" * 64,
        "contract_revision": 0,
        "grant_revision": 0,
        "policy_revision": 0,
    } | changes
    return service.ApprovalIntent.model_validate(values)


def _record(intent: service.ApprovalIntent) -> service.ApprovalRecord:
    now = datetime.now(UTC)
    return service.ApprovalRecord(
        intent=intent,
        proof_hash=service.approval_proof_hash(PROOF),
        nonce="1" * 64,
        provenance="cli",
        decision="approve",
        issued_at=now - timedelta(seconds=1),
        expires_at=now + timedelta(minutes=1),
    )


def test_the_historical_path_is_the_service_module():
    assert published is service
    assert service.Principal is _identity.Principal
    assert heinzel.kernel.HeinzelError is service.HeinzelError


@pytest.mark.parametrize(
    "name",
    [
        "ApprovalIntent",
        "ApprovalRecord",
        "ApprovalEvidence",
        "ApprovalIssuer",
        "ApprovalConfirmation",
        "ApprovalJournalRepository",
        "ApprovalConsumption",
        "consume_approval",
        "verify_approval",
    ],
)
def test_moved_definitions_keep_their_published_module_and_pickle_path(name):
    value = getattr(published, name)
    assert (value.__module__, value.__qualname__) == (MODULE, name)
    reference = f"c{MODULE}\n{name}\np0\n.".encode()
    assert pickle.dumps(value, protocol=0) == reference
    assert pickle.loads(reference) is value  # noqa: S301 - fixed reference in test


def test_a_record_round_trips_through_pickle_and_json():
    record = _record(_intent())
    assert pickle.loads(pickle.dumps(record)) == record  # noqa: S301 - own object
    assert published.ApprovalRecord.model_validate_json(record.model_dump_json()) == record


def test_a_proof_verifies_only_for_its_exact_intent_and_owner():
    intent = _intent()
    record = _record(intent)
    now = datetime.now(UTC)
    principal = _identity.Principal(OWNER)
    evidence = published.verify_approval(PROOF, record, intent, principal, now, revoked=False)
    assert evidence is not None
    assert evidence.intent == intent
    assert published.verify_approval(PROOF, record, _intent(grant_revision=1), principal, now, revoked=False) is None
    assert published.verify_approval(PROOF, record, intent, principal, now, revoked=True) is None
    assert published.verify_approval("q" * 43, record, intent, principal, now, revoked=False) is None
    other = _identity.Principal("u-" + "4" * 32)
    assert published.verify_approval(PROOF, record, intent, other, now, revoked=False) is None


class _EmptyJournal:
    principal_id = OWNER

    @contextlib.contextmanager
    def control_writer(self, _session_id: str) -> Iterator[object]:
        yield object()

    def control_read(self, _session_id: str) -> SessionRead:
        return SessionRead()


def test_a_patched_proof_hash_at_the_historical_path_reaches_consumption(monkeypatch):
    seen: list[str] = []
    monkeypatch.setattr(published, "approval_proof_hash", lambda proof: seen.append(proof) or "f" * 64)
    with pytest.raises(heinzel.kernel.HeinzelError, match="invalid or unavailable"):
        service.consume_approval(
            _EmptyJournal(),  # type: ignore[arg-type]
            "s-1",
            PROOF,
            _intent(),
            lambda _events: _intent(),
            lambda: datetime.now(UTC),
        )
    assert seen == [PROOF]


def test_a_malformed_proof_is_refused_before_the_journal_is_opened():
    class Unopened(_EmptyJournal):
        def control_writer(self, _session_id: str) -> Iterator[object]:  # type: ignore[override]
            pytest.fail("A malformed proof must not lock the journal")

    with pytest.raises(heinzel.kernel.HeinzelError, match="invalid or unavailable"):
        service.consume_approval(
            Unopened(),  # type: ignore[arg-type]
            "s-1",
            "short",
            _intent(),
            lambda _events: _intent(),
            lambda: datetime.now(UTC),
        )
