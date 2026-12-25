"""Internal Claude Code structured-response bridge; no native tool is an authorized action.

No production verifier, subscription grant or product wiring is provided here.
The verifier is a trusted host boundary, not an assertion from the CLI, model, user prompt or adapter.
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._claude_pieces",
    "heinzel.modules.heinzel._subscription_slots",
    "heinzel.modules.heinzel._turn_authority_fence",
]

import asyncio
import contextlib
import contextvars
import json
import logging
import math
import re
import sys
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, cast

from pydantic import JsonValue
from pydantic_ai._instrumentation import get_instructions
from pydantic_ai.messages import (
    ModelMessage,
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    RetryFeedbackPart,
    SystemPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import Model, ModelRequestParameters
from pydantic_ai.settings import ModelSettings
from pydantic_ai.usage import RequestUsage

from heinzel import HeinzelError
from heinzel.kernel import ProcessOutcome as Outcome
from heinzel.kernel import SubscriptionUsageLimitError
from heinzel.kernel import run_bounded_process as run_bounded
from heinzel.kernel._claude_code import (
    COMMAND_FLAGS,
    CONTRACT_OPTIONS,
    MAX_HELP,
    PROTOCOL,
    VERSION,
    Denial,
    SubscriptionDeniedError,
    check_access,
    command_flags,
    contract_proven,
    executable_digest,
    prove_contract,
    remember_contract,
    require_no_model_override,
    require_subscription_login,
    structured_result,
    subscription_environment,
    supported_version,
    valid_version,
)
from heinzel.kernel._logging import log_event
from heinzel.modules.heinzel._claude_pieces import (
    MAX_PIECES,
    PIECES_ENVIRONMENT,
    closed_result,
    offers_pieces,
    pieces_flags,
    remember_offer,
)
from heinzel.modules.heinzel._subscription_slots import SubscriptionSlots
from heinzel.modules.heinzel._turn_authority_fence import TurnAuthorityFence

if TYPE_CHECKING:
    from heinzel.modules.heinzel._claude_pieces import ReplyPieces

logger = logging.getLogger(__name__)
_MAX_INPUT = 256 * 1024
"""What one request may send. Claude Code documents 10 MB for its input; a refusal for size is shortened and sent once
more (`_turn_bounds.py`)."""
_TOO_LONG = "too-long"
"""`Denial.TOO_LONG` by its text: an hz up to 0.9.98 that has replaced its files holds a `Denial` without it."""
_MAX_RESPONSE = 128 * 1024
_MAX_REQUESTS = 100
_TOOL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
"""What the name of a tool looks like, here or behind `use_tool`; anything else is no answer in the agreed form."""
_MAX_SECONDS = 7200
__all__ = [
    "COMMAND_FLAGS",
    "CONTRACT_OPTIONS",
    "VERSION",
    "ClaudeSubscriptionModel",
    "Denial",
    "SubscriptionAdmission",
    "SubscriptionDeniedError",
    "SubscriptionUsageLimitError",
    "SubscriptionVerifier",
    "check_access",
    "executable_digest",
    "prove_contract",
    "require_no_model_override",
    "require_subscription_login",
    "subscription_environment",
    "supported_version",
    "valid_version",
]


@dataclass(frozen=True, slots=True)
class SubscriptionAdmission:
    """Trusted host policy: no monetary or token ceiling is silently reinterpreted as an estimate."""

    owner: str
    session: str
    revision: int
    max_requests: int
    timeout_seconds: float
    max_output_bytes: int
    dollar_cap: float | None = None
    total_token_cap: int | None = None
    model: str | None = None
    """The Claude Code alias of the Heinzel's level (ADR 0158); none for Claude Code's own default."""


class SubscriptionVerifier(Protocol):
    """Independent host verifier; inspect exact executable and enforce its profile, not just reported flags."""

    def verify(
        self, executable: Path, digest: str, version: str, flags: tuple[str, ...], policy: SubscriptionAdmission
    ) -> bool:
        """Admit exact identity, subscription billing, isolation and current owner authority.

        `version` is the contract label (VERSION) before the executable runs, then the release it reported.
        """
        ...


async def _run_cancelable(execute: Callable[..., Outcome], command: list[str], **kwargs: object) -> Outcome:
    cancel = threading.Event()
    worker = asyncio.create_task(asyncio.to_thread(execute, command, **kwargs, cancel=cancel))
    try:
        return await asyncio.shield(worker)
    except asyncio.CancelledError:
        cancel.set()
        with contextlib.suppress(Exception):  # Process details remain private.
            await asyncio.shield(worker)
        raise


def _on_the_loop(hear: Callable[[str], None]) -> Callable[[str], None]:
    """`hear`, called in this turn's own thread and context: the lines of a program come on a thread without them."""
    loop, turn = asyncio.get_running_loop(), contextvars.copy_context()
    return lambda line: cast("None", loop.call_soon_threadsafe(hear, line, context=turn))


async def _admit(  # noqa: PLR0913 - the program, and how it is run
    execute: Callable[..., Outcome],
    executable: Path,
    digest: str,
    cwd: Path,
    environment: dict[str, str],
    *,
    watched: bool,
) -> str:
    """Admit this exact executable: its help lists every option, proven once per digest.

    For a `watched` turn the same help says whether it can also print its events as they come.

    Raises:
        SubscriptionDeniedError: If the release, its options or its bytes cannot be admitted.
    """
    version = supported_version(
        await _run_cancelable(
            execute, [str(executable), "--version"], input=None, cwd=cwd, env=environment, timeout=5, limit=1024
        )
    )
    if not contract_proven(executable, digest) or (watched and offers_pieces(executable, digest) is None):
        helps = await _run_cancelable(
            execute, [str(executable), "--help"], input=None, cwd=cwd, env=environment, timeout=10, limit=MAX_HELP
        )
        prove_contract(helps, version)
        if executable_digest(executable) != digest:
            raise SubscriptionDeniedError(Denial.EXECUTABLE_CHANGED)
        remember_contract(executable, digest)
        if watched:
            remember_offer(executable, digest, helps.stdout)
    return version


def _what_was_wrong(part: SystemPromptPart | UserPromptPart | ToolReturnPart | RetryFeedbackPart) -> bool:
    """Whether the engine tells the model here, as a list, what did not fit in its last call; it holds no picture."""
    if not isinstance(part, (ToolReturnPart, RetryFeedbackPart)) or getattr(part, "retry", None) is None:
        return False
    wrong: object = part.content
    if not isinstance(wrong, list):
        return False
    return all(isinstance(each, dict) and {"type", "loc", "msg"} <= each.keys() for each in cast("list[object]", wrong))


def _written_out(text: str) -> dict[str, Any]:
    """The JSON object `text` is; empty when it is anything else."""
    if not text.lstrip().startswith("{"):
        return {}
    try:
        found: object = json.loads(text)
    except ValueError:
        return {}
    return cast("dict[str, Any]", found) if isinstance(found, dict) else {}


def _said(text: str, asks: ModelRequestParameters) -> TextPart | ToolCallPart:
    """An answer in words where the turn wants its output tool: the same as naming that tool with these words.

    So it is when there is one such tool and a text is all it needs. Else the engine tells the model what it wants.
    One too long for that field is the tool's `summary`, which the person reads before every other field of it.
    Sometimes the text is that tool's arguments, written out as JSON: then it is the call with these.
    Left to itself ("auto") the engine allows a text, takes only such JSON, and asks again for every other one.
    """
    outputs = asks.output_tools
    if len(outputs) == 1 and (asks.output_mode == "auto" or not asks.allow_text_output):
        schema = outputs[0].parameters_json_schema
        needed, fields = schema.get("required", []), schema.get("properties", {})
        if (whole := _written_out(text)) and set(needed) <= whole.keys() <= set(fields):
            return ToolCallPart(outputs[0].name, whole)
        most = _letters(fields.get(needed[0])) if len(needed) == 1 else 0
        if len(text) <= most:
            return ToolCallPart(outputs[0].name, {needed[0]: text})
        if most and len(text) <= _letters(fields.get("summary")):
            return ToolCallPart(outputs[0].name, {needed[0]: f"{text[: most - 1].rstrip()}…", "summary": text})
    return TextPart(text)


def _letters(field: object) -> int:
    """How long a text this field of a tool takes, by its schema; 0 when it takes none."""
    kinds = cast("dict[str, Any]", field) if isinstance(field, dict) else {}
    return max(
        (
            int(kind.get("maxLength", sys.maxsize))
            for kind in kinds.get("anyOf", [kinds])
            if kind.get("type") == "string"
        ),
        default=0,
    )


def _call(name: str, arguments: dict[str, JsonValue], names: list[str]) -> ToolCallPart:
    """The tool the model asks for, by the name it gave.

    A name that is not listed is often one that `use_tool` takes: the instructions name those. It becomes that same
    call, so the host checks it like every other one. Where there is no `use_tool`, the engine answers a name it does
    not know with the names there are, and after a few times it ends the turn.

    Raises:
        SubscriptionDeniedError: If it is no name of a tool at all.
    """
    if name in names:
        return ToolCallPart(name, arguments)
    if _TOOL_NAME.fullmatch(name) is None:
        raise SubscriptionDeniedError(Denial.OUTPUT_INVALID)
    if "use_tool" in names:
        return ToolCallPart("use_tool", {"name": name, "arguments": arguments})
    return ToolCallPart(name, arguments)


class ClaudeSubscriptionModel(Model):
    """Turn closed CLI text/tool requests into Pydantic messages; host dispatches any proposed tool."""

    def __init__(  # noqa: PLR0913 - host admission requires explicit trusted dependencies
        self,
        executable: Path,
        policy: SubscriptionAdmission,
        verifier: SubscriptionVerifier,
        current_policy: Callable[[], SubscriptionAdmission],
        *,
        slots: SubscriptionSlots,
        turn_id: str,
        execute: Callable[..., Outcome] = run_bounded,
    ) -> None:
        super().__init__()
        self._fence: TurnAuthorityFence | None = None
        self._executable = executable
        self._policy = policy
        self._verifier = verifier
        self._current_policy = current_policy
        self._execute = execute
        self._slots = slots
        self._turn_id = turn_id
        self._calls = 0
        self._blocked = False
        self._interrupted = False
        self._inflight = False
        self._digest: str | None = None
        self._pieces: ReplyPieces | None = None
        if (
            not executable.is_absolute()
            or re.fullmatch(r"u-[0-9a-f]{32}", policy.owner) is None
            or re.fullmatch(r"hz-[0-9A-HJKMNP-TV-Z]{26}", policy.session) is None
            or type(policy.revision) is not int
            or policy.revision < 1
            or type(policy.max_requests) is not int
            or not 1 <= policy.max_requests <= _MAX_REQUESTS
            or type(policy.timeout_seconds) not in {int, float}
            or not math.isfinite(policy.timeout_seconds)
            or not 0 < policy.timeout_seconds <= _MAX_SECONDS
            or type(policy.max_output_bytes) is not int
            or not 1 <= policy.max_output_bytes <= _MAX_RESPONSE
            or policy.dollar_cap is not None
            or policy.total_token_cap is not None
        ):
            msg = "This subscription policy cannot be enforced by the bridge"
            raise HeinzelError(msg)

    def bind_fence(self, fence: TurnAuthorityFence) -> None:
        """Bind the owner-bound turn lease; this does not supply subscription authorization.

        Raises:
            HeinzelError: If the policy or lease does not belong to this owner and session.
        """
        fence.bind(self._slots.repository, self._policy.session)
        if self._slots.repository.principal_id != self._policy.owner:
            msg = "The subscription policy belongs to another owner"
            raise HeinzelError(msg)
        self._fence = fence

    def show_to(self, pieces: "ReplyPieces | None") -> None:
        """Show the words of the next answer while they are written, or of none; `ReplyPieces` says so by itself."""
        self._pieces = pieces

    def reopen(self) -> None:
        """Allow the turn's closing answer after a request was interrupted; a refusal stays final.

        An interrupted request's process has ended and its slot stays used, so the next one takes a slot of its own.
        """
        if self._interrupted:
            self._blocked = self._interrupted = False

    @property
    def model_name(self) -> str:
        return "claude-code:subscription"

    @property
    def system(self) -> str:
        return "claude-code"

    async def request(  # noqa: C901, PLR0912, PLR0915 - one fail-closed admission boundary
        self,
        messages: list[ModelMessage],
        model_settings: ModelSettings | None,
        model_request_parameters: ModelRequestParameters,
    ) -> ModelResponse:
        """Request a structured response only after independent host admission; never execute returned tools.

        Raises:
            SubscriptionDeniedError: If any requested bound, tool, process or response cannot be verified; its reason
                says which, its words what to do.
            SubscriptionUsageLimitError: If the CLI reports its usage limit.
            asyncio.CancelledError: If the caller stops waiting; the reserved slot remains consumed.
        """
        settings = dict(model_settings or {})
        if (
            settings
            or model_request_parameters.native_tools
            or self._blocked
            or self._inflight
            or self._calls >= self._policy.max_requests
        ):
            raise SubscriptionDeniedError(Denial.REFUSED)
        if self._fence is not None:
            self._fence.check()
        self._calls += 1
        ordinal = self._calls  # Capture before any await; concurrent calls must not share an ordinal.
        tools = [*model_request_parameters.function_tools, *model_request_parameters.output_tools]
        names = [tool.name for tool in tools]
        if len(set(names)) != len(names):
            raise SubscriptionDeniedError(Denial.REFUSED)
        for message in messages:
            if isinstance(message, ModelRequest):
                if any(
                    not isinstance(part, (SystemPromptPart, UserPromptPart, ToolReturnPart, RetryFeedbackPart))
                    or not (isinstance(part.content, str) or _what_was_wrong(part))
                    for part in message.parts
                ):
                    raise SubscriptionDeniedError(Denial.REFUSED)
            elif isinstance(message, ModelResponse) and any(  # type: ignore[redundant-expr]  # runtime guard
                not isinstance(part, (TextPart, ToolCallPart)) for part in message.parts
            ):
                raise SubscriptionDeniedError(Denial.REFUSED)
        try:
            payload = json.dumps(
                {
                    "protocol": PROTOCOL,
                    "instructions": get_instructions(messages, model_request_parameters),
                    # Every request in the history repeats the instructions; once at the top is what the model needs.
                    "messages": [
                        {key: value for key, value in message.items() if key != "instructions"}
                        for message in json.loads(ModelMessagesTypeAdapter.dump_json(messages))
                    ],
                    "tools": [
                        {"name": tool.name, "description": tool.description, "schema": tool.parameters_json_schema}
                        for tool in tools
                    ],
                    "allow_text": model_request_parameters.allow_text_output,
                },
                ensure_ascii=True,
                separators=(",", ":"),
            )
        except Exception:  # noqa: BLE001 - payload errors can contain private conversation content
            raise SubscriptionDeniedError(Denial.REFUSED) from None
        if len(payload.encode()) > _MAX_INPUT:
            self._calls -= 1  # nothing was sent and no slot taken: a shorter request is this same one
            raise SubscriptionDeniedError(getattr(Denial, "TOO_LONG", Denial.REFUSED))
        self._inflight = True
        reserved = False
        pieces = self._pieces
        flags = pieces_flags(self._policy.model) if pieces is not None else command_flags(self._policy.model)
        if pieces is not None:
            pieces.begins(frozenset(tool.name for tool in model_request_parameters.output_tools))
        try:
            try:
                executable = self._executable.resolve(strict=True)
                digest = executable_digest(executable)
            except (OSError, HeinzelError):
                raise SubscriptionDeniedError(Denial.UNAVAILABLE) from None
            if self._digest is not None and digest != self._digest:
                raise SubscriptionDeniedError(Denial.EXECUTABLE_CHANGED)  # noqa: TRY301 - typed, redacted at this boundary
            self._digest = digest
            if self._current_policy() != self._policy or not self._verifier.verify(
                executable, digest, VERSION, flags, self._policy
            ):
                raise SubscriptionDeniedError(Denial.ACCESS_CHANGED)  # noqa: TRY301
            environment = subscription_environment()
            with tempfile.TemporaryDirectory(prefix="hz-model-") as directory:
                version = await _admit(
                    self._execute, executable, digest, Path(directory), environment, watched=pieces is not None
                )
                if pieces is not None and not offers_pieces(executable, digest):
                    pieces, flags = None, command_flags(self._policy.model)  # an older one answers whole, as before
                if self._current_policy() != self._policy:
                    raise SubscriptionDeniedError(Denial.ACCESS_CHANGED)  # noqa: TRY301
                if executable_digest(executable) != digest:
                    raise SubscriptionDeniedError(Denial.EXECUTABLE_CHANGED)  # noqa: TRY301
                if not self._verifier.verify(executable, digest, version, flags, self._policy):
                    raise SubscriptionDeniedError(Denial.ACCESS_CHANGED)  # noqa: TRY301
                self._slots.reserve(
                    self._policy.owner,
                    self._policy.session,
                    self._turn_id,
                    self._policy.revision,
                    self._policy.max_requests,
                    ordinal,
                )
                reserved = True
                if self._fence is not None:
                    self._fence.check()
                # The ledger lock can block; do not launch on a policy revoked while waiting.
                if self._current_policy() != self._policy:
                    raise SubscriptionDeniedError(Denial.ACCESS_CHANGED)  # noqa: TRY301
                outcome = await _run_cancelable(
                    self._execute,
                    [str(executable), *flags],
                    input=payload,
                    cwd=Path(directory),
                    env=environment if pieces is None else environment | PIECES_ENVIRONMENT,
                    timeout=self._policy.timeout_seconds,
                    limit=self._policy.max_output_bytes if pieces is None else MAX_PIECES,
                    **({} if pieces is None else {"on_line": _on_the_loop(pieces.hear)}),
                )
                if pieces is not None:
                    outcome = closed_result(outcome, self._policy.max_output_bytes)
            wire = structured_result(outcome)
            parts: list[TextPart | ToolCallPart]
            outputs = model_request_parameters.output_tools
            # The real CLI can omit the name of the only output: that delivers a validated result, never a host tool.
            name = wire.name if wire.name is not None or len(outputs) != 1 else outputs[0].name
            if wire.kind == "tool" and name is not None and (wire.text is None or wire.arguments):
                # Without arguments it is the call with none: the tool says what it needs, and the model asks again.
                # A sentence beside a call that has them, such as "The report is in the field.", is for nobody.
                parts = [_call(name, wire.arguments or {}, names)]
            elif wire.kind == "text" and wire.arguments is None and not (wire.text or "").strip():
                # The form came back without words, which Claude Code does now and then: the engine says what is
                # missing and asks once more.
                parts = [_call(name, {}, names)] if name is not None else []
            elif wire.kind == "text" and wire.text and wire.name is None and wire.arguments is None:
                parts = [_said(wire.text, model_request_parameters)]
            else:
                raise SubscriptionDeniedError(Denial.OUTPUT_INVALID)  # noqa: TRY301
            if self._pieces is not None:
                self._pieces.ends(refused=False)
            return ModelResponse(parts, model_name=self.model_name, usage=RequestUsage(unmeasured_requests=1))
        except asyncio.CancelledError:
            self._blocked = self._interrupted = True
            if not reserved:
                self._calls -= 1
            raise
        except Exception as error:  # noqa: BLE001 - verifier, process and response errors can contain private data
            if self._pieces is not None:
                self._pieces.ends(refused=True)
            # Only a request refused for its size may be sent again, shorter; its slot stays used.
            self._blocked = getattr(error, "reason", None) != _TOO_LONG
            if isinstance(error, SubscriptionUsageLimitError):
                log_event(logger, "chat.subscription.refused", level=logging.WARNING, reason="usage-limit")
                raise SubscriptionUsageLimitError from None
            reason = (
                error.reason
                if isinstance(error, SubscriptionDeniedError)
                else Denial.UNAVAILABLE
                if isinstance(error, OSError)
                else Denial.REFUSED
            )
            log_event(logger, "chat.subscription.refused", level=logging.WARNING, reason=reason.value)
            if isinstance(error, SubscriptionDeniedError):
                raise SubscriptionDeniedError(reason, error.version) from None
            raise SubscriptionDeniedError(reason) from None
        finally:
            self._inflight = False
