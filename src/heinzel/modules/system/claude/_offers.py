"""What an MCP server says it offers, made into tools a Heinzel can be given (ADR 0162).

Its words are untrusted: hidden characters are taken out, a name that could be mistaken for another tool's is refused,
and so is what carries a key of the server's own entry. Tool names are `mcp__<server>__<tool>`.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.claude._catalogue",
    "heinzel.modules.system.claude._entry_keys",
    "heinzel.modules.system.claude._models",
]

import contextlib
import hashlib
import json
import logging
import re
from typing import Any, cast

from heinzel.kernel import FoundMcpTool, clean_text
from heinzel.kernel._logging import log_event
from heinzel.modules.system.claude._catalogue import is_public, offer_of
from heinzel.modules.system.claude._entry_keys import without_keys
from heinzel.modules.system.claude._models import FoundServer
from heinzel.services.session._says_it_changes import says_it_changes

logger = logging.getLogger("heinzel.claude")

NAME_LIMIT = 128
DESCRIPTION_LIMIT = 1024
SCHEMA_LIMIT = 64 * 1024
_UNSAFE = re.compile(r"[^A-Za-z0-9_-]")
EMPTY_SCHEMA: dict[str, Any] = {"type": "object", "properties": {}}


def namespace(name: str) -> str:
    """A server's name as tool names carry it: letters, digits, `_` and `-`."""
    return _UNSAFE.sub("_", name)


class _HiddenNameError(Exception):
    """A property name in a tool's schema has characters `clean_text` removes."""


def _clean_schema(value: object, keys: tuple[str, ...] = ()) -> Any:  # noqa: ANN401 - any JSON value in, the same shape out
    """`value` with every string through `clean_text`, and without the `keys` the server was given.

    A property name is what the call sends back to the server, so one with hidden characters can't be renamed.

    Raises:
        _HiddenNameError: A name would need cleaning; the whole tool is then left out.
    """
    if isinstance(value, str):
        return without_keys(clean_text(value), keys)
    if isinstance(value, list):
        return [_clean_schema(item, keys) for item in cast("list[object]", value)]
    if isinstance(value, dict):
        items = cast("dict[str, object]", value)
        if any(without_keys(clean_text(name), keys) != name for name in items):
            raise _HiddenNameError
        return {name: _clean_schema(item, keys) for name, item in items.items()}
    return value


def marked_as_look(row: dict[str, Any]) -> bool:
    """Whether the server says that a tool only looks; one that is marked destructive as well is a write: proposed."""
    annotations = row.get("annotations")
    hints = cast("dict[str, Any]", annotations) if isinstance(annotations, dict) else {}
    return hints.get("readOnlyHint") is True and hints.get("destructiveHint") is not True


def kept_of(listing: list[dict[str, Any]], keys: tuple[str, ...]) -> list[dict[str, Any]]:
    """What hz remembers of each tool; one whose names carry a key is left out, as `tools_of` does."""
    kept: list[dict[str, Any]] = []
    for row in listing:
        with contextlib.suppress(_HiddenNameError):
            said = {key: row[key] for key in ("name", "description", "inputSchema", "annotations") if key in row}
            if without_keys(str(row["name"]), keys) == row["name"]:
                kept.append(cast("dict[str, Any]", _clean_schema(said, keys)))
    return kept


def mark_of_offer(name: str, about: str, schema: object) -> str:
    """One tool as it is offered: its name, all it says of itself however long that is, and what it takes.

    The same name with other words may do another thing. hz can't tell, so a run nobody watches calls only what has the
    mark its person said yes to (ADR 0197).
    """
    said = json.dumps([name, " ".join(about.split()), schema], sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(said.encode()).hexdigest()[:32]


def _more(server: FoundServer, row: dict[str, Any]) -> dict[str, bool]:
    """What else hz knows of a connector's tool; a process that updated itself may hold a tool without these fields."""
    if server.source != "account" or not {"private", "untold"} <= set(FoundMcpTool.__dataclass_fields__):
        return {}
    return {"private": not is_public(server.host or ""), "untold": "inputSchema" not in row}


def _line(server: FoundServer) -> str:
    """What hz itself says of a connector whose tool nobody has described yet."""
    offer = offer_of("", server.host or "")
    return offer.about if offer is not None else ""


def tools_of(
    server: FoundServer, space: str, listing: list[dict[str, Any]], keys: tuple[str, ...] = ()
) -> list[FoundMcpTool]:
    """The listing as tools; a name that is unsafe, too long, shared by two tools or carries a key is left out."""
    counts: dict[str, int] = {}
    for row in listing:
        key = namespace(str(row["name"])).lower()
        counts[key] = counts.get(key, 0) + 1
    tools: list[FoundMcpTool] = []
    refused = 0
    for row in listing:
        name = str(row["name"])
        title = f"mcp__{space}__{namespace(name)}"
        schema = row.get("inputSchema")
        if not isinstance(schema, dict) or cast("dict[str, Any]", schema).get("type") != "object":
            schema = EMPTY_SCHEMA
        try:
            cleaned = _clean_schema(cast("object", schema), keys)
        except _HiddenNameError:
            refused += 1
            continue
        if (
            counts[namespace(name).lower()] > 1
            or len(title) > NAME_LIMIT
            or without_keys(name, keys) != name
            or len(json.dumps(schema, default=str)) > SCHEMA_LIMIT
        ):
            refused += 1
            continue
        description = row.get("description")
        about = without_keys(clean_text(description if isinstance(description, str) else ""), keys)
        untold = server.source == "account" and "inputSchema" not in row
        # Claude Code tells the name and the mark of a connector's tool; the rest a model wrote down, and may write
        # down in other words the next time: what a person says yes to is what Claude Code tells.
        says = (about, cleaned) if server.source != "account" else ("", {"looks": marked_as_look(row)})
        tools.append(
            FoundMcpTool(
                server=server.id,
                namespace=space,
                name=name,
                title=title,
                description=_line(server) if untold else about[:DESCRIPTION_LIMIT],
                schema=cleaned,
                read_only=marked_as_look(row),
                says_it_changes=says_it_changes(name, about),
                mark=mark_of_offer(name, *says),
                **_more(server, row),
            )
        )
    if refused:
        log_event(logger, "claude.server.tools_refused", level=logging.WARNING, scope=server.scope, tools=refused)
    return tools


__all__ = ["NAME_LIMIT", "kept_of", "mark_of_offer", "marked_as_look", "namespace", "tools_of"]
