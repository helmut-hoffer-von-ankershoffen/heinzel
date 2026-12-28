"""What a Heinzel can use in its chat, by place: hz's own ones first, then every connected server (ADR 0162).

A person thinks of "my calendar" and "Slack", never of forty tool names. So this names the places with how much each
of them can do, and the single things only for the place somebody opened. It asks a connected server for its tools only
then; a list of all places starts nothing.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._data_rights",
    "heinzel.modules.heinzel._direct_tools",
]

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Final, Literal

from pydantic import Field

from heinzel import clean_text
from heinzel.kernel import ChatTool, FoundMcpServers, Kernel
from heinzel.modules.heinzel._data_rights import TurnDataRights
from heinzel.modules.heinzel._direct_tools import turn_toolbox
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.services.session._data_guard import kinds_behind
from heinzel.spec._agent_write_policy import declared_agent_writes
from heinzel.spec._model import BaseModel
from heinzel.spec._private_data import DataKind

if TYPE_CHECKING:
    from heinzel import CurrentUser
    from heinzel.modules.heinzel._session_crud import SessionCrud

Does = Literal["reads", "asks", "acts"]
"""It only looks, it asks before each change, or it may change something by itself."""
HZ: Final = "hz"
"""Everything of hz itself, as one place: how it stands, its settings, its people."""
OWN: Final[Mapping[str, str]] = {
    "system.ui.browser": "browser",
    "ui.browser": "browser",
    "calendar": "calendar",
    "mail": "mail",
    "tracker": "work-items",
    "documents": "documents",
    "document": "documents",
    "heinzel": "heinzels",
    "team": "team",
    "org": "team",
}
"""The place of each of hz's modules, for what reads none of the person's data; a plugin's module is one of its own."""
_MOST: Final = 500
_WORDS: Final = 160


class ToolWork(BaseModel):
    """One thing a Heinzel can do at a place."""

    title: str = Field(description="What it does, in one sentence.")
    does: Does = Field(description="Whether it only looks, asks before each change, or changes something by itself.")


class ChatToolPlace(BaseModel):
    """A place a Heinzel can use, such as a calendar, the browser or a connected server."""

    place: str = Field(description="The place, as `--place` takes it.")
    title: str | None = Field(description="Its name, when it isn't one of hz's own places.")
    data: DataKind | None = Field(description="The kind of your data there, which it asks for before the first look.")
    connected: bool = Field(description="Whether it is a server you connected, and not a part of hz.")
    count: int | None = Field(description="How many things it can do there; none when that isn't known yet.")
    does: Does | None = Field(description="The most it does there; none for a connected server that wasn't asked yet.")
    tools: list[ToolWork] = Field(description="The single things; only for the place that was asked for.")


class ChatToolPlaces(BaseModel):
    """What a Heinzel can use in its chat."""

    session_id: SessionId = Field(description="The Heinzel.")
    places: list[ChatToolPlace] = Field(description="The places, hz's own first.")


def _does(tool: "ChatTool") -> Does:
    if tool.read_only:
        return "reads"
    return "acts" if "direct" in declared_agent_writes(tool.item.operation) else "asks"


def _title(summary: str) -> str:
    """The first thing a summary says; what stands in brackets or after a semicolon is meant for the AI."""
    words = re.sub(r"\s*\([^()]*\)", "", clean_text(summary)).split("; ")[0].rstrip(". ")
    return words if len(words) <= _WORDS else words[: _WORDS - 1].rstrip() + "…"


def _place(qualname: str) -> str:
    found = next((OWN[name] for name in OWN if qualname == name or qualname.startswith(f"{name}.")), None)
    return found or (HZ if qualname.split(".", maxsplit=1)[0] in _HZ else qualname.split(".", maxsplit=1)[0])


def _most(works: Iterable[ToolWork]) -> Does:
    did = Counter(work.does for work in works)
    return "acts" if did["acts"] else "asks" if did["asks"] else "reads"


def _own(tools: "Iterable[ChatTool]", wanted: str) -> list[ChatToolPlace]:
    works: dict[str, list[ToolWork]] = {}
    data: dict[str, DataKind] = {}
    for tool in tools:
        kinds = kinds_behind(tool.item.operation, tool.item.record.module.lets)[0]
        place = kinds[0] if kinds else _place(tool.item.record.qualname)
        works.setdefault(place, []).append(ToolWork(title=_title(tool.item.operation.summary), does=_does(tool)))
        if kinds:
            data[place] = kinds[0]
    return [
        ChatToolPlace(
            place=place,
            title=None if place in _NAMED else place,
            data=data.get(place),
            connected=False,
            count=len(found),
            does=_most(found),
            tools=found if place == wanted else [],
        )
        for place, found in works.items()
    ]


def _servers(kernel: Kernel, wanted: str) -> list[ChatToolPlace]:
    if not kernel.provides(FoundMcpServers):
        return []
    service = kernel.resolve(FoundMcpServers)
    rows = service.diagnostics()
    known = {row.namespace: row for row in rows or [] if row.enabled}
    places: list[ChatToolPlace] = []
    for name in known or service.names():
        works = [
            ToolWork(
                title=_title((tool.description or tool.name).strip().split("\n")[0].split(". ")[0]),
                does="reads" if tool.read_only else "asks",
            )
            for tool in (service.tools_for(name)[:_MOST] if f"{SERVER}{name}" == wanted else [])
        ]
        row = known.get(name)
        places.append(
            ChatToolPlace(
                place=f"{SERVER}{name}",
                title=clean_text(getattr(row, "title", None) or name)[:_WORDS],
                data=None,
                connected=True,
                count=len(works) if works else getattr(row, "known_tool_count", None),
                does=_most(works) if works else None,
                tools=works,
            )
        )
    return sorted(places, key=lambda each: (each.title or "").lower())


def tool_places(
    kernel: Kernel, current: "CurrentUser", crud: "SessionCrud", session: str, wanted: str = ""
) -> ChatToolPlaces:
    """Every place the next message's turn could use, with the single things of the one that is `wanted`."""
    crud.repository.control_read(session)  # it is this person's Heinzel, or this fails
    rights = TurnDataRights(current, crud.repository, session, "", attended=True)
    toolbox = turn_toolbox(kernel, session, crud.repository.principal_id, attended=True, rights=rights)
    own = [tool for tool in toolbox.tools if isinstance(tool, ChatTool)] if toolbox is not None else []
    return ChatToolPlaces(session_id=session, places=[*_own(own, wanted), *_servers(kernel, wanted)])


SERVER: Final = "mcp:"
"""How a connected server's place begins, as in a yes for a Heinzel's jobs: it never passes for one of hz's own."""
_HZ: Final = frozenset({"system", "ai", "graph", "suggest", "telemetry", "ui", "work"})
_NAMED: Final = frozenset({*OWN.values(), "messages", HZ})
"""The places the page has words of its own for."""
