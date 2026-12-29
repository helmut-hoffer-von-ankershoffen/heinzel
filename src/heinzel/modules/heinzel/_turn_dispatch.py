"""What a turn may call of hz's own beside its direct tools: suggestions, approved reads, granted operations, its jobs.

`InteractiveTurn` runs the turn; this answers each call the AI makes through hz's one door, counts it, and writes down
its name and outcome, never its arguments. What is not listed here is refused.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._connected_grants",
    "heinzel.modules.heinzel._connected_heard",
    "heinzel.modules.heinzel._connected_read_set_approvals",
    "heinzel.modules.heinzel._connected_read_set_inputs",
    "heinzel.modules.heinzel._connected_read_set_preview",
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._engine",
    "heinzel.modules.heinzel._host_tools",
    "heinzel.modules.heinzel._input_receipts",
    "heinzel.modules.heinzel._job_tools",
    "heinzel.modules.heinzel._model_grants",
    "heinzel.modules.heinzel._playbook_adoption",
    "heinzel.modules.heinzel._schedule_suggestions",
    "heinzel.modules.heinzel._scheduled_notifications",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._source_set_suggestions",
    "heinzel.modules.heinzel._source_suggestions",
    "heinzel.modules.heinzel._turn_mark",
    "heinzel.modules.heinzel._turn_skill_adapter",
    "heinzel.modules.heinzel._user_proposal_tools",
]

import json
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from itertools import count
from typing import Any, Final

from pydantic import JsonValue, TypeAdapter

from heinzel import HeinzelError, Kernel, SessionWriter
from heinzel.modules.heinzel._connected_grants import ConnectedReadFailedError, ConnectedReadGrants
from heinzel.modules.heinzel._connected_heard import capability_of
from heinzel.modules.heinzel._connected_read_set_approvals import ConnectedReadSetApprovals
from heinzel.modules.heinzel._connected_read_set_inputs import ReadSetCall
from heinzel.modules.heinzel._connected_read_set_preview import read_set_tool_preview
from heinzel.modules.heinzel._data_journal import note_stranger
from heinzel.modules.heinzel._engine import TurnDeps
from heinzel.modules.heinzel._host_tools import HostToolCatalog, OperationFailedError, ToolPreview
from heinzel.modules.heinzel._input_receipts import ApprovedInputSnapshots
from heinzel.modules.heinzel._job_tools import JobTools
from heinzel.modules.heinzel._model_grants import ModelGrant
from heinzel.modules.heinzel._playbook_adoption import PlaybookDraftTools, playbook_tool_schemas
from heinzel.modules.heinzel._schedule_suggestions import ScheduleSuggestionTools, schedule_suggestion_schemas
from heinzel.modules.heinzel._scheduled_notifications import ScheduledNotifications
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._source_set_suggestions import SourceSetSuggestionTools, source_set_suggestion_schemas
from heinzel.modules.heinzel._source_suggestions import SourceSuggestionTools, source_suggestion_schemas
from heinzel.modules.heinzel._turn_mark import heard
from heinzel.modules.heinzel._turn_records import TurnRecords
from heinzel.modules.heinzel._turn_skill_adapter import TurnSkillAdapter, skill_tool_schemas
from heinzel.modules.heinzel._user_proposal_tools import UserProposalTools, user_proposal_schemas

_MAX_ARGUMENT_BYTES = 16000
_JSON = TypeAdapter(dict[str, JsonValue])
_PLAYBOOK: Final = frozenset({"playbook:list", "playbook:preview", "playbook:propose"})
_SCHEDULE: Final = frozenset({"schedule:current", "schedule:propose"})


def _word_count(arguments: dict[str, JsonValue]) -> str:
    if set(arguments) != {"text"} or not isinstance(arguments["text"], str):
        msg = "Invalid arguments for text.word_count"
        raise HeinzelError(msg)
    return str(len(arguments["text"].split()))


def _no_such_tool(offered: Iterable[Mapping[str, object]]) -> str:
    """What the model hears when `use_tool` names something that is not there: the turn goes on, nothing was done."""
    names = ", ".join(str(each["name"]) for each in offered)
    return f"Nothing was done: there is no such tool. use_tool takes these: {names or 'none'}."


# Host-owned implementations only. External adapters require separately enforced grants before registration.
_READ_TOOLS: dict[str, Callable[[dict[str, JsonValue]], str]] = {"text.word_count": _word_count}


@dataclass(eq=False, repr=False)
class TurnDispatch(TurnRecords):
    """The calls of one turn, from the first to the last."""

    crud: SessionCrud
    session_id: str
    turn: str
    deps: TurnDeps
    writer: SessionWriter
    """The turn's own writer, held from its start to its answer."""
    words: str
    """What the person said."""
    heard_from: Callable[[str], None]
    """Notes that the turn heard a provider."""
    policy: Callable[[], bool] | None = None
    """Whether the turn may leave suggestions, asked at each; None when it may not at all."""
    playbook_kernel: Kernel | None = None
    allow_ungranted_tools: bool = True
    expected_grant: ModelGrant | None = None
    catalog: HostToolCatalog | None = None
    schemas: Sequence[ToolPreview] = ()
    """The operations the grant names."""
    connected: ConnectedReadGrants | None = None
    connected_schema: dict[str, JsonValue] | None = None
    connected_set: ConnectedReadSetApprovals | None = None
    scheduled_notifications: ScheduledNotifications | None = None
    job_tools: JobTools | None = None
    rights: object = None
    """Where the turn's marks go (`_turn_mark`)."""
    numbers: Iterator[int] = field(default_factory=lambda: count(1))
    """A call is written down by its number; two calls at the same time have two."""

    def __post_init__(self) -> None:
        """Make the tools this turn may use."""
        super().__init__(self.crud)
        self.set_schema = (
            read_set_tool_preview(self.connected_set, self.session_id, self.writer)
            if self.connected_set is not None and self.connected_set.reviews.grants is self.connected
            else None
        )
        self.user_tools = (
            UserProposalTools(self._crud, self.session_id, self.turn, self._owner, self.writer, self.words, self.policy)
            if self.policy is not None
            else None
        )
        self.user_names = (
            {TypeAdapter(str).validate_python(tool["name"], strict=True) for tool in user_proposal_schemas()}
            if self.user_tools
            else set[str]()
        )
        self.playbook_tools = (
            PlaybookDraftTools(
                self.playbook_kernel, self._crud, self.session_id, self.turn, self._owner, self.writer, self.policy
            )
            if self.policy is not None and self.playbook_kernel is not None
            else None
        )
        self.schedule_tools = (
            ScheduleSuggestionTools(self._crud, self.session_id, self.turn, self._owner, self.writer, self.policy)
            if self.policy is not None
            else None
        )
        self.source_tools = (
            SourceSuggestionTools(self._crud, self.session_id, self.turn, self._owner, self.writer, self.policy)
            if self.policy is not None
            else None
        )
        self.source_set_tools = (
            SourceSetSuggestionTools(self._crud, self.session_id, self.turn, self._owner, self.writer, self.policy)
            if self.policy is not None
            else None
        )
        self.offered: list[Any] = (
            [{"name": tool.identity, "schema": tool.schema} for tool in self.schemas]
            + (skill_tool_schemas(self.expected_grant) if self.expected_grant else [])
            + (user_proposal_schemas(offered=True) if self.user_tools else [])
            + (playbook_tool_schemas() if self.playbook_tools else [])
            + (schedule_suggestion_schemas() if self.schedule_tools else [])
            + (source_suggestion_schemas() if self.source_tools else [])
            + (source_set_suggestion_schemas() if self.source_set_tools else [])
            + ([self.connected_schema] if self.connected_schema is not None else [])
            + ([self.set_schema] if self.set_schema is not None else [])
            + ([self.scheduled_notifications.schema()] if self.scheduled_notifications is not None else [])
        )

    def _set(self, arguments: dict[str, JsonValue]) -> str:
        name = "connected_read_set"
        self._check_owner()
        calls = next(self.numbers)
        try:
            args = _JSON.validate_python(arguments, strict=True)
            handle = args.get("handle")
            if (
                self.connected is None
                or self.connected_set is None
                or self.set_schema is None
                or set(args) != {"handle"}
                or not isinstance(handle, str)
            ):
                raise ValueError  # noqa: TRY301
            call = ReadSetCall(handle=handle, turn=self.turn, call=calls)
        except (ValueError, HeinzelError):
            self._event(self.session_id, self.turn, calls, name, "denied")
            return "Connected read unavailable or its approval changed."
        with self._crud.repository.control_writer(self.session_id) as writer:
            writer.append(
                "interactive.tool",
                key=f"{self.turn}-{calls}-requested",
                turn=self.turn,
                data={"tool": name, "status": "requested", "handle": call.handle},
            )
        capability = ""
        try:
            capability = capability_of(self.connected_set, self.session_id, call.handle)
            value, _receipt = self.connected.read_set_entry(self.session_id, self.writer, call, self.connected_set)
            self.heard_from(capability)
        except ConnectedReadFailedError:
            self.heard_from(capability)
            self._event(self.session_id, self.turn, calls, name, "failed")
            return "The connected read began but did not produce a usable result."
        except HeinzelError:
            self._event(self.session_id, self.turn, calls, name, "denied")
            return "Connected read unavailable or its approval changed."
        self._event(self.session_id, self.turn, calls, name, "completed")
        return json.dumps(value, ensure_ascii=False)

    def dispatch(self, name: str, arguments: dict[str, JsonValue]) -> str:
        """One call of a tool that is not in the toolbox; its answer is marked before the model gets it."""
        try:
            return self._called(name, arguments)
        finally:
            used = str(arguments.get("name")) if name == "use_tool" else name  # the gateway hides which tool
            if heard(used, self.rights):
                if self.job_tools is not None:
                    self.job_tools.hears_a_stranger()
                if self.rights is None:
                    note_stranger(self._crud.repository, self.session_id, self.turn, "tool")

    def _called(self, name: str, arguments: dict[str, JsonValue]) -> str:  # noqa: PLR0911 - closed dispatch cases
        if self.job_tools is not None and self.job_tools.knows(name):
            self._check_owner()
            calls = next(self.numbers)
            return self._job_step(
                self.session_id, self.turn, calls, self.job_tools, name.replace("_", ":", 1), arguments
            )
        if name == "notification:send":
            self._check_owner()
            calls = next(self.numbers)
            self._event(self.session_id, self.turn, calls, name, "requested")
            try:
                if self.scheduled_notifications is None:
                    msg = "The scheduled notification is unavailable"
                    raise HeinzelError(msg)  # noqa: TRY301
                outcome, text = self.scheduled_notifications.send(arguments, self.writer)
            except Exception:  # noqa: BLE001 - redact provider and private argument errors
                self._event(self.session_id, self.turn, calls, name, "denied")
                return "The scheduled notification was not authorized or its bounds were reached."
            self._event(self.session_id, self.turn, calls, name, "completed" if outcome == "recorded" else "failed")
            return text
        if name != "connected_read":
            return self._set(arguments) if name == "connected_read_set" else self._general(name, arguments)
        self._check_owner()
        calls = next(self.numbers)
        args = _JSON.validate_python(arguments, strict=True)
        self._event(self.session_id, self.turn, calls, name, "requested")
        capability = ""
        try:
            if self.connected is None or self.connected_schema is None or args:
                msg = "The connected read is unavailable or has dynamic arguments"
                raise HeinzelError(msg)  # noqa: TRY301
            capability = self.connected.approved(self.session_id).capability
            value, snapshot = ApprovedInputSnapshots(self.connected, self.connected.current).read(
                self.session_id, self.writer, turn=self.turn, call=calls
            )
            self.heard_from(capability)
        except ConnectedReadFailedError:
            self.heard_from(capability)
            self._event(self.session_id, self.turn, calls, name, "failed")
            return "The connected read began but did not produce a usable result."
        except HeinzelError:
            self._event(self.session_id, self.turn, calls, name, "denied")
            return "Connected read unavailable or its approval changed."
        self._event(self.session_id, self.turn, calls, name, "completed")
        output: JsonValue = (
            {
                "result": value,
                "item_collection": list(snapshot.item_collection or ()),
                "observed_items": [{"index": item.index, "reference": item.reference} for item in snapshot.items],
            }
            if snapshot.items
            else value
        )
        return json.dumps(output, ensure_ascii=False)

    def _general(self, name: str, arguments: dict[str, JsonValue]) -> str:  # noqa: C901, PLR0911, PLR0912 - closed dispatch cases
        self._check_owner()
        calls = next(self.numbers)
        args = _JSON.validate_python(arguments, strict=True)
        if len(json.dumps(args, ensure_ascii=False).encode()) > _MAX_ARGUMENT_BYTES:
            return "Tool request is too large."
        source_names = {"source:current", "source:propose"}
        set_names = {"source-set:current", "source-set:propose"}
        proposal_tools = (
            self.playbook_tools
            if name in _PLAYBOOK
            else self.source_set_tools
            if name in set_names
            else self.source_tools
            if name in source_names
            else self.schedule_tools
        )
        if proposal_tools is not None and name in _SCHEDULE | source_names | set_names | _PLAYBOOK:
            self._event(self.session_id, self.turn, calls, name, "requested")
            try:
                result = proposal_tools.dispatch(name, args, calls)
            except (HeinzelError, ValueError):
                self._event(self.session_id, self.turn, calls, name, "denied")
                return "The private suggestion could not be recorded."
            self._event(self.session_id, self.turn, calls, name, "completed")
            return result
        if self.user_tools is not None and name in self.user_names:
            self._event(self.session_id, self.turn, calls, name, "requested")
            try:
                result = self.user_tools.dispatch(name, args, calls)
            except HeinzelError:
                self._event(self.session_id, self.turn, calls, name, "denied")
                return "The private proposal could not be recorded; inspect its current terms."
            self._event(self.session_id, self.turn, calls, name, "completed")
            return result
        if name in _READ_TOOLS and self.allow_ungranted_tools:
            # The prototype's pure local tool is not part of the reviewed registered catalog.
            if self.expected_grant is not None:
                self._event(self.session_id, self.turn, calls, name, "denied")
                return "Tool unavailable under this grant."
            try:
                result = _READ_TOOLS[name](args)
            except HeinzelError:
                self._event(self.session_id, self.turn, calls, name, "denied")
                return "Invalid tool arguments."
            self._event(self.session_id, self.turn, calls, name, "completed")
            return result
        if self.catalog is not None and self.expected_grant is not None and name in self.expected_grant.allowed_tools:
            self._event(self.session_id, self.turn, calls, name, "requested")
            try:
                result = self.catalog.invoke(self.expected_grant, name, args, turn_writer=self.writer)
            except OperationFailedError:
                self._event(self.session_id, self.turn, calls, name, "failed")
                return "The operation ran but did not produce a usable result."
            except HeinzelError:
                self._event(self.session_id, self.turn, calls, name, "denied")
                return "Operation unavailable or invalid."
            self._event(self.session_id, self.turn, calls, name, "completed")
            return result
        if self.expected_grant is not None and name in self.expected_grant.allowed_skill_tools:
            adapter = TurnSkillAdapter(self._crud, self.deps, self.expected_grant, self.writer)
            return adapter.dispatch(name, args)
        if name == "propose_action" and self.allow_ungranted_tools:
            with self._crud.repository.control_writer(self.session_id) as writer:
                body = immutable_body(writer, "tool-proposal", args, control=True)
                writer.append(
                    "interactive.proposed",
                    turn=self.turn,
                    key=f"{self.turn}-{calls}",
                    data={"tool": "propose_action", **body.model_dump(mode="json")},
                )
            return "Proposal saved for human review; no action was executed."
        self._event(self.session_id, self.turn, calls, "unavailable", "denied")
        return _no_such_tool(self.offered)


__all__ = ["TurnDispatch"]
