"""Internal Claude Code structured-response bridge; no native tool is an authorized action.

No production verifier, subscription grant or product wiring is provided here.
The verifier is a trusted host boundary, not an assertion from the CLI, model, user prompt or adapter.
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._claude_pieces",
    "heinzel.modules.heinzel._cut_off",
    "heinzel.modules.heinzel._subscription_slots",
    "heinzel.modules.heinzel._tool_words",
    "heinzel.modules.heinzel._turn_authority_fence",
    "heinzel.modules.heinzel._turn_talk",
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
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol, cast

from pydantic import JsonValue
from pydantic_ai._instrumentation import get_instructions
from pydantic_ai.messages import (
    BinaryContent,
    CachePoint,
    ModelMessage,
    ModelRequestPart,
    ModelResponse,
    ModelResponsePart,
    RetryFeedbackPart,
    SystemPromptPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    ToolSearchReturnPart,
    UserPromptPart,
)
from pydantic_ai.models import Model, ModelRequestParameters, resolve_request_tools
from pydantic_ai.settings import ModelSettings
from pydantic_ai.tools import ToolDefinition
from pydantic_ai.usage import RequestUsage
from pydantic_core import to_jsonable_python

from heinzel import HeinzelError
from heinzel.kernel import Effort, SubscriptionUsageLimitError
from heinzel.kernel import ProcessOutcome as Outcome
from heinzel.kernel import run_bounded_process as run_bounded
from heinzel.kernel._claude_code import (
    COMMAND_FLAGS,
    CONTRACT_OPTIONS,
    MAX_HELP,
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
    offers_pieces,
    pieces_flags,
    remember_offer,
)
from heinzel.modules.heinzel._cut_off import used
from heinzel.modules.heinzel._subscription_slots import SubscriptionSlots
from heinzel.modules.heinzel._tool_words import DETAILS, ToolWords, called_as, itself, meant, spoken, tool_lines
from heinzel.modules.heinzel._turn_authority_fence import TurnAuthorityFence
from heinzel.modules.heinzel._turn_talk import by_message
from heinzel.services.core import _claude_wire
from heinzel.services.core._claude_pictures import PLACE, with_pictures
from heinzel.services.core._claude_wire import ClaudeUse

if TYPE_CHECKING:
    from heinzel.modules.heinzel._claude_pieces import ReplyPieces

logger = logging.getLogger(__name__)
_MAX_INPUT = 512 * 1024
"""What one request may send. Claude Code documents 10 MB for its input; a refusal for size is shortened and sent once
more (`_turn_bounds.py`)."""
_TOO_LONG = "too-long"
"""`Denial.TOO_LONG` by its text: an hz up to 0.9.98 that has replaced its files holds a `Denial` without it."""
_MAX_RESPONSE = 128 * 1024
_MAX_REQUESTS = 100
_TOOL_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}")
"""What the name of a tool looks like, here or behind `use_tool`; anything else is no answer in the agreed form."""
_FENCE = "```"
_OBJECT = re.compile(r'\{\s*"')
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
    effort: Effort | None = None


class SubscriptionVerifier(Protocol):
    """Independent host verifier; inspect exact executable and enforce its profile, not just reported flags."""

    def verify(
        self, executable: Path, digest: str, version: str, flags: tuple[str, ...], policy: SubscriptionAdmission
    ) -> bool:
        """Admit exact identity, subscription billing, isolation and current owner authority.

        `version` is the contract label (VERSION) before the executable runs, then the release it reported.
        """
        ...


class _Unwanted(threading.Event):
    """Nobody waits for the program any more.

    Claude Code takes more than two seconds to end when it is asked to, and its request to the AI may go on meanwhile.
    """

    grace = 0.05
    """How long it has for that, in seconds."""


async def _run_cancelable(
    execute: Callable[..., Outcome],
    command: list[str],
    *,
    cut: Callable[[str], None] | None = None,
    **kwargs: object,
) -> Outcome:
    """Run it off the loop. Whoever stops waiting ends the process, and `cut` hears what it had printed until then.

    Raises:
        asyncio.CancelledError: If the caller stops waiting.
    """
    cancel = _Unwanted()
    worker = asyncio.create_task(asyncio.to_thread(execute, command, **kwargs, cancel=cancel))
    try:
        return await asyncio.shield(worker)
    except asyncio.CancelledError:
        cancel.set()
        printed = ""
        try:
            with contextlib.suppress(Exception):  # Process details remain private.
                printed = (await asyncio.shield(worker)).stdout
        finally:  # also when it is stopped once more while the process ends
            if cut is not None:
                cut(printed)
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


def _system(instructions: str | None, tools: list[ToolDefinition], outputs: list[ToolDefinition], *, text: bool) -> str:
    """What stands in front of the conversation: the same text for every request of a turn, and of the next turn."""
    parts = [instructions or ""]
    # A tool that a search found is told with the search's result, so this text stays the same (ADR 0215).
    if listed := [tool for tool in tools if not tool.defer_loading]:
        parts.append(
            "The listed actions; ? marks an argument you may leave out:\n" + tool_lines(map(ToolWords.of, listed))
        )
    if outputs:
        parts.append("The listed outputs:\n" + tool_lines(map(ToolWords.of, outputs)))
    # Last, for what stands next to the conversation is followed best: a tool called by itself costs a request.
    field = _main(outputs)
    deliver = _claude_wire.delivering(outputs[0].name, field) if field is not None else ""
    return spoken("\n\n".join(filter(None, [*parts, _claude_wire.answering(allow_text=text, deliver=deliver)])))


def _apart(messages: list[ModelMessage]) -> list[list[ModelRequestPart | ModelResponsePart]]:
    """The parts of each message; a talk that is marked for the cache is one for each message in it.

    The next question repeats those, and the cache finds them.
    """
    apart: list[list[ModelRequestPart | ModelResponsePart]] = []
    for message in messages:
        beside: list[ModelRequestPart | ModelResponsePart] = []
        for part in message.parts:
            if isinstance(part, UserPromptPart) and any(isinstance(each, CachePoint) for each in part.content):
                apart.extend([UserPromptPart(said)] for said in by_message(part.content))
            else:
                beside.append(part)
        apart += [beside] if beside else []
    return apart


def _blocks(messages: list[ModelMessage], tools: list[ToolDefinition]) -> list[str]:
    """The conversation, one text for each message, written the same way in every request that repeats it."""
    named = {tool.name: tool for tool in tools}
    return [_block([_part(part, named) for part in parts]) for parts in _apart(messages)]


def _pictures(messages: list[ModelMessage]) -> dict[int, list[tuple[str, bytes]]]:
    """The pictures of each of those texts, by its number, in the order in which `_part` names them."""
    found = {
        number: [
            (item.media_type, item.data)
            for part in parts
            if isinstance(part, UserPromptPart) and not isinstance(part.content, str)
            for item in part.content
            if isinstance(item, BinaryContent)
        ]
        for number, parts in enumerate(_apart(messages))
    }
    return {number: pictures for number, pictures in found.items() if pictures}


def _seen(part: UserPromptPart) -> str:
    """What a person's message says, with a word where each of its pictures stands.

    Raises:
        SubscriptionDeniedError: If something else than words and pictures goes with it.
    """
    said, number = list[str](), 0
    for item in part.content:
        if isinstance(item, str):
            said.append(item)
        elif isinstance(item, BinaryContent) and item.is_image:
            number += 1
            said.append(PLACE.format(number=number))
        else:
            raise SubscriptionDeniedError(Denial.REFUSED)
    return "\n".join(said)


def _block(parts: list[dict[str, Any]]) -> str:
    return "\n".join(json.dumps(part, ensure_ascii=False, separators=(",", ":")) for part in parts)


def _part(part: ModelRequestPart | ModelResponsePart, tools: dict[str, ToolDefinition]) -> dict[str, Any]:
    """One part in the words `_claude_wire.ANSWER` explains.

    Raises:
        SubscriptionDeniedError: If the bridge can't carry it, such as a film.
    """
    match part:
        case UserPromptPart() if not isinstance(part.content, str) and part.content:
            return {"message": _seen(part)}
        case TextPart(content=text):
            return {"you": text}
        case ToolCallPart():
            return {"call": spoken(part.tool_name), "arguments": _named(part.tool_name, part.args_as_dict(), spoken)}
        case ToolReturnPart() if _speaks(part):
            return _result(part, tools)
        case RetryFeedbackPart(content=str(text)):
            return {"message": spoken(text)}
        case SystemPromptPart() | UserPromptPart() | RetryFeedbackPart() if isinstance(
            part.content, str
        ) or _what_was_wrong(part):
            return {"message": to_jsonable_python(part.content)}
        case _:
            raise SubscriptionDeniedError(Denial.REFUSED)


def _speaks(part: ToolReturnPart) -> bool:
    """Whether the bridge can carry what a tool gave back."""
    return isinstance(part, ToolSearchReturnPart) or isinstance(part.content, str) or _what_was_wrong(part)


def _result(part: ToolReturnPart, tools: dict[str, ToolDefinition]) -> dict[str, Any]:
    """What a tool gave back, or a search for tools."""
    if isinstance(part, ToolSearchReturnPart):
        found = [tools[match["name"]] for match in part.discovered_tools if match["name"] in tools]
        return {
            "result": spoken(tool_lines(map(ToolWords.of, found)) or "No tool fits those words."),
            "of": part.tool_name,
        }
    # A call that did not fit: now the model needs to hear everything about its arguments.
    missed = tools.get(part.tool_name) if part.retry is not None else None
    takes = {"takes": spoken(ToolWords.of(missed).whole)} if missed is not None else {}
    # What a tool gave back stays as it is; hz's own words about a call that did not fit name tools.
    told = spoken(part.content) if isinstance(part.content, str) and part.retry is not None else part.content
    return {"result": to_jsonable_python(told), "of": spoken(part.tool_name), **takes}


def _named(tool: str, arguments: dict[str, Any], words: Callable[[str], str]) -> dict[str, Any]:
    """The arguments of a call; two of hz's tools take the name of another one, and that goes through `words`."""
    name = arguments.get("name")
    return arguments | {"name": words(name)} if tool in {"use_tool", DETAILS} and isinstance(name, str) else arguments


def _usage(use: ClaudeUse | None) -> RequestUsage:
    """The same in Pydantic AI's words, where the input counts what a cache held; no cost, for nobody is billed."""
    if use is None or not (use.all_input or use.output_tokens):
        return RequestUsage(unmeasured_requests=1)
    return RequestUsage(
        input_tokens=use.all_input,
        cache_read_tokens=use.cache_read_tokens,
        cache_write_tokens=use.cache_write_tokens,
        output_tokens=use.output_tokens,
    )


def _actions(wires: list[Any], names: list[str], outputs: list[ToolDefinition]) -> list[ToolCallPart]:
    """Every action among several answers to one request, as an API's model may ask for several at once.

    An output among them waits: it was written before the actions had a result, and the next request asks for it. A
    sentence beside an action is for nobody, as when it comes alone.

    Raises:
        SubscriptionDeniedError: If one names no tool at all.
    """
    delivered = {tool.name for tool in outputs}
    found: list[ToolCallPart] = []
    for wire in wires:
        if (
            wire.kind == "tool"
            and wire.name is not None
            and wire.name not in delivered
            and (wire.arguments or not wire.text)
        ):
            call = _called(wire.name, wire.arguments or {}, [name for name in names if name not in delivered])
            if all((call.tool_name, call.args) != (other.tool_name, other.args) for other in found):
                found.append(call)
    return found


def _called(name: str, arguments: dict[str, JsonValue], names: list[str]) -> ToolCallPart:
    """The call of what the model named in the wire's words."""
    full = name if name in names else meant(name)
    return _call(*itself(full, _named(full, arguments, meant), names), names)


def _in_words(kind: str, name: str | None, outputs: list[ToolDefinition]) -> bool:
    """Whether an answer is a plain text, also when it names the only output beside it; never one for a tool."""
    return (kind == "text" and name is None) or (len(outputs) == 1 and name == outputs[0].name)


def _main(outputs: list[ToolDefinition]) -> str | None:
    """The one field the only output needs, if that is a text: what the person reads."""
    if len(outputs) != 1:
        return None
    schema = outputs[0].parameters_json_schema
    needed, fields = schema.get("required", []), schema.get("properties", {})
    return needed[0] if len(needed) == 1 and _letters(fields.get(needed[0])) else None


def _written_out(text: str) -> dict[str, Any] | None:
    """The JSON object `text` is, also in a code fence; empty for one that is broken, None when it is anything else.

    An object with words behind it is an example in an answer.
    """
    bare = text.strip()
    opening, _, inside = bare.partition("\n")
    if opening.rstrip() in {_FENCE, f"{_FENCE}json"} and inside.endswith(_FENCE):
        bare = inside.removesuffix(_FENCE).strip()
    if _OBJECT.match(bare) is None:
        return None
    try:
        found, end = json.JSONDecoder().raw_decode(bare)
    except ValueError:
        return {}
    return cast("dict[str, Any]", found) if end == len(bare) else None


def _said(text: str, outputs: list[ToolDefinition]) -> TextPart | ToolCallPart:
    """An answer in words where the turn wants its output tool: the same as naming that tool with these words.

    So it is when there is one such tool and a text is all it needs. Else the engine tells the model what it wants.
    One too long for that field is the tool's `summary`, which the person reads before every other field of it.
    Sometimes the text is that tool's arguments, written out as JSON: then it is the call with these. Other JSON that is
    broken or has a sentence in it is not what a person reads, and the model is asked once more. In a code fence, or
    with nothing but values, it may be what they wanted.
    """
    whole = _written_out(text) if len(outputs) == 1 else None
    if whole is not None:
        schema = outputs[0].parameters_json_schema
        fits = {name: value for name, value in whole.items() if name in schema.get("properties", {})}
        if fits and set(schema.get("required", [])) <= fits.keys():
            return ToolCallPart(outputs[0].name, fits)
        wrapped = any(isinstance(value, str) and " " in value.strip() for value in whole.values())
        if not whole or (wrapped and not text.lstrip().startswith("`")):
            return TextPart(text)
    fields = _worded(text, outputs)
    return ToolCallPart(outputs[0].name, fields) if fields else TextPart(text)


def _worded(text: str, outputs: list[ToolDefinition]) -> dict[str, JsonValue]:
    """The fields of the only output that `text` fills; none when it takes no text of that length."""
    if (field := _main(outputs)) is None:
        return {}
    fields = outputs[0].parameters_json_schema["properties"]
    if len(text) <= (most := _letters(fields[field])):
        return {field: text}
    if len(text) <= _letters(fields.get("summary")):
        return {field: f"{text[: most - 1].rstrip()}…", "summary": text}
    return {}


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


def _filled(
    name: str | None, arguments: dict[str, JsonValue] | None, text: str | None, outputs: list[ToolDefinition]
) -> tuple[dict[str, JsonValue] | None, str | None]:
    """An answer's arguments and text, where the text of a delivered output has gone to its field in the arguments.

    One that fills the field itself stays as it is; the text beside it is a sentence about the report.
    """
    field = _main(outputs)
    if text and arguments and field is not None and name == outputs[0].name and field not in arguments:
        return (_worded(text, outputs) or {field: text}) | arguments, None
    return arguments, text if text and text.strip() else None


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
        used: Callable[[ClaudeUse], None] | None = None,
    ) -> None:
        """`used` hears what each request used, also one whose answer was no use.

        Raises:
            HeinzelError: If the bridge can't enforce this policy.
        """
        super().__init__()
        self._used = used
        self._fence: TurnAuthorityFence | None = None
        self._executable = executable
        self._policy = policy
        self._verifier = verifier
        self._current_policy = current_policy
        self._execute = execute
        self._slots = slots
        self.turn_id = turn_id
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

    def program(self) -> tuple[Path, str | None]:
        """The Claude Code that answers, and its print once the turn has checked it."""
        return self._executable, self._digest

    def _hear(self, use: ClaudeUse | None) -> None:
        if use is not None and self._used is not None:
            self._used(use)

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
        if model_request_parameters.native_tools:
            # hz's tool search asks for the provider's own, which there is none of here: it becomes hz's function,
            # and a tool that was not found yet stays out (ADR 0215).
            resolved = resolve_request_tools(model_request_parameters, frozenset())
            model_request_parameters = replace(resolved, function_tools=resolved.declared_function_tools)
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
        # An answer in words costs a second request when the turn wants its output tool.
        asked = model_request_parameters.with_default_output_mode("tool")
        try:
            system = _system(
                get_instructions(messages, asked),
                asked.function_tools,
                asked.output_tools,
                text=asked.allow_text_output,
            )
            blocks = _blocks(messages, tools)
            options, payload = _claude_wire.sent(system, blocks)
            payload = with_pictures(payload, len(blocks), _pictures(messages))
        except Exception:  # noqa: BLE001 - payload errors can contain private conversation content
            raise SubscriptionDeniedError(Denial.REFUSED) from None
        if sum(len(text.encode(errors="replace")) for text in (system, *blocks)) > _MAX_INPUT:
            self._calls -= 1  # nothing was sent and no slot taken: a shorter request is this same one
            raise SubscriptionDeniedError(getattr(Denial, "TOO_LONG", Denial.REFUSED))
        self._inflight = True
        reserved = False
        pieces = self._pieces
        on = self._policy.model, self._policy.effort
        flags = pieces_flags(*on) if pieces is not None else command_flags(*on)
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
                    pieces, flags = None, command_flags(*on)  # an older one answers whole, as before
                if self._current_policy() != self._policy:
                    raise SubscriptionDeniedError(Denial.ACCESS_CHANGED)  # noqa: TRY301
                if executable_digest(executable) != digest:
                    raise SubscriptionDeniedError(Denial.EXECUTABLE_CHANGED)  # noqa: TRY301
                if not self._verifier.verify(executable, digest, version, flags, self._policy):
                    raise SubscriptionDeniedError(Denial.ACCESS_CHANGED)  # noqa: TRY301
                self._slots.reserve(
                    self._policy.owner,
                    self._policy.session,
                    self.turn_id,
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
                sent = sum(len(text.encode(errors="replace")) for text in (*options, payload))
                began = time.monotonic()

                def use_in(printed: str, *, stopped: bool) -> ClaudeUse | None:
                    return used(printed, sent, time.monotonic() - began, self._policy.model, stopped=stopped)

                outcome = await _run_cancelable(
                    self._execute,
                    [str(executable), *flags, *options],
                    input=payload,
                    cwd=Path(directory),
                    env=environment if pieces is None else environment | PIECES_ENVIRONMENT,
                    timeout=self._policy.timeout_seconds,
                    limit=_claude_wire.MAX_STREAM if pieces is None else MAX_PIECES,
                    cut=lambda printed: self._hear(use_in(printed, stopped=True)),
                    **({} if pieces is None else {"on_line": _on_the_loop(pieces.hear)}),
                )
            use = use_in(outcome.stdout, stopped=outcome.timed_out)
            self._hear(use)
            wire = structured_result(outcome)
            outputs = model_request_parameters.output_tools
            several = [type(wire).model_validate(answer) for answer in _claude_wire.answers(outcome.stdout)]
            if sum(len(each.model_dump_json()) for each in several or [wire]) > self._policy.max_output_bytes:
                raise SubscriptionDeniedError(Denial.OUTPUT_INVALID)  # noqa: TRY301
            if len(several) > 1 and (actions := _actions(several, names, outputs)):
                if self._pieces is not None:
                    self._pieces.ends(refused=False)
                return ModelResponse(actions, model_name=self.model_name, usage=_usage(use))
            parts: list[TextPart | ToolCallPart]
            # The real CLI can omit the name of the only output: that delivers a validated result, never a host tool.
            name = wire.name if wire.name is not None or len(outputs) != 1 else outputs[0].name
            # The smallest model says `text` when it fills in the output, for its answer is a text.
            delivers = wire.kind == "tool" or name in {tool.name for tool in outputs}
            arguments, text = _filled(name, wire.arguments, wire.text, outputs)
            if delivers and name is not None and (arguments or text is None):
                # Without arguments it is the call with none, as from a form that came back empty: the tool or the
                # engine says what is missing, and the model is asked again. A sentence beside one is no use.
                parts = [_called(name, arguments or {}, names)]
            elif text and not arguments and _in_words(wire.kind, wire.name, outputs):
                parts = [TextPart(text) if asked.allow_text_output else _said(text, outputs)]
            elif wire.kind == "text" and text is None and not arguments:
                parts = []  # an answer without words is none: the engine asks for one, and ends the turn at last
            else:
                raise SubscriptionDeniedError(Denial.OUTPUT_INVALID)  # noqa: TRY301
            missed = _claude_wire.tried(outcome.stdout, called_as(set(names) - {tool.name for tool in outputs}))
            if self._pieces is not None:
                self._pieces.ends(refused=missed is not None)
            return ModelResponse(parts, model_name=self.model_name, usage=_usage(use), provider_details=missed)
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
