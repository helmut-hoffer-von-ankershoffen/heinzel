"""Which heads an operation reaches, its CLI words, its input schema, and the tools the stdio MCP server serves.

The rules a head applies to an operation's own declaration; they need no kernel type. `heinzel.kernel._exposure`
stays the published path: every class and function keeps it as its `__module__` and is re-exported there, and a module
loaded fresh beneath a process that held the published module serves that resident namespace.
"""

import inspect
from dataclasses import dataclass
from typing import TYPE_CHECKING, Annotated, Any, Protocol, get_args, get_origin

from pydantic import Field, TypeAdapter, create_model
from pydantic.fields import FieldInfo

from heinzel.spec._published import publish_namespace as _publish_namespace

MCP_STDIO = "mcp-stdio"
"""An operation's `heads` entry for MCP over stdio only: the client started the server as you, while streamable HTTP
MCP (head `mcp-http`) has no authentication, so whatever can reach its port could call it (ADR 0047)."""
MCP_HTTP = "mcp-http"
API_PRIVATE = "api-private"


def restricts(heads: frozenset[str] | None, head: str) -> bool:
    """Whether `heads` leaves `head` out. `mcp` in `heads` covers both MCP transports, `mcp-stdio` only stdio."""
    if heads is None or head in heads:
        return False
    if head == API_PRIVATE:
        return "api" not in heads
    if head == MCP_HTTP:
        return "mcp" not in heads
    if head == "mcp":
        return MCP_STDIO not in heads
    return True


_CHAT_PATH = ("system", "runner", "chat")


def command_words(path: tuple[str, ...]) -> tuple[str, ...]:
    """The words of an operation's CLI command, `hz chat ...` for the chat's (mounted at the top level only)."""
    return ("chat", *path[len(_CHAT_PATH) :]) if path[: len(_CHAT_PATH)] == _CHAT_PATH else path


if TYPE_CHECKING:  # a type only: the published module defines no class a resident process lacks

    class _Schemed(Protocol):
        """An exposed operation as far as its input schema needs it."""

        @property
        def name(self) -> str:
            """The flat name, the schema's title."""
            ...

        @property
        def parameters(self) -> tuple[inspect.Parameter, ...]:
            """The parameters a caller supplies."""
            ...


def input_schema(item: "_Schemed") -> dict[str, Any]:
    """The JSON Schema of what a caller supplies: the MCP tool's input schema, the REST request's shape.

    One model from the public parameters, each with its `Field(description=...)`, so every head and the documentation
    describe an operation's input the same way.
    """
    fields: dict[str, Any] = {}
    for parameter in item.parameters:
        annotation = parameter.annotation
        metadata = get_args(annotation)[1:] if get_origin(annotation) is Annotated else ()
        info = next((m for m in metadata if isinstance(m, FieldInfo)), None)
        description = info.description if info is not None else None
        default = ... if parameter.default is inspect.Parameter.empty else parameter.default
        fields[parameter.name] = (annotation, Field(default, description=description))
    model = create_model(item.name, **fields)
    return TypeAdapter(model).json_schema(mode="validation")


@dataclass(frozen=True, slots=True)
class ServedTool:
    """A tool as an MCP client sees it."""

    name: str
    description: str
    input_schema: dict[str, Any]
    read_only: bool


class ServedTools:
    """The tools the stdio MCP server lists. A head binds it; modules read it without importing a head."""

    def tools(self) -> dict[str, ServedTool]:
        """The served tools by name, aliases included, in the order the server lists them.

        Raises:
            NotImplementedError: Always; the head's subclass answers.
        """
        raise NotImplementedError


# The kernel path stays the home of every class and function (pickles, resident processes).
_publish_namespace(globals(), "heinzel.kernel._exposure")
