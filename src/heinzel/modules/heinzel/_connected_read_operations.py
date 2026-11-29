"""The private connected-read surfaces: one exact read or a set, proposed, reviewed and approved by a person.

`_session_operations` registers them with the rest of the durable-session operations; none of them runs a read.
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._connected_grant_models",
    "heinzel.modules.heinzel._connected_grants",
    "heinzel.modules.heinzel._connected_read_set_approvals",
    "heinzel.modules.heinzel._connected_read_set_reviews",
    "heinzel.modules.heinzel._connected_read_sets",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._session_operations",
    "heinzel.modules.heinzel._source_set_suggestions",
]

from typing import Annotated

from pydantic import Field, JsonValue

from heinzel import Module
from heinzel.kernel._approval import ApprovalConfirmation
from heinzel.modules.heinzel._connected_grant_models import (
    ConnectedGrant,
    ConnectedGrantProposal,
    ConnectedReadOption,
    ConnectedReadState,
    RollingConnectedGrantProposal,
    RollingWindowPolicy,
)
from heinzel.modules.heinzel._connected_grants import ConnectedReadGrants
from heinzel.modules.heinzel._connected_read_set_approvals import ConnectedReadSetApprovals
from heinzel.modules.heinzel._connected_read_set_reviews import ConnectedReadSetReviews, ReadSetReview
from heinzel.modules.heinzel._connected_read_sets import ConnectedReadSets, ReadSetProposal, ReadSetSelection
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_operations import Identity, Request
from heinzel.modules.heinzel._source_set_suggestions import SourceSetSuggestion, latest_source_set_suggestion


def register_connected_read_operations(module: Module) -> None:
    """Register private review surfaces; human confirmation alone can consume an issued proof."""

    @module.operation(private=True, heads={"web", "api-private"}, audience="everyday")
    def connected_read_options(service: ConnectedReadGrants, session_id: Identity) -> list[ConnectedReadOption]:
        """List selected read methods without opening a provider."""
        return service.options(session_id)

    @module.operation(private=True, heads={"web", "api-private"}, audience="everyday")
    def connected_read_state(service: ConnectedReadGrants, session_id: Identity) -> ConnectedReadState:
        """Inspect the latest recorded connected-read state for this session."""
        return service.state(session_id)

    @module.operation(private=True, read_only=False, heads={"web", "api-private"}, audience="everyday")
    def propose_connected_read(  # noqa: PLR0913, PLR0917 - exact review parameters
        service: ConnectedReadGrants,
        session_id: Identity,
        request_id: Request,
        capability: Annotated[str, Field(description="The selected read capability.")],
        method: Annotated[str, Field(description="The exact read method to review.")],
        fixed_arguments: Annotated[dict[str, JsonValue], Field(description="Exact fixed read arguments for review.")],
    ) -> ConnectedGrantProposal:
        """Observe and propose exact connected-read terms; this grants no access."""
        return service.propose(session_id, request_id, capability, method, fixed_arguments)

    @module.operation(private=True, read_only=False, heads={"web", "api-private"}, audience="everyday")
    def prepare_suggested_source(
        service: ConnectedReadGrants,
        session_id: Identity,
        request_id: Request,
        suggestion_request: Annotated[str, Field(description="Exact host-derived suggestion request.")],
        suggestion_revision: Annotated[int, Field(ge=1, description="Exact current suggestion revision.")],
    ) -> ConnectedGrantProposal:
        """Prepare the current exact suggestion for separate human approval without executing the read."""
        return service.propose_suggestion(session_id, request_id, suggestion_request, suggestion_revision)

    @module.operation(private=True, read_only=False, heads={"web", "api-private"}, audience="everyday")
    def propose_rolling_connected_read(  # noqa: PLR0913, PLR0917 - exact explicit reviewed terms
        service: ConnectedReadGrants,
        session_id: Identity,
        request_id: Request,
        capability: Annotated[str, Field(description="Selected read capability.")],
        method: Annotated[str, Field(description="Selected read method.")],
        fixed_arguments: Annotated[
            dict[str, JsonValue], Field(description="Fixed arguments excluding the rolling window.")
        ],
        window_policy: RollingWindowPolicy,
    ) -> RollingConnectedGrantProposal:
        """Propose explicit bounded rolling read terms; this grants no access."""
        return service.propose_rolling(session_id, request_id, capability, method, fixed_arguments, window_policy)

    @module.operation(private=True, heads={"web", "api-private"}, audience="everyday")
    def connected_read_review(
        service: ConnectedReadGrants, session_id: Identity, request_id: Request
    ) -> ConnectedGrant:
        """Inspect current exact connected-read proposal; this does not approve it."""
        return service.review(session_id, request_id)

    @module.operation(private=True, read_only=False, heads={"web", "api-private"}, audience="everyday", agents="never")
    def revoke_connected_read(service: ConnectedReadGrants, session_id: Identity, request_id: Request) -> bool:
        """Revoke this exact connected-read grant before future tool calls."""
        service.revoke(session_id, request_id)
        return True

    @module.operation(private=True, read_only=False, heads={"web", "api-private"}, audience="everyday", agents="never")
    def approve_connected_read(  # noqa: PLR0913, PLR0917 - exact human confirmation
        service: ConnectedReadGrants,
        confirmation: ApprovalConfirmation,
        session_id: Identity,
        request_id: Request,
        review: Annotated[
            dict[str, JsonValue], Field(description="The exact reviewed provider, source, account and read terms.")
        ],
        approval_proof: Annotated[str, Field(description="In-process proof from the human confirmation boundary.")],
    ) -> ConnectedGrant:
        """Record only a human-confirmed exact connected-read grant; does not execute it."""
        return service.approve(session_id, request_id, review, approval_proof, confirmation)


def register_connected_read_set_operations(module: Module) -> None:
    """Register owner-private set preparation and exact human confirmation, not execution."""

    @module.operation(private=True, heads={"web", "api-private"}, audience="everyday")
    def connected_read_set_context(service: ConnectedReadSets, session_id: Identity) -> dict[str, str]:
        """Bind local review recovery state to the authenticated owner and session."""
        service.latest(session_id)
        return {"session_id": session_id, "owner": service.owner}

    @module.operation(private=True, heads={"web", "api-private"}, audience="everyday")
    def latest_source_set_suggestion_view(service: SessionCrud, session_id: Identity) -> SourceSetSuggestion | None:
        """Inspect the latest inert suggested sources; no provider was contacted or approved."""
        return latest_source_set_suggestion(service, session_id)

    @module.operation(private=True, heads={"web", "api-private"}, audience="everyday")
    def connected_read_set_proposal(service: ConnectedReadSets, session_id: Identity) -> ReadSetProposal | None:
        """Inspect the latest private read-set proposal; this is not an approval."""
        return service.latest(session_id)

    @module.operation(private=True, read_only=False, heads={"web", "api-private"}, audience="everyday")
    def propose_connected_read_set(
        service: ConnectedReadSets,
        grants: ConnectedReadGrants,
        session_id: Identity,
        request_id: Request,
        selections: Annotated[tuple[ReadSetSelection, ...], Field(min_length=1, max_length=4)],
    ) -> ReadSetProposal:
        """Observe the selected fixed reads and propose them together without granting access."""
        return service.propose_selected(grants, session_id, request_id, selections)

    @module.operation(private=True, read_only=False, heads={"web", "api-private"}, audience="everyday")
    def prepare_connected_read_set_review(
        service: ConnectedReadSetReviews,
        session_id: Identity,
        request_id: Request,
        proposal_request: Request,
        proposal_revision: Annotated[int, Field(ge=1, strict=True)],
    ) -> ReadSetReview:
        """Re-observe the exact current set; this does not issue or consume approval."""
        return service.prepare(session_id, request_id, proposal_request, proposal_revision)

    @module.operation(private=True, heads={"web", "api-private"}, audience="everyday")
    def connected_read_set_review(
        service: ConnectedReadSetReviews, session_id: Identity, request_id: Request
    ) -> ReadSetReview:
        """Inspect the latest exact set review after fresh source and account checks."""
        return service.current(session_id, request_id)

    @module.operation(private=True, heads={"web", "api-private"}, audience="everyday")
    def connected_read_set_approval(service: ConnectedReadSetApprovals, session_id: Identity) -> ReadSetReview:
        """Inspect the latest valid, unrevoked whole-set approval without executing a read."""
        return service.approved(session_id)

    @module.operation(private=True, read_only=False, heads={"web", "api-private"}, audience="everyday", agents="never")
    def approve_connected_read_set(  # noqa: PLR0913, PLR0917 - exact human confirmation
        service: ConnectedReadSetApprovals,
        confirmation: ApprovalConfirmation,
        session_id: Identity,
        request_id: Request,
        review: dict[str, JsonValue],
        approval_proof: str,
    ) -> ReadSetReview:
        """Record an exact trusted human-confirmed read-set approval; do not execute a read."""
        return service.approve(session_id, request_id, review, approval_proof, confirmation)

    @module.operation(private=True, read_only=False, heads={"web", "api-private"}, audience="everyday", agents="never")
    def revoke_connected_read_set(
        service: ConnectedReadSetApprovals, session_id: Identity, request_id: Request
    ) -> bool:
        """Revoke the complete exact set before any later reads."""
        service.revoke(session_id, request_id)
        return True
