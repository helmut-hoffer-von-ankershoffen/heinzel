"""Internal connected grants require exact owner, trusted proof and current source."""

import asyncio

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import FunctionModel

from heinzel import (
    CallIdentity,
    Config,
    ConnectedReadLease,
    ConnectedReadMethod,
    ConnectedReadReview,
    ConnectedReadService,
    CurrentUser,
    HeinzelError,
    Kernel,
    Module,
    ModuleRecord,
    Principal,
    Settings,
)
from heinzel.kernel import Origin
from heinzel.kernel._approval import ApprovalConfirmation, arguments_hash
from heinzel.modules.heinzel._capability_review import describe_capability_read
from heinzel.modules.heinzel._connected_grants import ConnectedReadGrants
from heinzel.modules.heinzel._engine import TurnLimits
from heinzel.modules.heinzel._interactive_turn import InteractiveTurn
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import MessageRequest, SessionCosts
from heinzel.modules.heinzel._session_repository import PersonalSessionRepository
from heinzel.testing import scaled

pytestmark = pytest.mark.unit


def _model(expected, summary):
    calls = 0

    def respond(messages, info):
        nonlocal calls
        calls += 1
        if calls == 1:
            return ModelResponse([ToolCallPart("use_tool", {"name": "connected_read", "arguments": {}})])
        assert any(
            isinstance(part, ToolReturnPart) and expected in str(part.content).lower()
            for message in messages
            for part in message.parts
        )
        return ModelResponse([ToolCallPart(info.output_tools[0].name, {"report": summary, "summary": summary})])

    return FunctionModel(respond)


@pytest.fixture
def connected(tmp_path, monkeypatch):
    current = CurrentUser(tmp_path / "identity")
    state = {"account": "account-a", "source": "source-v1", "scopes": ("calendar", "drive"), "reads": 0, "opens": 0}
    holder = {}

    class Lease(ConnectedReadLease):
        def __init__(self, session, operation, fixed):
            self.session, self.operation, self.fixed = session, operation, fixed

        def review(self):
            descriptor = describe_capability_read(holder["kernel"], "calendar", "events")
            return state.get("review_failure", lambda value: value)(
                ConnectedReadReview(
                    owner=current.principal().id,
                    session=self.session,
                    operation=self.operation,
                    schema_sha256=arguments_hash(descriptor.schema),
                    source_revision=state["source"],
                    account_identity=state["account"],
                    provider_scopes=state["scopes"],
                    fixed_arguments={**self.fixed, **({"count": True} if state.get("coerce") else {})},
                    item_identity=state.get("item_identity"),
                )
            )

        def read(self, arguments):
            assert arguments == {}
            if hook := state.get("read_hook"):
                hook()
            state["reads"] += 1
            state["last_fixed"] = self.fixed
            return state.get("result", {"events": ["fictional"]})

        def close(self):
            state.get("close_hook", lambda: None)()

    class Provider(ConnectedReadService):
        def supported_reads(self):
            return state.get("claims", (ConnectedReadMethod(capability="calendar", method="events"),))

        def open_lease(self, session, operation, fixed_arguments):
            state["opens"] += 1
            return Lease(session, operation, dict(fixed_arguments))

    class Calendar:
        def events(self, window):
            return []

        def free_busy(self, people, window):
            return []

    module = Module("fixture", "fixture")
    module.service(Provider)
    module.provides("calendar", modes={"read"}, name="fixture", hosts=["fixture.invalid"])(Calendar)
    origin = Origin(distribution="fixture", version="1", builtin=False)
    record = ModuleRecord(qualname="fixture", module=module, origin=origin)
    kernel = Kernel(Settings(), [record], config=Config(files=(), data={"capabilities": {"calendar": "fixture"}}))
    kernel.bind(CurrentUser, current)
    holder["kernel"] = kernel
    state["config"] = kernel.config
    monkeypatch.setattr(Config, "load", classmethod(lambda _cls, _cwd=None: state["config"]))

    with current.local("cli"):
        crud = SessionCrud(
            PersonalSessionRepository(current), lambda: SessionCosts(session_max_usd=2, message_max_usd=0.2)
        )
        session = crud.new_chat("test").session_id
        grants = ConnectedReadGrants(crud, current, kernel)
        fixed = {"window": {"since": "2026-01-01T00:00:00Z", "until": "2026-01-02T00:00:00Z"}}
        yield current, crud, session, grants, fixed, state


def test_exact_approval_current_source_and_revoke(connected):  # noqa: PLR0915
    current, crud, session, grants, fixed, state = connected
    with pytest.raises(HeinzelError):
        grants.propose(session, "bad", "calendar", "events", {"window": {**fixed["window"], "extra": "ignored"}})
    with pytest.raises(HeinzelError):
        grants.propose(session, "bad", "calendar", "create_event", fixed)
    assert grants.state(session).status == "none"
    assert any(o.capability == "calendar" and o.method == "events" for o in grants.options(session))
    assert state["opens"] == 0
    proposal = grants.propose(session, "req-one", "calendar", "events", fixed)
    assert grants.state(session).status == "proposed"
    with crud.repository.main_writer(session) as writer, pytest.raises(HeinzelError):
        grants.read(session, writer)
    assert state["reads"] == 0
    crud.accept(session, MessageRequest(request_id="before", text="Please read."))
    asyncio.run(
        InteractiveTurn(crud).run(
            session, "before", _model("unavailable", "Not available."), limits=TurnLimits(), connected=grants
        )
    )
    assert state["reads"] == 0
    proof = grants.issue(session, "req-one", "human-confirmation")
    competing = grants.issue(session, "req-one", "human-confirmation")
    confirmation = ApprovalConfirmation()
    review = proposal.model_dump(mode="json")
    args = {"session_id": session, "request_id": "req-one", "review": review, "approval_proof": proof}
    with pytest.raises(HeinzelError):
        grants.approve(session, "req-one", review, proof, confirmation)
    with confirmation.using("heinzel", "approve-connected-read", args):
        assert grants.approve(session, "req-one", review, proof, confirmation) == proposal
        assert grants.approve(session, "req-one", review, proof, confirmation) == proposal
    assert grants.state(session).status == "approved"
    state["claims"] = ()
    assert grants.tool_schema(session) is None
    with crud.repository.main_writer(session) as writer, pytest.raises(HeinzelError):
        grants.read(session, writer)
    assert state["reads"] == 0
    del state["claims"]
    competing_args = {**args, "approval_proof": competing}
    with confirmation.using("heinzel", "approve-connected-read", competing_args), pytest.raises(HeinzelError):
        grants.approve(session, "req-one", review, competing, confirmation)
    crud.accept(session, MessageRequest(request_id="after", text="Read the approved source."))
    result = asyncio.run(
        InteractiveTurn(crud).run(
            session, "after", _model("fictional", "Read the source."), limits=TurnLimits(), connected=grants
        )
    )
    assert result.text == "Read the source."
    assert state["reads"] == 1
    with crud.repository.main_writer(session) as writer:
        assert grants.read(session, writer) == {"events": ["fictional"]}
    assert state["reads"] == 2
    state["result"] = {"bad": float("nan")}
    with crud.repository.main_writer(session) as writer, pytest.raises(HeinzelError):
        grants.read(session, writer)
    del state["result"]
    assert state["reads"] == 3
    state["account"] = "account-b"
    with crud.repository.main_writer(session) as writer, pytest.raises(HeinzelError):
        grants.read(session, writer)
    assert state["reads"] == 3
    state["account"] = "account-a"
    state["scopes"] = ("calendar", "drive", "different")
    with crud.repository.main_writer(session) as writer, pytest.raises(HeinzelError):
        grants.read(session, writer)
    state["scopes"] = ("calendar", "drive")
    state["config"] = Config(files=(), data={"capabilities": {"calendar": "different"}})
    with crud.repository.main_writer(session) as writer, pytest.raises(HeinzelError):
        grants.read(session, writer)
    state["config"] = holder_config = grants.kernel.config
    assert holder_config is grants.kernel.config
    foreign = CallIdentity(Principal("u-" + "b" * 32), "api-bearer", "foreign", "private", frozenset({"private:write"}))
    with current.using(foreign), pytest.raises(HeinzelError):
        grants.issue(session, "req-one", "foreign")
    with current.local("mcp-stdio"), pytest.raises(HeinzelError):
        grants.issue(session, "req-one", "model")
    grants.revoke(session, "req-one")
    assert grants.state(session).status == "revoked"
    with crud.repository.main_writer(session) as writer, pytest.raises(HeinzelError):
        grants.read(session, writer)
    assert state["reads"] == 3


def test_unknown_or_foreign_session_never_opens_provider(connected):
    _current, _crud, _session, grants, fixed, state = connected
    with pytest.raises(HeinzelError):
        grants.propose("hz-01ARZ3NDEKTSV4RRFFQ69G5FAV", "req", "calendar", "events", fixed)
    assert state["opens"] == 0


def test_fixed_argument_comparison_rejects_json_type_coercion(monkeypatch):
    from types import SimpleNamespace

    from heinzel.modules.heinzel import _capability_review as module

    class Protocol:
        def read(self, count: int, flag: bool) -> None:
            pass

    monkeypatch.setattr(
        module, "CAPABILITIES", {"example": SimpleNamespace(methods={"read": "read"}, protocol=Protocol)}
    )
    assert module.validate_capability_read_arguments("example", "read", {"count": 1, "flag": True}) == {
        "count": 1,
        "flag": True,
    }
    for value in ({"count": True, "flag": True}, {"count": 1.0, "flag": True}, {"count": 1, "flag": 1}):
        with pytest.raises(HeinzelError):
            module.validate_capability_read_arguments("example", "read", value)


def test_provider_review_cannot_coerce_fixed_json_types(connected, monkeypatch):
    from heinzel.modules.heinzel import _connected_grants as module

    _current, _crud, session, grants, _fixed, state = connected
    monkeypatch.setattr(module, "validate_capability_read_arguments", lambda _c, _m, fixed: fixed)
    state["coerce"] = True
    with pytest.raises(HeinzelError, match="did not match"):
        grants.propose(session, "req-coercion", "calendar", "events", {"count": 1})
    assert state["reads"] == 0


def test_rolling_window_requires_fresh_review_and_advances_using_host_clock(connected):
    from datetime import UTC, datetime, timedelta

    from heinzel.modules.heinzel._connected_grant_models import RollingWindowPolicy

    _current, crud, session, grants, _fixed, state = connected
    instant = datetime.now(UTC)
    crud.clock = lambda: instant
    policy = RollingWindowPolicy(
        parameter="window", lookback_seconds=60, lookahead_seconds=600, timezone="Europe/Berlin"
    )
    proposal = grants.propose_rolling(session, "rolling", "calendar", "events", {}, policy)
    assert proposal.review.fixed_arguments["window"] == {
        "since": (instant - timedelta(seconds=60)).isoformat().replace("+00:00", "Z"),
        "until": (instant + timedelta(seconds=600)).isoformat().replace("+00:00", "Z"),
    }
    proof = grants.issue(session, "rolling", "human-confirmation")
    review = proposal.model_dump(mode="json")
    confirmation = ApprovalConfirmation()
    args = {"session_id": session, "request_id": "rolling", "review": review, "approval_proof": proof}
    with confirmation.using("heinzel", "approve-connected-read", args):
        grants.approve(session, "rolling", review, proof, confirmation)
    instant += timedelta(minutes=5)
    assert grants.propose_rolling(session, "rolling", "calendar", "events", {}, policy) == proposal
    with crud.repository.main_writer(session) as writer:
        grants.read(session, writer)
    assert state["last_fixed"]["window"] == {
        "since": (instant - timedelta(seconds=60)).isoformat().replace("+00:00", "Z"),
        "until": (instant + timedelta(seconds=600)).isoformat().replace("+00:00", "Z"),
    }
    state["account"] = "changed"
    with crud.repository.main_writer(session) as writer, pytest.raises(HeinzelError):
        grants.read(session, writer)
    assert state["reads"] == 1


def test_rolling_policy_rejects_ambiguous_or_unbounded_terms(connected):
    from pydantic import ValidationError

    from heinzel.modules.heinzel._connected_grant_models import RollingWindowPolicy

    _current, _crud, session, grants, _fixed, state = connected
    for back, ahead, zone in [(0, 0, "UTC"), (1, 31 * 86400, "UTC"), (0, 1, "unknown/zone")]:
        with pytest.raises(ValidationError):
            RollingWindowPolicy(parameter="window", lookback_seconds=back, lookahead_seconds=ahead, timezone=zone)
    policy = RollingWindowPolicy(parameter="not-window", lookback_seconds=0, lookahead_seconds=60, timezone="UTC")
    with pytest.raises(HeinzelError):
        grants.propose_rolling(session, "bad-rolling", "calendar", "events", {}, policy)
    assert state["opens"] == 0


def test_rolling_parameter_requires_one_unambiguous_direct_window(monkeypatch):
    from types import SimpleNamespace

    from pydantic import BaseModel

    from heinzel import Window
    from heinzel.modules.heinzel import _capability_review as module

    class Embedded(BaseModel):
        nested: Window

    class Protocol:
        def model(self, first: Window, extra: Embedded) -> None:
            pass

        def two(self, first: Window, second: Window) -> None:
            pass

        def nested(self, first: Window, others: list[Window]) -> None:
            pass

        def optional(self, maybe: Window | None) -> None:
            pass

    monkeypatch.setattr(
        module,
        "CAPABILITIES",
        {
            "example": SimpleNamespace(
                methods={"two": "read", "nested": "read", "optional": "read", "model": "read"}, protocol=Protocol
            )
        },
    )
    for method in ("two", "nested", "optional", "model"):
        with pytest.raises(HeinzelError):
            module.rolling_window_parameter("example", method)


def test_supported_read_declarations_are_bounded_and_fail_closed(connected):
    _current, _crud, session, grants, fixed, state = connected
    event = ConnectedReadMethod(capability="calendar", method="events")
    options = grants.options(session)
    assert [(item.capability, item.method) for item in options] == [("calendar", "events")]
    with pytest.raises(HeinzelError):
        grants.propose(session, "unsupported", "calendar", "free_busy", {"people": "", **fixed})
    invalid = [
        (),
        [event],
        (event, event),
        (ConnectedReadMethod(capability="calendar", method="create_event"),),
        (ConnectedReadMethod(capability="unknown", method="read"),),
        (ConnectedReadMethod.model_construct(capability="Calendar", method="events"),),
        (event,) * 65,
        ({"capability": "calendar", "method": "events"},),
    ]
    for index, claims in enumerate(invalid):
        state["claims"] = claims
        assert grants.options(session) == []
        with pytest.raises(HeinzelError):
            grants.propose(session, f"bad-claim-{index}", "calendar", "events", fixed)
    assert state["opens"] == 0


def test_provider_without_method_declaration_offers_no_reads(connected, monkeypatch):
    _current, _crud, session, grants, fixed, state = connected
    _record, service = grants.kernel.selected_capability_service(ConnectedReadService, "calendar")
    monkeypatch.setattr(type(service), "supported_reads", ConnectedReadService.supported_reads)
    assert grants.options(session) == []
    with pytest.raises(HeinzelError):
        grants.propose(session, "undeclared", "calendar", "events", fixed)
    assert state["opens"] == 0


def test_private_input_snapshots_compare_only_approved_real_reads_across_restart(connected):
    from heinzel.modules.heinzel._input_receipts import ApprovedInputSnapshots

    current, crud, session, grants, fixed, state = connected
    proposal = grants.propose(session, "snapshot-grant", "calendar", "events", fixed)
    proof = grants.issue(session, proposal.request_id, "human-confirmation")
    confirmation = ApprovalConfirmation()
    review = proposal.model_dump(mode="json")
    args = {"session_id": session, "request_id": proposal.request_id, "review": review, "approval_proof": proof}
    with confirmation.using("heinzel", "approve-connected-read", args):
        grants.approve(session, proposal.request_id, review, proof, confirmation)
    snapshots = ApprovedInputSnapshots(grants, current)
    with crud.repository.main_writer(session) as writer:
        value, first = snapshots.read(session, writer)
        assert value == {"events": ["fictional"]}
        assert first.status == "first"
    restarted = ApprovedInputSnapshots(ConnectedReadGrants(crud, current, grants.kernel), current)
    with crud.repository.main_writer(session) as writer:
        _, unchanged = restarted.read(session, writer)
        assert unchanged.status == "unchanged"
        assert unchanged.sequence > first.sequence
        state["result"] = {"events": ["changed"]}
        _, changed = restarted.read(session, writer)
        assert changed.status == "changed"
        assert changed.sequence > first.sequence
    journal = crud.repository.control_read(session).events
    receipts = [event for event in journal if event.kind == "input-snapshot.observed"]
    assert len(receipts) == 3
    assert "fictional" not in str(receipts)
    assert "changed" not in str(receipts)
    assert "account-a" not in str(receipts)
    grants.revoke(session, proposal.request_id)
    before = state["reads"]
    with crud.repository.main_writer(session) as writer, pytest.raises(HeinzelError):
        restarted.read(session, writer)
    assert state["reads"] == before


def test_input_snapshot_key_loss_and_foreign_context_fail_before_provider_read(connected):
    from heinzel.modules.heinzel._input_receipts import ApprovedInputSnapshots, snapshot_history

    current, crud, session, grants, fixed, state = connected
    proposal = grants.propose(session, "snapshot-grant", "calendar", "events", fixed)
    proof = grants.issue(session, proposal.request_id, "human-confirmation")
    confirmation = ApprovalConfirmation()
    review = proposal.model_dump(mode="json")
    args = {"session_id": session, "request_id": proposal.request_id, "review": review, "approval_proof": proof}
    with confirmation.using("heinzel", "approve-connected-read", args):
        grants.approve(session, proposal.request_id, review, proof, confirmation)
    snapshots = ApprovedInputSnapshots(grants, current)
    with crud.repository.main_writer(session) as writer:
        snapshots.read(session, writer)
        foreign = CallIdentity(
            Principal("u-" + "b" * 32), "api-bearer", "foreign", "private", frozenset({"private:read"})
        )
        before = state["reads"]
        with current.using(foreign), pytest.raises(HeinzelError):
            snapshots.read(session, writer)
        assert state["reads"] == before
        (current.directory / "input-receipt-key-v1").unlink()
        with pytest.raises(HeinzelError, match="history needs repair"):
            snapshot_history(crud, current, session)
        assert not (current.directory / "input-receipt-key-v1").exists()
        with pytest.raises(HeinzelError, match="history needs repair"):
            snapshots.read(session, writer)
        assert state["reads"] == before


def test_input_snapshot_rolling_window_does_not_fake_event_identity(connected):
    from datetime import UTC, datetime, timedelta

    from heinzel.modules.heinzel._connected_grant_models import RollingWindowPolicy
    from heinzel.modules.heinzel._input_receipts import ApprovedInputSnapshots

    current, crud, session, grants, _, state = connected
    instant = datetime.now(UTC)
    crud.clock = lambda: instant
    policy = RollingWindowPolicy(parameter="window", lookback_seconds=60, lookahead_seconds=600, timezone="UTC")
    proposal = grants.propose_rolling(session, "rolling-receipt", "calendar", "events", {}, policy)
    proof = grants.issue(session, proposal.request_id, "human-confirmation")
    confirmation = ApprovalConfirmation()
    review = proposal.model_dump(mode="json")
    args = {"session_id": session, "request_id": proposal.request_id, "review": review, "approval_proof": proof}
    with confirmation.using("heinzel", "approve-connected-read", args):
        grants.approve(session, proposal.request_id, review, proof, confirmation)
    snapshots = ApprovedInputSnapshots(grants, current)
    with crud.repository.main_writer(session) as writer:
        _, first = snapshots.read(session, writer)
        first_window = state["last_fixed"]["window"]
        instant += timedelta(minutes=5)
        _, second = snapshots.read(session, writer)
        assert state["last_fixed"]["window"] != first_window
        assert first.status == "first"
        assert second.status == "unchanged"
        state["account"] = "changed"
        with pytest.raises(HeinzelError):
            snapshots.read(session, writer)
        assert state["reads"] == 2


def test_input_snapshot_rejects_damaged_history_before_provider_call(connected):
    from heinzel.modules.heinzel._input_receipts import ApprovedInputSnapshots

    current, crud, session, grants, fixed, state = connected
    proposal = grants.propose(session, "snapshot-grant", "calendar", "events", fixed)
    proof = grants.issue(session, proposal.request_id, "human-confirmation")
    confirmation = ApprovalConfirmation()
    review = proposal.model_dump(mode="json")
    args = {"session_id": session, "request_id": proposal.request_id, "review": review, "approval_proof": proof}
    with confirmation.using("heinzel", "approve-connected-read", args):
        grants.approve(session, proposal.request_id, review, proof, confirmation)
    snapshots = ApprovedInputSnapshots(grants, current)
    with crud.repository.main_writer(session) as writer:
        snapshots.read(session, writer)
        before = state["reads"]
        with crud.repository.control_writer(session) as control:
            control.append("input-snapshot.observed", data={"version": True})
        with pytest.raises(HeinzelError, match="history needs repair"):
            snapshots.read(session, writer)
        assert state["reads"] == before


def test_input_snapshot_rechecks_approval_under_control_writer(connected, monkeypatch):
    from contextlib import contextmanager

    from heinzel.modules.heinzel._input_receipts import ApprovedInputSnapshots

    current, crud, session, grants, fixed, state = connected
    proposal = grants.propose(session, "snapshot-grant", "calendar", "events", fixed)
    proof = grants.issue(session, proposal.request_id, "human-confirmation")
    confirmation = ApprovalConfirmation()
    review = proposal.model_dump(mode="json")
    args = {"session_id": session, "request_id": proposal.request_id, "review": review, "approval_proof": proof}
    with confirmation.using("heinzel", "approve-connected-read", args):
        grants.approve(session, proposal.request_id, review, proof, confirmation)
    snapshots = ApprovedInputSnapshots(grants, current)
    original = crud.repository.control_writer

    @contextmanager
    def revoked_before_receipt(session_id):
        with original(session_id) as control:
            control.append("connected.revoked", key=proposal.request_id, data={})
            yield control

    with crud.repository.main_writer(session) as writer:
        monkeypatch.setattr(crud.repository, "control_writer", revoked_before_receipt)
        with pytest.raises(HeinzelError):
            snapshots.read(session, writer)
    assert state["reads"] == 1  # The read had already started before the simulated revocation.
    assert not any(e.kind == "input-snapshot.observed" for e in crud.repository.control_read(session).events)


def test_input_snapshot_serializes_inflight_read_and_owner_revoke(connected):
    import threading

    from heinzel.modules.heinzel._input_receipts import ApprovedInputSnapshots

    current, crud, session, grants, fixed, state = connected
    proposal = grants.propose(session, "snapshot-grant", "calendar", "events", fixed)
    proof = grants.issue(session, proposal.request_id, "human-confirmation")
    confirmation = ApprovalConfirmation()
    review = proposal.model_dump(mode="json")
    args = {"session_id": session, "request_id": proposal.request_id, "review": review, "approval_proof": proof}
    with confirmation.using("heinzel", "approve-connected-read", args):
        grants.approve(session, proposal.request_id, review, proof, confirmation)
    outcomes = []

    def revoke():
        with current.local("cli"):
            try:
                grants.revoke(session, proposal.request_id)
            except HeinzelError:
                outcomes.append("busy")

    def while_reading():
        thread = threading.Thread(target=revoke)
        thread.start()
        thread.join(scaled(5))
        assert not thread.is_alive()

    state["read_hook"] = while_reading
    with crud.repository.main_writer(session) as writer:
        _, snapshot = ApprovedInputSnapshots(grants, current).read(session, writer)
        assert snapshot.status == "first"
    assert outcomes == ["busy"]
    grants.revoke(session, proposal.request_id)
    assert grants.state(session).status == "revoked"


def test_input_history_rejects_forged_tool_provenance(connected):
    from heinzel.modules.heinzel._input_receipts import ApprovedInputSnapshots, snapshot_history
    from heinzel.modules.heinzel._interactive_turn import interactive_turn_id

    current, crud, session, grants, fixed, _state = connected
    proposal = grants.propose(session, "snapshot-grant", "calendar", "events", fixed)
    proof = grants.issue(session, proposal.request_id, "human-confirmation")
    confirmation = ApprovalConfirmation()
    review = proposal.model_dump(mode="json")
    args = {"session_id": session, "request_id": proposal.request_id, "review": review, "approval_proof": proof}
    with confirmation.using("heinzel", "approve-connected-read", args):
        grants.approve(session, proposal.request_id, review, proof, confirmation)
    turn = interactive_turn_id("request")
    with crud.repository.main_writer(session) as writer:
        with crud.repository.control_writer(session) as control:
            control.append("interactive.started", turn=turn, data={"message_id": "request"})
            control.append(
                "interactive.tool",
                turn=turn,
                key=f"{turn}-1-requested",
                data={"tool": "connected_read", "status": "requested"},
            )
        ApprovedInputSnapshots(grants, current).read(session, writer, turn=turn, call=1)
        view = snapshot_history(crud, current, session)
        assert [(item.turn_id, item.status) for item in view.items] == [(turn, "first")]
        foreign = CallIdentity(
            Principal("u-" + "b" * 32), "api-bearer", "foreign", "private", frozenset({"private:read"})
        )
        with current.using(foreign), pytest.raises(HeinzelError):
            snapshot_history(crud, current, session)
        receipt = next(
            event for event in crud.repository.control_read(session).events if event.kind == "input-snapshot.observed"
        )
        with crud.repository.control_writer(session) as control:
            control.append("input-snapshot.observed", turn=turn, key=f"{turn}-2-input", data=receipt.data)
        with pytest.raises(HeinzelError, match="matching host read"):
            snapshot_history(crud, current, session)


def test_suggestion_prepare_is_fenced_and_exactly_replayed_before_provider_open(connected, monkeypatch):
    import json

    from heinzel.modules.heinzel._source_suggestions import SourceSuggestionTools

    current, crud, session, grants, fixed, state = connected
    repo = crud.repository
    terms = {"expected_revision": 0, "capability": "calendar", "method": "events", "fixed_arguments": fixed}
    with repo.main_writer(session) as writer:
        tools = SourceSuggestionTools(crud, session, "turn", repo.principal_id, writer, lambda: True)
        first = json.loads(tools.dispatch("source:propose", terms, 1))
    with pytest.raises(HeinzelError):
        grants.propose_suggestion(session, "prepare", first["request_id"], 2)
    assert state["opens"] == 0
    original = grants._observe

    def observe(*args):
        with pytest.raises(HeinzelError), repo.main_writer(session):
            pass
        return original(*args)

    monkeypatch.setattr(grants, "_observe", observe)
    proposal = grants.propose_suggestion(session, "prepare", first["request_id"], 1)
    assert state["opens"] == 1
    assert proposal.review.fixed_arguments == fixed
    assert grants.propose_suggestion(session, "prepare", first["request_id"], 1) == proposal
    assert state["opens"] == 1
    with pytest.raises(HeinzelError):
        grants.propose_suggestion(session, "prepare", "other", 1)
    assert state["opens"] == 1
    with repo.main_writer(session) as writer:
        tools = SourceSuggestionTools(crud, session, "turn-2", repo.principal_id, writer, lambda: True)
        second = json.loads(tools.dispatch("source:propose", {**terms, "expected_revision": 1}, 1))
    with pytest.raises(HeinzelError):
        grants.propose_suggestion(session, "prepare-new", first["request_id"], 1)
    with pytest.raises(HeinzelError):
        grants.propose_suggestion(session, "prepare", second["request_id"], 2)
    stranger = CallIdentity(Principal("u-" + "a" * 32), "api-bearer", "other", "private", frozenset({"private:write"}))
    with current.using(stranger), pytest.raises(HeinzelError):
        grants.propose_suggestion(session, "prepare-new", second["request_id"], 2)
    assert state["opens"] == 1


def test_preparation_fences_concurrent_suggestion_change_until_persisted(connected, monkeypatch):
    import json
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from heinzel.modules.heinzel._source_suggestions import SourceSuggestionTools

    current, crud, session, grants, fixed, state = connected
    repo = crud.repository
    terms = {"expected_revision": 0, "capability": "calendar", "method": "events", "fixed_arguments": fixed}
    with repo.main_writer(session) as writer:
        tool = SourceSuggestionTools(crud, session, "turn", repo.principal_id, writer, lambda: True)
        original = json.loads(tool.dispatch("source:propose", terms, 1))
    entered, release = Event(), Event()
    observe = grants._observe

    def wait_in_provider(*args):
        entered.set()
        assert release.wait(scaled(5))
        return observe(*args)

    monkeypatch.setattr(grants, "_observe", wait_in_provider)

    def prepare():
        with current.local("cli"):
            return grants.propose_suggestion(session, "prep", original["request_id"], 1)

    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(prepare)
        try:
            assert entered.wait(scaled(5))

            def amend():
                with repo.main_writer(session) as writer:
                    newer = SourceSuggestionTools(crud, session, "next", repo.principal_id, writer, lambda: True)
                    newer.dispatch("source:propose", {**terms, "expected_revision": 1}, 1)

            with pytest.raises(HeinzelError):
                amend()
            assert state["opens"] == 0
        finally:
            release.set()
        assert future.result(timeout=scaled(5)).review.fixed_arguments == fixed
    assert state["opens"] == 1
    with repo.main_writer(session) as writer:
        newer = SourceSuggestionTools(crud, session, "next", repo.principal_id, writer, lambda: True)
        newer.dispatch("source:propose", {**terms, "expected_revision": 1}, 1)
    with pytest.raises(HeinzelError):
        grants.propose_suggestion(session, "other-prep", original["request_id"], 1)
    assert state["opens"] == 1


def _assert_later_empty_read_invalidates_reference(context, prepare_turn, runner):
    from heinzel.modules.heinzel._input_receipts import ApprovedInputSnapshots

    current, crud, grants, session, state = context
    with current.local("daemon"), crud.repository.main_writer(session) as writer:
        turn, reference = prepare_turn("later-empty", writer)
        state["result"] = {"events": [{}]}
        with crud.repository.control_writer(session) as control:
            control.append(
                "interactive.tool",
                turn=turn,
                key=f"{turn}-2-requested",
                data={"tool": "connected_read", "status": "requested"},
            )
        with pytest.raises(HeinzelError):
            ApprovedInputSnapshots(grants, current).read(session, writer, turn=turn, call=2)
        with pytest.raises(HeinzelError, match="no usable"):
            runner(turn).send({"item_ref": reference, "title": "Title", "body": "Body"}, writer)
        state["result"] = {"events": []}
        with crud.repository.control_writer(session) as control:
            control.append(
                "interactive.tool",
                turn=turn,
                key=f"{turn}-3-requested",
                data={"tool": "connected_read", "status": "requested"},
            )
        ApprovedInputSnapshots(grants, current).read(session, writer, turn=turn, call=3)
        with pytest.raises(HeinzelError, match="unavailable"):
            runner(turn).send({"item_ref": reference, "title": "Title", "body": "Body"}, writer)


@pytest.mark.parametrize("mode", ["item", "revision"])
@pytest.mark.parametrize("uncertain", [False, True])
def test_current_item_evidence_dedupes_across_turns_and_rejects_forgery(connected, mode, uncertain):
    from heinzel import ConnectedItemIdentity
    from heinzel.modules.heinzel._input_receipts import ApprovedInputSnapshots
    from heinzel.modules.heinzel._interactive_turn import interactive_turn_id
    from heinzel.modules.heinzel._scheduled_notifications import (
        ItemNotificationPolicy,
        ScheduledNotificationPolicy,
        ScheduledNotifications,
    )
    from tests.unit.modules.scheduled_notifications_test import FakeNotifications

    current, crud, session, grants, fixed, state = connected
    state["item_identity"] = ConnectedItemIdentity(collection=("events",), identity_field="id", revision_field="rev")
    state["result"] = {"events": [{"id": "private-item-id", "rev": "v1"}]}
    proposal = grants.propose(session, "item-grant", "calendar", "events", fixed)
    proof = grants.issue(session, proposal.request_id, "human-confirmation")
    confirmation = ApprovalConfirmation()
    review = proposal.model_dump(mode="json")
    args = {"session_id": session, "request_id": proposal.request_id, "review": review, "approval_proof": proof}
    with confirmation.using("heinzel", "approve-connected-read", args):
        grants.approve(session, proposal.request_id, review, proof, confirmation)
    policy = ScheduledNotificationPolicy(
        max_per_24h=10,
        topic_cooldown_seconds=60,
        item_evidence=ItemNotificationPolicy(deduplicate_by=mode),
        disclosure=(
            "Content may appear on this device. Item identities are provider-reported and not completeness guarantees."
        ),
    )
    queue = FakeNotifications(result=not uncertain)

    def prepare_turn(name, writer):
        turn = interactive_turn_id(name)
        with crud.repository.control_writer(session) as control:
            control.append("interactive.started", turn=turn, data={"message_id": name})
            control.append(
                "interactive.tool",
                turn=turn,
                key=f"{turn}-1-requested",
                data={"tool": "connected_read", "status": "requested"},
            )
        _, snapshot = ApprovedInputSnapshots(grants, current).read(session, writer, turn=turn, call=1)
        return turn, snapshot.items[0].reference

    def runner(turn):
        return ScheduledNotifications(
            crud,
            current,
            queue,
            session=session,
            turn=turn,
            contract_sha256="a" * 64,
            schedule_request="schedule",
            schedule_sha256="b" * 64,
            policy=policy,
            verify=lambda: None,
            connected=grants,
        )

    with current.local("daemon"), crud.repository.main_writer(session) as writer:
        turn, ref = prepare_turn("first-item", writer)
        with pytest.raises(HeinzelError):
            runner(turn).send({"item_ref": "f" * 64, "title": "Title", "body": "Body"}, writer)
        assert runner(turn).send({"item_ref": ref, "title": "Title", "body": "Body"}, writer)[0] == (
            "uncertain" if uncertain else "recorded"
        )
    reopened = SessionCrud(PersonalSessionRepository(current), crud.costs)
    crud, grants = reopened, ConnectedReadGrants(reopened, current, grants.kernel)
    state["result"] = {"events": [{"id": "private-item-id", "rev": "v2"}]}
    with current.local("daemon"), crud.repository.main_writer(session) as writer:
        other, ref2 = prepare_turn("second-item", writer)
        with pytest.raises(HeinzelError, match="unavailable"):
            runner(other).send({"item_ref": ref, "title": "Title", "body": "Body"}, writer)
        if mode == "item":
            with pytest.raises(HeinzelError, match="already"):
                runner(other).send({"item_ref": ref2, "title": "Title", "body": "Body"}, writer)
        else:
            assert runner(other).send({"item_ref": ref2, "title": "Title", "body": "Body"}, writer)[0] == (
                "uncertain" if uncertain else "recorded"
            )
    with current.local("daemon"), crud.repository.main_writer(session) as writer:
        third, ref3 = prepare_turn("third-item", writer)
        with pytest.raises(HeinzelError, match="already"):
            runner(third).send({"item_ref": ref3, "title": "Title", "body": "Body"}, writer)
    _assert_later_empty_read_invalidates_reference((current, crud, grants, session, state), prepare_turn, runner)
    assert len(queue.calls) == (1 if mode == "item" else 2)
    assert "private-item-id" not in str([event.data for event in crud.repository.control_read(session).events])


def test_item_references_are_returned_only_after_approved_read(connected):
    from heinzel import ConnectedItemIdentity

    _current, crud, session, grants, fixed, state = connected
    state["item_identity"] = ConnectedItemIdentity(collection=("events",), identity_field="id")
    state["result"] = {"events": [{"id": "private-id"}]}
    proposal = grants.propose(session, "item-output", "calendar", "events", fixed)
    proof = grants.issue(session, proposal.request_id, "human-confirmation")
    confirmation = ApprovalConfirmation()
    review = proposal.model_dump(mode="json")
    args = {"session_id": session, "request_id": proposal.request_id, "review": review, "approval_proof": proof}
    with confirmation.using("heinzel", "approve-connected-read", args):
        grants.approve(session, proposal.request_id, review, proof, confirmation)
    crud.accept(session, MessageRequest(request_id="item-output", text="Inspect the approved source."))
    result = asyncio.run(
        InteractiveTurn(crud).run(
            session, "item-output", _model("observed_items", "Inspected."), limits=TurnLimits(), connected=grants
        )
    )
    assert result.text == "Inspected."
    events = crud.repository.control_read(session).events
    observed = [event for event in events if event.kind == "input-item.observed"]
    assert len(observed) == 1
    assert "private-id" not in str(observed[0].data)


def test_one_scheduled_turn_uses_actual_observed_reference_for_notification(connected):
    import json

    from heinzel import ConnectedItemIdentity
    from heinzel.modules.heinzel._interactive_turn import interactive_turn_id
    from heinzel.modules.heinzel._scheduled_notifications import (
        ItemNotificationPolicy,
        ScheduledNotificationPolicy,
        ScheduledNotifications,
    )
    from tests.unit.modules.scheduled_notifications_test import FakeNotifications

    current, crud, session, grants, fixed, state = connected
    state["item_identity"] = ConnectedItemIdentity(collection=("events",), identity_field="id")
    state["result"] = {"events": [{"id": "private-id"}]}
    proposal = grants.propose(session, "model-item-grant", "calendar", "events", fixed)
    proof = grants.issue(session, proposal.request_id, "human-confirmation")
    confirmation = ApprovalConfirmation()
    review = proposal.model_dump(mode="json")
    args = {"session_id": session, "request_id": proposal.request_id, "review": review, "approval_proof": proof}
    with confirmation.using("heinzel", "approve-connected-read", args):
        grants.approve(session, proposal.request_id, review, proof, confirmation)
    policy = ScheduledNotificationPolicy(
        max_per_24h=2,
        topic_cooldown_seconds=60,
        item_evidence=ItemNotificationPolicy(deduplicate_by="item"),
        disclosure=(
            "Content may appear on this device. Item identities are provider-reported and not completeness guarantees."
        ),
    )
    queue = FakeNotifications()
    count = 0

    def answer(messages, info):
        nonlocal count
        count += 1
        if count == 1:
            return ModelResponse([ToolCallPart("use_tool", {"name": "connected_read", "arguments": {}})])
        if count == 2:
            returned = [
                part.content for message in messages for part in message.parts if isinstance(part, ToolReturnPart)
            ]
            result = next(
                json.loads(content) for content in returned if isinstance(content, str) and "observed_items" in content
            )
            reference = result["observed_items"][0]["reference"]
            return ModelResponse(
                [
                    ToolCallPart(
                        "use_tool",
                        {
                            "name": "notification:send",
                            "arguments": {"item_ref": reference, "title": "Title", "body": "Body"},
                        },
                    )
                ]
            )
        return ModelResponse([ToolCallPart(info.output_tools[0].name, {"report": "Done", "summary": "Done"})])

    request = "scheduled-item-test"
    with current.local("daemon"):
        crud.accept(session, MessageRequest(request_id=request, text="Inspect and notify if needed."))
        notice = ScheduledNotifications(
            crud,
            current,
            queue,
            session=session,
            turn=interactive_turn_id(request),
            contract_sha256="a" * 64,
            schedule_request="schedule",
            schedule_sha256="b" * 64,
            policy=policy,
            verify=lambda: None,
            connected=grants,
        )
        response = asyncio.run(
            InteractiveTurn(crud).run(
                session,
                request,
                FunctionModel(answer),
                limits=TurnLimits(),
                connected=grants,
                scheduled_notifications=notice,
            )
        )
    assert response.text == "Done"
    assert len(queue.calls) == 1
    assert state["reads"] == 1


def test_changed_provider_item_identity_refuses_approved_read(connected):
    from heinzel import ConnectedItemIdentity

    _current, crud, session, grants, fixed, state = connected
    state["item_identity"] = ConnectedItemIdentity(collection=("events",), identity_field="id")
    proposal = grants.propose(session, "item-change", "calendar", "events", fixed)
    proof = grants.issue(session, proposal.request_id, "human-confirmation")
    confirmation = ApprovalConfirmation()
    review = proposal.model_dump(mode="json")
    args = {"session_id": session, "request_id": proposal.request_id, "review": review, "approval_proof": proof}
    with confirmation.using("heinzel", "approve-connected-read", args):
        grants.approve(session, proposal.request_id, review, proof, confirmation)
    state["item_identity"] = ConnectedItemIdentity(collection=("events",), identity_field="other")
    with crud.repository.main_writer(session) as writer, pytest.raises(HeinzelError):
        grants.read(session, writer)
    assert state["reads"] == 0


@pytest.mark.parametrize("change", ["account", "source", "config", "disconnect", "grant", "account-on-close"])
def test_inflight_account_rotation_never_returns_or_records_snapshot(connected, change):
    from heinzel.modules.heinzel._input_receipts import ApprovedInputSnapshots

    current, crud, session, grants, fixed, state = connected
    proposal = grants.propose(session, "snapshot-rotation", "calendar", "events", fixed)
    proof = grants.issue(session, proposal.request_id, "human-confirmation")
    confirmation = ApprovalConfirmation()
    review = proposal.model_dump(mode="json")
    args = {"session_id": session, "request_id": proposal.request_id, "review": review, "approval_proof": proof}
    with confirmation.using("heinzel", "approve-connected-read", args):
        grants.approve(session, proposal.request_id, review, proof, confirmation)

    def mutate():
        if change == "account":
            state["account"] = "account-b"
        elif change == "source":
            state["source"] = "source-v2"
        elif change == "config":
            state["config"] = Config(files=(), data={"capabilities": {"calendar": "another"}})
        elif change == "disconnect":
            state["claims"] = ()
        elif change == "grant":
            with crud.repository.control_writer(session) as control:
                control.append("connected.revoked", key=proposal.request_id, data={})
        else:
            state["close_hook"] = lambda: state.update(account="account-b")

    state["read_hook"] = mutate
    with crud.repository.main_writer(session) as writer, pytest.raises(HeinzelError):
        ApprovedInputSnapshots(grants, current).read(session, writer)
    assert state["reads"] == 1
    assert not any(e.kind == "input-snapshot.observed" for e in crud.repository.control_read(session).events)


@pytest.mark.parametrize("failure", ["raise", "malformed"])
def test_postread_review_failure_is_failed_activity_not_denial(connected, failure):
    _current, crud, session, grants, fixed, state = connected
    proposal = grants.propose(session, "failed-review", "calendar", "events", fixed)
    proof = grants.issue(session, proposal.request_id, "human-confirmation")
    confirmation = ApprovalConfirmation()
    review = proposal.model_dump(mode="json")
    args = {"session_id": session, "request_id": proposal.request_id, "review": review, "approval_proof": proof}
    with confirmation.using("heinzel", "approve-connected-read", args):
        grants.approve(session, proposal.request_id, review, proof, confirmation)

    def fail_review(_value):
        if failure == "raise":
            msg = "synthetic provider secret"
            raise HeinzelError(msg)
        return {}

    state["read_hook"] = lambda: state.update(review_failure=fail_review)
    crud.accept(session, MessageRequest(request_id="read-failure", text="Read the approved source."))
    result = asyncio.run(
        InteractiveTurn(crud).run(
            session, "read-failure", _model("did not produce", "Could not read."), limits=TurnLimits(), connected=grants
        )
    )
    assert result.text == "Could not read."
    assert state["reads"] == 1
    events = crud.repository.control_read(session).events
    activity = [event.data.get("status") for event in events if event.kind == "interactive.tool"]
    assert activity == ["requested", "failed"]
    assert not any(event.kind == "input-snapshot.observed" for event in events)
    assert "synthetic provider secret" not in str(events)
