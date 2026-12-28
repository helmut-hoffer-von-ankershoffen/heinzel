"""The tools of a turn in the fewest words a model needs: name, arguments with their kinds, and what it does.

A JSON schema says the same in four times the length, and a turn sends its tools with every request. So a tool is one
line first. What there is to say about its single arguments follows when the model asks for it, or when a call did not
fit; hz's own few tools for a chat always say it, for there it decides what the model does.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import json
import re
from collections.abc import Collection, Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final, cast

if TYPE_CHECKING:
    from pydantic_ai import Tool
    from pydantic_ai.tools import ToolDefinition

DETAILS: Final = "tool_details"
BRIEF: Final = "mcp__hz__"
"""The tools that are one line first; every other one says everything at once."""
_DEEP: Final = 4
"""A kind of argument inside another one is written out this far."""

_FULL: Final = re.compile(r"\bmcp__([A-Za-z0-9-]+(?:_[A-Za-z0-9-]+)*)__(?=[A-Za-z0-9*])")
_SHORT: Final = re.compile(r"([A-Za-z0-9_-]+)\.([A-Za-z0-9_-]+)")

type Schema = Mapping[str, Any]


def spoken(text: str) -> str:
    """Hz's own `text` with every `mcp__hz__wish` as `hz.wish`, for an agent CLI's own model.

    Such a model knows the long form as a tool that it calls by itself. There is none, so it wastes requests, and a
    small one then believes that the tool is missing.
    """
    return _FULL.sub(r"\1.", text)


def meant(name: str) -> str:
    """The tool's full name again, from the one `spoken` gave it; every other name as it is."""
    short = _SHORT.fullmatch(name)
    return f"mcp__{short[1]}__{short[2]}" if short is not None else name


def called_as(names: Collection[str]) -> set[str]:
    """What a model may write to call one of the tools in `names`."""
    return {form for name in names for form in (name, spoken(name))}


def itself(name: str, arguments: "dict[str, Any]", listed: Collection[str]) -> "tuple[str, dict[str, Any]]":
    """The call of a listed tool that a model wraps in `use_tool`, as a small one does; every other call as it is.

    Only what `listed` holds, which is what the model may call by itself in this very request: a tool it has not found
    yet, or that nobody offered, stays a call of `use_tool`, which refuses it.
    """
    bare = name.removeprefix(BRIEF)
    if name not in listed and bare in listed:  # one of the turn's own few tools, named like those of hz's catalogue
        name = bare
    inner, given = arguments.get("name"), arguments.get("arguments", {})
    if isinstance(inner, str) and inner not in listed and inner.removeprefix(BRIEF) in listed:
        inner = inner.removeprefix(BRIEF)
    if name != "use_tool" or not isinstance(inner, str) or not isinstance(given, dict):
        return name, arguments
    return (inner, cast("dict[str, Any]", given)) if inner in listed and inner != name else (name, arguments)


@dataclass(frozen=True, slots=True)
class ToolWords:
    """One tool: what the model may name, what it does and the JSON schema of its arguments."""

    name: str
    description: str
    schema: Schema

    @classmethod
    def of(cls, tool: "ToolDefinition") -> "ToolWords":
        """The tool as Pydantic AI holds it."""
        return cls(tool.name, tool.description or "", tool.parameters_json_schema)

    @classmethod
    def listed(cls, tool: Mapping[str, Any]) -> "ToolWords":
        """A tool of a turn that is called through another one: its name, schema and mostly a description."""
        return cls(str(tool["name"]), str(tool.get("description") or ""), cast("Schema", tool["schema"]))

    @property
    def line(self) -> str:
        """The tool in one line."""
        does = " ".join(self.description.split())
        return f"- {self.name}({', '.join(_fields(self.schema, self._shared, 0))})" + (f": {does}" if does else "")

    @property
    def details(self) -> list[str]:
        """What there is to say about its single arguments."""
        inside = not self.name.startswith("mcp__")  # hz's own few tools; a found server's would take a page
        return [
            f"    {name}: {' '.join(str(field['description']).split())}"
            for name, field in _all_properties(self.schema, inside=inside)
            if field.get("description")
        ]

    @property
    def arguments(self) -> list[tuple[str, str, bool, str]]:
        """Each argument: its name, its kind, whether a call needs it, and what there is to say about it."""
        needed = set(cast("list[str]", self.schema.get("required") or []))
        return [
            (name, _kind(field, self._shared, 0), name in needed, str(field.get("description") or ""))
            for name, field in _properties(self.schema).items()
        ]

    @property
    def whole(self) -> str:
        """Everything about the tool."""
        return "\n".join([self.line, *self.details])

    @property
    def _shared(self) -> Schema:
        return cast("Schema", self.schema.get("$defs", {}))


def tool_lines(tools: Iterable[ToolWords]) -> str:
    """The tools for a model to read, one line for each at first."""
    return "\n".join(tool.line if tool.name.startswith(BRIEF) else tool.whole for tool in tools)


def through_use_tool(offered: Iterable[Mapping[str, Any]]) -> str:
    """What the instructions of a turn say of the tools that are called through another one."""
    says = "The host runs these for you; call each through use_tool, with its name and its arguments:\n"
    return says + tool_lines(map(ToolWords.listed, offered))


def details_tool(tools: Iterable[ToolWords]) -> "list[Tool[Any]]":
    """The tool that tells the rest about one of `tools`, if any has more to say than its line."""
    from pydantic_ai import Tool  # noqa: PLC0415 - only a turn needs the engine

    more = {tool.name: tool for tool in tools if tool.name.startswith(BRIEF) and tool.details}
    if not more:
        return []

    def tool_details(name: str) -> str:
        found = more.get(name)
        return found.whole if found is not None else "There is no more to say about it than its line."

    says = f"What the arguments of a tool named {BRIEF}* mean, if its line leaves you in doubt."
    return [Tool(tool_details, name=DETAILS, description=says)]


def _all_properties(schema: Schema, *, inside: bool, of: str = "") -> Iterator[tuple[str, Schema]]:
    """Its arguments by name, and with `inside` the ones inside them, like `heinzels.task`.

    Yields:
        A name and what the schema says of it.
    """
    for name, field in _properties(schema).items():
        yield f"{of}{name}", field
        within = cast("Schema", field.get("items") or {}) if field.get("type") == "array" else field
        if inside:
            yield from _all_properties(within, inside=True, of=f"{of}{name}.")


def _properties(schema: Schema) -> dict[str, Schema]:
    return cast("dict[str, Schema]", schema.get("properties") or {})


def _fields(schema: Schema, shared: Schema, depth: int) -> list[str]:
    needed = set(cast("list[str]", schema.get("required") or []))
    return [
        f"{name}{'' if name in needed else '?'}: {_kind(field, shared, depth)}"
        for name, field in _properties(schema).items()
    ]


def _kind(schema: Schema, shared: Schema, depth: int) -> str:  # noqa: PLR0911 - one line for each way a schema says it
    """The kind of one value, like `"a"|"b"`, `integer 5-1440`, `string[]` or `{name: string}`."""
    if "$ref" in schema:
        name = str(schema["$ref"]).rsplit("/", 1)[-1]
        return _kind(cast("Schema", shared.get(name, {})), shared, depth + 1) if depth < _DEEP else "object"
    if "const" in schema:
        return json.dumps(schema["const"], ensure_ascii=False)
    if "enum" in schema:
        return "|".join(json.dumps(value, ensure_ascii=False) for value in schema["enum"])
    for several in ("anyOf", "oneOf", "allOf"):
        if several in schema:
            # That a value may also be null says no more than the question mark after its name.
            kinds = [_kind(each, shared, depth) for each in schema[several] if each.get("type") != "null"]
            return "|".join(dict.fromkeys(kinds)) or "any"
    match schema.get("type"):
        case "array":
            items = _kind(cast("Schema", schema.get("items") or {}), shared, depth)
            return f"({items})[]" if "|" in items else f"{items}[]"
        case "integer" | "number" as number:
            low, high = schema.get("minimum"), schema.get("maximum")
            return number if low is None or high is None else f"{number} {low}-{high}"
        case str(kind) if kind != "object":
            return kind
        case list():
            return "|".join(str(kind) for kind in cast("list[object]", schema["type"]) if kind != "null")
        case _:
            return _object(schema, shared, depth)


def _object(schema: Schema, shared: Schema, depth: int) -> str:
    if _properties(schema):
        return "{" + ", ".join(_fields(schema, shared, depth + 1)) + "}" if depth < _DEEP else "object"
    values = schema.get("additionalProperties")
    if isinstance(values, dict) and values:
        return "{[name]: " + _kind(cast("Schema", values), shared, depth + 1) + "}"
    return "object" if schema.get("type") == "object" else "any"
