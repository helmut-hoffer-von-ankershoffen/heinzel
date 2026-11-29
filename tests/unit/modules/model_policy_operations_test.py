"""Model policy proposals remain inert and require the trusted exact confirmation boundary."""

from datetime import timedelta

import pytest

from heinzel import CallIdentity, CurrentUser, HeinzelError, Principal
from heinzel.kernel._approval import ApprovalConfirmation
from heinzel.modules.ai.access._configured import ConfiguredApiBinding
from heinzel.modules.ai.access._models import AccessSettings
from heinzel.modules.heinzel._model_grants import ModelGrant, ModelGrants
from heinzel.modules.heinzel._model_policy_operations import ModelPolicyService
from heinzel.modules.heinzel._priced_model import CHECKED, FRESH_UNTIL, MODEL
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import SessionCosts
from heinzel.modules.heinzel._session_repository import PersonalSessionRepository
from tests.unit.modules.configured_api_binding_test import service as fake_access

pytestmark = pytest.mark.unit


def test_exact_owner_confirmation_and_stale_replay(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test-binding-key")
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        crud = SessionCrud(
            PersonalSessionRepository(current), lambda: SessionCosts(session_max_usd=2, message_max_usd=1)
        )
        session = crud.new_chat("create").session_id
        grant = ModelGrant(
            request_id="policy",
            revision=1,
            access="pydantic-ai",
            model=MODEL,
            requests=1,
            total_tokens=100,
            output_tokens=10,
            timeout_seconds=10,
            message_cap_usd="1",
            session_cap_usd="2",
            owner_cap_usd="3",
        )
        payload = grant.model_dump(mode="json", exclude={"binding"})
        binding = ConfiguredApiBinding(current, fake_access(["pydantic-ai"], [AccessSettings(model=MODEL)]))
        service = ModelPolicyService(crud, binding, now=lambda: CHECKED)
        confirmation = ApprovalConfirmation()
        with pytest.raises(HeinzelError):
            service.propose(session, "subscription", payload)
        with pytest.raises(HeinzelError, match="catalog review"):
            service.propose(session, "api-priced", {**payload, "allowed_tools": {"plugin:read": "a" * 64}})
        review = service.propose(session, "api-priced", payload).proposal
        assert {key: review[key] for key in payload} == payload
        assert service.propose(session, "api-priced", payload).status == "proposed"
        with pytest.raises(HeinzelError):
            service.propose(session, "api-priced", {**payload, "binding": review["binding"]})
        monkeypatch.setenv("OPENAI_API_KEY", "rotated-key")
        with pytest.raises(HeinzelError):
            service.review(session, "policy")
        monkeypatch.setenv("OPENAI_API_KEY", "test-binding-key")
        with pytest.raises(HeinzelError):
            ModelGrants(crud).approved(session)
        proof = ModelGrants(crud).issue(session, "policy", "trusted-test-confirmation")
        with pytest.raises(HeinzelError):
            service.confirm(confirmation, session, "policy", review, proof)
        with (
            confirmation.using(
                "heinzel",
                "approve-model-grant",
                {"session_id": session, "request_id": "other", "review": review, "approval_proof": proof},
            ),
            pytest.raises(HeinzelError),
        ):
            service.confirm(confirmation, session, "policy", review, proof)
        args = {"session_id": session, "request_id": "policy", "review": review, "approval_proof": proof}
        with confirmation.using("heinzel", "approve-model-grant", args):
            assert service.confirm(confirmation, session, "policy", review, proof).status == "approved"
            with pytest.raises(HeinzelError):
                service.confirm(confirmation, session, "policy", review, proof)
        assert ModelGrants(crud).approved(session) == ModelGrant.model_validate(review)
        with pytest.raises(HeinzelError):
            service.review(session, "policy")
        stranger = CallIdentity(
            Principal("u-" + "a" * 32), "api-bearer", "other", "private", frozenset({"private:read"})
        )
        with current.using(stranger), pytest.raises(HeinzelError):
            service.review(session, "policy")


def test_a_stale_price_table_still_reviews_and_says_prices_as_of(tmp_path, monkeypatch):
    """After the review window an installed release keeps priced proposals and names the price date (el89)."""
    monkeypatch.setenv("OPENAI_API_KEY", "test-binding-key")
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        crud = SessionCrud(
            PersonalSessionRepository(current), lambda: SessionCosts(session_max_usd=2, message_max_usd=1)
        )
        session = crud.new_chat("create").session_id
        payload = ModelGrant(
            request_id="policy",
            revision=1,
            access="pydantic-ai",
            model=MODEL,
            requests=1,
            total_tokens=100,
            output_tokens=10,
            timeout_seconds=10,
            message_cap_usd="1",
            session_cap_usd="2",
            owner_cap_usd="3",
        ).model_dump(mode="json", exclude={"binding"})
        binding = ConfiguredApiBinding(current, fake_access(["pydantic-ai"], [AccessSettings(model=MODEL)]))
        fresh = ModelPolicyService(crud, binding, now=lambda: CHECKED).propose(session, "api-priced", payload)
        assert fresh.price_note is None
        stale = ModelPolicyService(crud, binding, now=lambda: FRESH_UNTIL + timedelta(days=90))
        assert stale.review(session, "policy").price_note == f"Prices as of {CHECKED:%Y-%m-%d}"
        assert stale.propose(session, "api-priced", payload).price_note == f"Prices as of {CHECKED:%Y-%m-%d}"
