"""Takes a call of `mcp__hz__message_send` for the tool `message_send`, when that is what the model is offered.

hz's operations are offered as `mcp__hz__…`, and a turn's own few tools by a plain name. A model that sees both puts the
same beginning in front of all, heard that there is no such tool, and needed one more request. An agent CLI's own model
is understood already (`_tool_words.itself`); this does it for a model by the key. The name becomes the real one before
anything else looks at the call, so each check and each card see the tool that runs.

Such a call also gives its lists as text, the list of names as one string with brackets in it: a model is held to the
arguments of a tool only when it names one that it was offered. So they are read again, where that tool takes a list or
an object.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._tool_words",
]

import dataclasses
import json
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import ModelResponse, ToolCallPart

from heinzel.modules.heinzel._engine import TurnDeps
from heinzel.modules.heinzel._tool_words import BRIEF

if TYPE_CHECKING:
    from collections.abc import Collection

    from pydantic_ai import ModelRequestContext, RunContext
    from pydantic_ai.tools import ToolDefinition


def offered_as(name: str, listed: "Collection[str]") -> str:
    """The listed tool that `name` means; `name` itself when it is listed, or when nothing listed fits."""
    bare = name.removeprefix(BRIEF)
    return bare if name not in listed and bare in listed else name


def _takes(schema: Mapping[str, Any], kind: str) -> bool:
    """Whether an argument may be of this kind, by itself or as one of several."""
    ways = [schema, *(way for each in ("anyOf", "oneOf") for way in schema.get(each, []))]
    return any(way.get("type") == kind or kind in (way.get("type") or ()) for way in ways)


def _read_again(value: object, schema: Mapping[str, Any]) -> object:
    """A list or an object that came as text, when this argument takes one; every other value as it is."""
    if not isinstance(value, str) or value.lstrip()[:1] not in {"[", "{"}:
        return value
    try:
        found: object = json.loads(value)
    except ValueError:
        return value
    return found if _takes(schema, "array" if value.lstrip()[0] == "[" else "object") else value


def _named(call: ToolCallPart, tools: "Mapping[str, ToolDefinition]") -> ToolCallPart:
    name = offered_as(call.tool_name, tools)
    if name == call.tool_name:
        return call
    takes = tools[name].parameters_json_schema.get("properties", {})
    try:
        given = call.args_as_dict(raise_if_invalid=True)
    except ValueError:
        return dataclasses.replace(call, tool_name=name)  # its arguments are refused as those of any call
    args = {each: _read_again(value, takes.get(each, {})) for each, value in given.items()}
    return dataclasses.replace(call, tool_name=name, args=args)


class MeantTool(AbstractCapability[TurnDeps]):
    """Gives each call of an answer the name its tool was offered by in that very request."""

    async def after_model_request(
        self, ctx: "RunContext[TurnDeps]", *, request_context: "ModelRequestContext", response: ModelResponse
    ) -> ModelResponse:
        """The answer, its calls named as offered; a tool that was not offered stays unknown."""
        del ctx
        asked = request_context.model_request_parameters
        tools = {tool.name: tool for tool in (*asked.function_tools, *asked.output_tools)}
        parts = [_named(part, tools) if isinstance(part, ToolCallPart) else part for part in response.parts]
        return dataclasses.replace(response, parts=parts) if parts != list(response.parts) else response


__all__ = ["MeantTool", "offered_as"]
