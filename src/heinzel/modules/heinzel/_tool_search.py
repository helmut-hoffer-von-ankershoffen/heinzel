"""A Heinzel finds the tools of its Connectors by searching, instead of getting all of them in every request (ADR 0215).

The tools of MCP servers are deferred: the model gets one search tool of hz's own, and what it finds is there for the
rest of the turn. With many tools of places those of the plugins are deferred too; a few of them stay loaded. So are
hz's own tools that need a connector nobody has connected: they can do nothing, and one that is in sight is called
before the one that has the answer. The search is BM25 over what hz knows already, with no AI and no network; the same
words give the same order every time. A description is a stranger's text: only its beginning counts, and saying a word
again adds nothing.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import asyncio
import contextlib
import hashlib
import json
import math
import os
import re
import unicodedata
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from itertools import takewhile
from typing import TYPE_CHECKING, Any, Final, Literal, cast

from heinzel import HeinzelError
from heinzel.kernel import ChatTool, FoundTool, TurnTool
from heinzel.services.session._data_guard import kinds_behind
from heinzel.services.session._data_heard import note_stranger
from heinzel.services.session._unserved import unserved
from heinzel.spec._private_data import DataRights

if TYPE_CHECKING:
    from pydantic_ai import Tool
    from pydantic_ai.tools import ToolDefinition

MANY_TOOLS: Final = 10
"""With more tools of places than this the plugins' are searched too, not only the servers'."""
MANY_TOKENS: Final = 10_000
"""So are fewer that cost more than about this much in every request."""
FOUND: Final = 5
"""How many tools fit the words of one search at most."""
HANDED: Final = 10
"""How many it hands over at most, with those that belong to them."""
SWITCH: Final = "HZ_TOOL_SEARCH"
"""For trials in a throwaway installation: `all` loads every tool, `search` searches a plugin's few, too."""
NAME_ROOM: Final = 64
"""How long a tool's name may be for every AI; OpenAI refuses a longer one."""
SEARCH_DESCRIPTION: Final = (
    "Find tools of your person's Connectors (their services and apps: mail, calendar, weather, files and whatever else "
    "they connected). Those tools are not loaded until you find them; search before you say that you can't do "
    "something or that something is not connected, for another one may know it, and also when a question is about one "
    "of them and you think you know the answer, for theirs may be newer. What you find can be called for the rest of "
    "this turn."
)
NOT_CONNECTED: Final = "Not connected: it can do nothing until your person connects {title} under Connectors."
"""How the description of a tool begins that needs what nobody has connected."""
STEP: Final = "mcp__hz__tool_search"
"""What a search goes by in the turn's record: `hz:tool-search`."""
SEARCH_TOOL: Final = "search_tools"
"""The name Pydantic AI gives the search tool."""
CANT_TELL: Final = (
    "What this tool takes could not be read now: Claude did not answer. Don't call it; tell the person to try again."
)
_ASKED: Final = 60
"""How much of what was searched for the person's record keeps."""
QUERY_DESCRIPTION: Final = (
    "A few words for what you need, in English whatever language your person writes, e.g. 'weather forecast' or "
    "'send message'. One entry for each different thing."
)
_ABOUT: Final = 300
_PLACE: Final = 60
_NAME_WORDS: Final = 8
_PARAMETERS: Final = 20
_K1: Final = 1.2
_B: Final = 0.75
_WEAK: Final = 0.3
"""A hit that scores less than this share of the best one is not handed over."""
_ENDINGS: Final = (
    ("ies", "y"),
    ("sses", "ss"),
    ("ches", "ch"),
    ("shes", "sh"),
    ("xes", "x"),
    ("ing", ""),
    ("s", ""),
)
_SHARED: Final = 40
"""So long a beginning that two tools of a place share says nothing to tell them apart."""
_NAMED: Final = 40
"""How many Connectors, and how much of each name, the search tool's own description names."""
_WEIGHTS: Final = (("name", 3.0), ("place", 2.0), ("about", 1.0), ("parameters", 0.5))
_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+|[^\W_A-Za-z0-9]+")
_SKIPPED: Final = """a an and are at be by can do for from get have i in is it me my of on or please show the this
to what when where which with you your aber am auf aus bei bitte das dem den der die du ein eine einen er es fur ich im
ist kann mal mein meine meinen mir mit nach und vom von was wie wo zu zum zur"""
_STOP: Final = frozenset(_SKIPPED.split())
_GERMAN: Final[Mapping[str, str]] = {
    "anruf": "call",
    "aufgabe": "task",
    "bild": "image picture photo",
    "brief": "letter",
    "buch": "book",
    "bucher": "book",
    "datei": "file",
    "dokument": "document",
    "erinnerung": "reminder",
    "fahrt": "ride trip",
    "flug": "flight",
    "foto": "photo image",
    "kalender": "calendar event",
    "kontakt": "contact",
    "lied": "song music",
    "liste": "list",
    "losche": "delete",
    "loschen": "delete",
    "mail": "email message",
    "mails": "email message",
    "nachricht": "message",
    "nachrichten": "message news",
    "notiz": "note",
    "ordner": "folder",
    "rechnung": "invoice bill",
    "reise": "travel trip",
    "schick": "send",
    "schicke": "send",
    "schicken": "send",
    "schreibe": "write create",
    "schreiben": "write create",
    "seite": "page",
    "suche": "search find",
    "suchen": "search find",
    "tabelle": "sheet table spreadsheet",
    "termin": "event meeting calendar",
    "termine": "event meeting calendar",
    "treffen": "meeting",
    "ubersetze": "translate",
    "wetter": "weather forecast",
    "zahlung": "payment",
    "zug": "train",
}
"""A German word of a person's question finds English tools, should the query not be in English."""


@dataclass(frozen=True, slots=True)
class Searchable:
    """What the search knows of one tool."""

    name: str
    """The name the model calls it by."""
    place: str
    """The plugin or MCP server it belongs to."""
    description: str = ""
    parameters: tuple[str, ...] = ()
    line: str = ""
    """What hz itself says of the whole place, for a tool that nobody has described yet."""


def switch() -> Literal["auto", "all", "search"]:
    """What the trial switch says."""
    said = os.environ.get(SWITCH, "").strip().lower()
    return "all" if said == "all" else "search" if said == "search" else "auto"


def tokens_of(name: str, description: str, schema: Mapping[str, Any]) -> int:
    """About what one tool costs in every request that carries it: four characters are one token."""
    return (len(name) + len(description) + len(json.dumps(schema, ensure_ascii=False, default=str))) // 4


def too_many(costs: Sequence[int]) -> bool:
    """Whether tools with these `costs` are too many to be in every request."""
    return len(costs) > MANY_TOOLS or sum(costs) > MANY_TOKENS


def _words(text: str) -> list[str]:
    plain = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    found: list[str] = []
    for raw in _WORD.findall(plain):
        word = raw.casefold()
        for ending, instead in _ENDINGS:  # near enough for tool names: queries, searches, events, searching
            if len(word) > len(ending) + 2 and word.endswith(ending) and not word.endswith("ss"):
                word = word.removesuffix(ending) + instead
                break
        found.append(word)
    return found


def _asked(queries: Iterable[str]) -> list[str]:
    """The words of the queries, German ones also in English, each once."""
    said: dict[str, None] = {}
    for query in queries:
        plain = "".join(c for c in unicodedata.normalize("NFKD", query.casefold()) if not unicodedata.combining(c))
        for raw in re.findall(r"\w+", plain):
            if raw in _STOP:
                continue
            for word in _words(f"{raw} {_GERMAN.get(raw, '')}"):
                said[word] = None
    return list(said)


def _alike(one: str, other: str) -> int:
    """How long a beginning two texts share."""
    return sum(1 for _ in takewhile(lambda pair: pair[0] == pair[1], zip(one, other, strict=False)))


def _own_words(tools: Sequence[Searchable]) -> list[str]:
    """Each description without the beginning it shares with another tool of its place.

    Some servers start every description with the same long note; what tells their tools apart comes after it.
    """
    places: dict[str, list[str]] = {}
    for tool in tools:
        places.setdefault(tool.place, []).append(tool.description)
    for said in places.values():
        said.sort()
    told: list[str] = []
    for tool in tools:
        said = places[tool.place]
        at = said.index(tool.description)
        near = [*said[max(0, at - 1) : at], *said[at + 1 : at + 2]]
        shared = max((_alike(tool.description, other) for other in near), default=0)
        told.append(tool.description[shared:] if shared >= _SHARED else tool.description)
    return told


class ToolIndex:
    """BM25 over the tools of places; a word counts once for each field it stands in."""

    def __init__(self, tools: Sequence[Searchable]) -> None:
        """Index `tools`."""
        self._names: list[str] = []
        self._places = {tool.name: tool.place for tool in tools}
        self._weights: list[dict[str, float]] = []
        for tool, about in zip(tools, _own_words(tools), strict=True):
            fields = {
                "name": _words(tool.name.removeprefix("mcp__").replace("__", " "))[:_NAME_WORDS],
                "place": _words(tool.place[:_PLACE]),
                "about": _words(f"{about[:_ABOUT]} {tool.line}"),
                "parameters": [word for each in tool.parameters[:_PARAMETERS] for word in _words(each[:_PLACE])],
            }
            weights: dict[str, float] = {}
            for part, weight in _WEIGHTS:
                for word in set(fields[part]):
                    weights[word] = weights.get(word, 0.0) + weight
            self._names.append(tool.name)
            self._weights.append(weights)
        self._in = Counter(word for weights in self._weights for word in weights)
        self._average = sum(map(len, self._weights)) / max(1, len(self._weights))

    def search(self, queries: Sequence[str], limit: int = FOUND, among: Collection[str] | None = None) -> list[str]:
        """The names of the best tools for `queries`, best first; none when no word fits.

        `among`: only these are looked at, also for how well the best one fits.
        """
        scored = [
            (score, name) for score, name in self._scored(queries) if score < 0 and (among is None or name in among)
        ]
        return [name for score, name in scored[:limit] if score <= scored[0][0] * _WEAK]

    def beside(self, hits: Sequence[str], queries: Sequence[str], among: Collection[str]) -> list[str]:
        """What belongs to `hits`: the other tools `among` those of their places, best first.

        One tool of a server often gives only numbers, and another one opens them. A model that is not told of the
        second one says that there is no such thing. A place that the queries name comes before the others.
        """
        asked = _asked(queries)
        places = {self._places[name] for name in hits}
        named = {place for place in places if set(_words(place[:_PLACE])).issubset(asked)}
        ranked = [name for _, name in self._scored(queries) if name in among and name not in hits]
        return [name for some in (named, places - named) for name in ranked if self._places[name] in some]

    def _scored(self, queries: Sequence[str]) -> list[tuple[float, str]]:
        """Every tool, the best first; the lower its number, the better it fits, and 0 is not at all."""
        asked, total = _asked(queries), len(self._names)
        scored: list[tuple[float, str]] = []
        for name, weights in zip(self._names, self._weights, strict=True):
            length = _K1 * (1 - _B + _B * len(weights) / max(1.0, self._average))
            score = sum(
                math.log(1 + (total - self._in[word] + 0.5) / (self._in[word] + 0.5))
                * weights[word]
                * (_K1 + 1)
                / (weights[word] + length)
                for word in asked
                if word in weights
            )
            scored.append((-score, name))
        return sorted(scored)


Run = Callable[[str, Callable[[], object], str], object]
"""`run(step, work, about)` does one step of the turn and records it."""


def _short(name: str) -> str:
    """`name`, or one that every AI takes, told apart by its digest."""
    if len(name) <= NAME_ROOM:
        return name
    return f"{name[: NAME_ROOM - 9]}_{hashlib.sha256(name.encode()).hexdigest()[:8]}"


def _place_of(tool: object) -> str | None:
    """The Connector a tool belongs to; None for hz's own, which are always loaded."""
    if isinstance(tool, FoundTool):
        return tool.found.namespace
    if isinstance(tool, ChatTool) and tool.kind == "operation" and not tool.item.record.origin.builtin:
        return str(tool.item.record.qualname)
    return None


def _lacks(tool: ChatTool) -> str:
    """What `tool` needs and nobody has connected, as a person calls it; empty when a call can do its work.

    An optional operation does without, but not a read of the person's data: that is refused (`read_data`).
    """
    if tool.kind != "operation":
        return ""
    operation, module = tool.item.operation, tool.item.record.module
    kinds, requires = kinds_behind(operation, module.lets)
    does_without = operation.optional and not (tool.rights is not None and kinds)
    return "" if does_without else unserved(tool.kernel, requires, module.name)


def _not_connected(tools: Iterable[TurnTool]) -> dict[str, str]:
    """Hz's own tools that can do nothing yet, by name, each with what is missing as a person calls it."""
    own = (tool for tool in tools if isinstance(tool, ChatTool) and _place_of(tool) is None)
    return {tool.name: title for tool in own if (title := _lacks(tool))}


@dataclass(slots=True)
class Places:
    """The tools of a turn's Connectors, when they are to be searched or all loaded instead of the MCP gateway."""

    found: list[FoundTool]
    """Every MCP server's tools, which the turn did not have before."""
    deferred: bool
    """Whether they are searched; else all are in every request, which only the trial switch asks for."""
    gateway: bool
    """Whether the gateway stays too, for a server whose tools hz could not list."""
    rights: DataRights | None
    plugins: bool = True
    """Whether the plugins' tools are searched as well; a few of them stay loaded, for they are nobody else's words."""
    missing: Mapping[str, str] = field(default_factory=dict[str, str])
    """hz's own tools that need what nobody has connected, each with its title; they are found, never loaded."""
    learn: Callable[[], None] = lambda: None
    """Asks, beside the turn, what servers offer that hz has not listed; a search begins with it, not a question."""

    def take(self, tools: "Sequence[tuple[TurnTool, Tool[Any]]]", run: Run) -> tuple[list[Any], set[str]]:
        """Defer the tools of places among `tools`; the search capability, and the names of those that only read."""
        docs: list[Searchable] = []
        servers: set[str] = set()
        reads: set[str] = set()
        useless: set[str] = set()
        untold: dict[str, tuple[FoundTool, Tool[Any]]] = {}
        for own, tool in tools:
            title = self.missing.get(own.name) if isinstance(own, ChatTool) else None
            place = title or _place_of(own)
            if place is None or not (title or self.plugins or isinstance(own, FoundTool)):
                continue
            tool.name = _short(tool.name)
            tool.defer_loading = self.deferred
            if own.read_only:
                reads.add(tool.name)
            if isinstance(own, FoundTool):
                servers.add(tool.name)
                if own.untold:
                    untold[tool.name] = (own, tool)
            if title:
                tool.description = f"{NOT_CONNECTED.format(title=title)} {tool.description}"
                useless.add(tool.name)
            takes = own.schema().get("properties")
            untold_yet = tool.name in untold
            about, line = ("", own.description) if untold_yet else (own.description, "")
            docs.append(Searchable(tool.name, place, about, tuple(takes or ()), line))
        if not self.deferred:
            if servers:
                note_stranger(self.rights, "server")  # their own words stand in every request
            return [], reads
        connected = sorted({doc.place[:_NAMED] for doc in docs if doc.name not in useless})
        about = f"{SEARCH_DESCRIPTION} Connected now: {', '.join(connected[:_NAMED]) or 'nothing'}."
        # What is missing is said by the tool that is found: named here, a model said so and did not search.
        found = _capability(ToolIndex(docs), about, servers, _Fit(reads, useless, untold), self.rights, run, self.learn)
        return [found], reads | {SEARCH_TOOL}


def places_of(
    tools: Sequence[TurnTool],
    found: list[FoundTool],
    names: Callable[[], list[str]],
    rights: DataRights | None,
) -> Places | None:
    """What a chat turn does with its Connectors; None when there is no server hz could list, and few plugins."""
    of_places = [tool for tool in [*tools, *found] if _place_of(tool) is not None]
    how = switch()
    missing = _not_connected(tools) if how != "all" else {}
    costs = [tokens_of(tool.name, tool.description, tool.schema()) for tool in of_places]
    many = how != "auto" or too_many(costs)
    if not (missing or (of_places if many else found)):
        return None
    unlisted = set(names()) - {tool.found.namespace for tool in found}
    return Places(found, how != "all", bool(unlisted), rights, many, missing)


@dataclass(frozen=True, slots=True)
class _Fit:
    """What the search knows of the tools beside their words."""

    reads: set[str]
    useless: set[str]
    """Those that need what nobody has connected: behind all others, and never beside one."""
    untold: "dict[str, tuple[FoundTool, Tool[Any]]]" = field(default_factory=dict[str, Any])
    """Those of which hz knows only the names; what they are for and what they take is found out at a hit."""

    def told(self, hits: list[str]) -> list[str]:
        """Those of `hits` a model can call: what is missing is asked for now, the best first.

        One whose form can't be read is left out. If nothing else is left, the best one stays and says so itself.
        """
        new = [name for name in hits if name in self.untold]
        if not new:
            return hits
        servers = self.untold[new[0]][0].servers
        with contextlib.suppress(HeinzelError):
            servers.learn([self.untold[name][0].found for name in new])
        for name in new:
            own, tool = self.untold[name]
            known = replace(own, found=servers.told(own.found))
            if not known.untold:
                tool.description = known.description
                tool.function_schema.json_schema = known.schema()
                del self.untold[name]
        left = [name for name in hits if name not in self.untold]
        if not left:
            self.untold[new[0]][1].description = CANT_TELL
        return left or new[:1]

    def best(self, index: ToolIndex, queries: Sequence[str], offered: set[str]) -> list[str]:
        """The few of `offered` that fit and are handed over: what works first, and room for one that is missing.

        Both are looked for by themselves: one that nobody has connected may fit best, and would hide those that work.
        """
        missing = index.search(queries, FOUND, offered & self.useless)
        works = index.search(queries, FOUND - bool(missing), offered - self.useless)
        return [*works, *missing][:FOUND]


def _capability(  # noqa: PLR0913, PLR0917 - what is searched, and for whose turn
    index: ToolIndex,
    about_it: str,
    servers: set[str],
    fit: _Fit,
    rights: DataRights | None,
    run: Run,
    learn: Callable[[], None],
) -> Any:  # noqa: ANN401 - Pydantic AI's capability, imported lazily
    """Pydantic AI's tool search with hz's own ranking; beside what fits, those that read and belong to it.

    On Anthropic's API the deferred tools go with `defer_loading` and a hit is a `tool_reference` block, so the prompt
    cache holds; where a model has no such thing, what was found is added to the next request.
    """
    from pydantic_ai.capabilities import ToolSearch  # noqa: PLC0415 - only a turn that searches needs it

    async def search(_context: object, queries: Sequence[str], tools: "Sequence[ToolDefinition]") -> list[str]:
        def look() -> object:
            learn()
            offered = {tool.name for tool in tools}
            hits = fit.best(index, queries, offered)
            hits = [*hits, *index.beside(hits, queries, (fit.reads - fit.useless) & offered)][:HANDED]
            hits = fit.told(hits)
            if servers.intersection(hits):
                note_stranger(rights, "server")  # what a server says of its tools reaches the model now
            return hits

        about = " ".join(", ".join(queries).split())
        about = "".join(c for c in about if c.isprintable())
        about = about if len(about) <= _ASKED else about[: _ASKED - 1].rstrip() + "…"
        hits = await asyncio.to_thread(run, STEP, look, about)
        return [str(name) for name in cast("list[object]", hits)] if isinstance(hits, list) else []

    return ToolSearch(
        strategy=search,
        max_results=HANDED,
        tool_description=about_it,
        parameter_description=QUERY_DESCRIPTION,
    )
