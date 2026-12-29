"""Capabilities: named protocols the core defines, with the access mode of every method (ADR 0028).

A requester declares what it needs as a requirement string, `"tracker:read"` or `"documents:read,write"`; an adapter
declares what it provides. Requirements name capabilities, never vendors, so a binding stays swappable; a vendor pin
(`"google-workspace:documents:read"`) is allowed where a plugin truly needs one adapter, and is shown as such.

The declarations of `heinzel.kernel.ai._capabilities`, which stays their published path: `Capability` and `Requirement`
keep it as their `__module__`, a process that holds them there keeps its own classes after a wheel swap, and the
functions read `CAPABILITIES` there at call time when that module is loaded, so setting it on the published path (a
test's `monkeypatch`, a resident generation) still applies. The protocols come from their published paths when those
are loaded, so a registration made after a swap names the protocols the process already holds.
"""

import inspect
import re
import sys
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Final, Literal, cast

from heinzel.spec import _addresses, _calendar, _chat, _code_host, _contacts, _documents, _mail, _meetings, _team_graph
from heinzel.spec._agent_models import AgentRunner
from heinzel.spec._ai_access import AiAccess
from heinzel.spec._ai_model_types import AiModels
from heinzel.spec._calendar_sources import CalendarSources
from heinzel.spec._files import Files
from heinzel.spec._local_model import LocalModel
from heinzel.spec._mail_files import MailFiles
from heinzel.spec._mail_sources import SeveralMails
from heinzel.spec._web_search import WebSearch

_PUBLISHED_MODULE = "heinzel.kernel.ai._capabilities"
_RESIDENT_PATHS = (_PUBLISHED_MODULE,)

Mode = Literal["read", "write"]
MODES: tuple[Mode, ...] = ("read", "write")
NO_ADAPTER = "none"
"""The binding that says a capability is served by nothing, also when an adapter would be chosen automatically
(ADR 0055); no adapter may take the name."""
ADAPTER_NAME = re.compile(r"^[a-z][a-z0-9-]*$")
"""What an adapter pin in a requirement may be; `_ADAPTER` on the published path."""


def _resident[T](contract: type[T]) -> type[T]:
    """Keep a resident class authoritative: a process holding the published path keeps one identity."""
    contract.__module__ = _PUBLISHED_MODULE
    for path in _RESIDENT_PATHS:
        resident = sys.modules.get(path)
        if resident is not None and contract.__name__ in vars(resident):
            return cast("type[T]", vars(resident)[contract.__name__])
    return contract


def _published[T](name: str, default: T) -> T:
    """`name` on the published path when that module is loaded, else `default`: read on every call."""
    published = sys.modules.get(_PUBLISHED_MODULE)
    return default if published is None else cast("T", vars(published).get(name, default))


@_resident
@dataclass(frozen=True, slots=True)
class Capability:
    """A capability: its name in requirements and bindings, its protocol, and the mode each method needs."""

    name: str
    protocol: type[Any]
    summary: str
    methods: Mapping[str, Mode] = field(default_factory=lambda: MappingProxyType({}))
    """The published protocol methods with the mode a handle needs to call each one."""
    optional_reads: Mapping[str, Callable[..., object]] = field(default_factory=lambda: MappingProxyType({}))
    """Read extensions whose absence does not change the published provider contract."""
    checks: Mapping[tuple[str, str], Callable[[str], object]] = field(default_factory=lambda: MappingProxyType({}))
    """Checks of `str` arguments by (method, argument), raising `ValueError`: what a contract's `args` are held to
    before any run, e.g. a mail query's syntax."""
    title: str = ""
    """Its name for people, e.g. `Code host`: what settings and the web app show, without backticks."""
    purpose: str = ""
    """What it is for, in a few plain words after the title, e.g. `pull requests and reviews`."""
    automatic: bool = True
    """Whether its only installed adapter serves it without a binding (ADR 0055). Not for `mail`: reading a mailbox
    is the person's explicit choice, whatever happens to be installed."""

    listed: bool = True
    """Whether Settings and the connector page offer a binding for it. Not for `ai-models`: a person picks AI access,
    and each `ai-models` adapter is one of its options (ADR 0159)."""

    inspection_methods: frozenset[str] = frozenset()
    """Offline inventory methods, never live actions; available only through explicit module inspection grants."""

    optional: frozenset[str] = frozenset()
    """Methods added after adapters shipped (ADR 0160): an adapter that doesn't define one doesn't support it, as if it
    listed it in its `unsupported` attribute (ADR 0159), so it keeps loading."""

    core_only: frozenset[str] = frozenset()
    """Methods only hz itself calls, through its own trusted view (ADR 0160): no requester's handle offers them, in any
    mode, so no operation or playbook can talk to the user in their own direct messages or read their answers."""

    multiple: bool = False
    """Whether several adapters may serve it at once, bound as a list (ADR 0161): the first is the default."""
    routes: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    """With several adapters: each method that acts on one item, with the parameter naming it. A call goes to the
    adapter whose links match the item's URL, that returned the item before, or that the `adapter:id` form names. A
    field of a parameter is written `draft.reply_to`; without a value the first adapter that serves the mode does it."""
    batches: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    """With several adapters: each read of several items at once, with the parameter that lists them (ADR 0200): every
    adapter is asked for its own, and the results stand in the order asked, as a list or by the item's id."""
    ids: frozenset[str] = frozenset()
    """With several adapters: the fields that hold ids no link leads to, in results and what they contain (ADR 0200).
    They leave as `adapter:id`, so a call that names one finds its adapter in any process."""
    ordered_by: str = ""
    """With several adapters: the field their merged lists are sorted by; without one they are taken in turns."""
    fan_out: frozenset[str] = frozenset()
    """With several adapters: read methods that return a list, asked of every adapter at once and merged."""
    grown: Mapping[str, frozenset[str]] = field(default_factory=lambda: MappingProxyType({}))
    """Keyword-only parameters, with a default, that a method gained after adapters shipped (ADR 0178). An adapter
    that doesn't take one still conforms; a call that gives it another value than the default is refused for it."""

    def __post_init__(self) -> None:
        if not self.methods.keys().isdisjoint(self.optional_reads):
            msg = f"Capability {self.name!r} read extensions must differ from published methods"
            raise ValueError(msg)
        if not (self.optional | self.core_only) <= set(self.methods):
            msg = f"Capability {self.name!r} optional and core-only methods must be declared methods"
            raise ValueError(msg)
        if any(self.methods.get(name) != "read" for name in self.inspection_methods):
            msg = f"Capability {self.name!r} inspection methods must be declared read methods"
            raise ValueError(msg)
        if any(self.methods.get(name) != "read" for name in self.fan_out):
            msg = f"Capability {self.name!r} fan-out methods must be declared read methods"
            raise ValueError(msg)
        if not set(self.routes).isdisjoint(self.fan_out) or not set(self.routes) <= set(self.handle_methods):
            msg = f"Capability {self.name!r}: routed and fan-out methods must be distinct declared methods"
            raise ValueError(msg)
        for method, keywords in self.grown.items():
            parameters: Mapping[str, inspect.Parameter] = (
                inspect.signature(getattr(self.protocol, method)).parameters if method in self.methods else {}
            )
            if not keywords or any(
                name not in parameters
                or parameters[name].kind is not inspect.Parameter.KEYWORD_ONLY
                or parameters[name].default is inspect.Parameter.empty
                for name in keywords
            ):
                msg = f"Capability {self.name!r}: {method} grew by keyword-only parameters with a default only"
                raise ValueError(msg)

    @property
    def handle_methods(self) -> Mapping[str, Mode]:
        """Modes available on the scoped handle, including optional reads."""
        return {**self.methods, **dict.fromkeys(self.optional_reads, "read")} if self.optional_reads else self.methods

    @property
    def modes(self) -> frozenset[Mode]:
        """The modes this capability has: `read`, and `write` if any method writes."""
        return frozenset(self.methods.values())


_PROTOCOL_PATHS: Mapping[str, tuple[str, object]] = MappingProxyType(
    {
        "AgentRunner": ("heinzel.kernel.ai._agents", AgentRunner),
        "AiAccess": ("heinzel.kernel.ai._ai", AiAccess),
        "AiModels": ("heinzel.kernel.ai._ai_models", AiModels),
        "CalendarSources": ("heinzel.kernel._calendar_sources", CalendarSources),
        "Calendar": ("heinzel.kernel._protocols", _calendar.Calendar),
        "Chat": ("heinzel.kernel._protocols", _chat.Chat),
        "CodeHost": ("heinzel.kernel._protocols", _code_host.CodeHost),
        "Directory": ("heinzel.kernel._protocols", _contacts.Directory),
        "Documents": ("heinzel.kernel._protocols", _documents.Documents),
        "Mail": ("heinzel.kernel._protocols", _mail.Mail),
        "MailQuery": ("heinzel.kernel._protocols", _mail.MailQuery),
        "Meetings": ("heinzel.kernel._protocols", _meetings.Meetings),
        "TeamGraph": ("heinzel.kernel._protocols", _team_graph.TeamGraph),
        "Tracker": ("heinzel.kernel._protocols", _documents.Tracker),
        "free_busy_people": ("heinzel.kernel._protocols", _addresses.free_busy_people),
    }
)
"""Each protocol and check a capability names, with the published path a process may already hold it at."""


def _held() -> dict[str, Any]:
    """The protocols and checks as the process holds them now: from their published paths when loaded."""
    found: dict[str, Any] = {}
    for name, (path, default) in _PROTOCOL_PATHS.items():
        module = sys.modules.get(path)
        found[name] = default if module is None else vars(module).get(name, default)
    return found


def _held_growth(protocol: object, grown: Mapping[str, frozenset[str]]) -> Mapping[str, frozenset[str]]:
    """`grown`, limited to the keywords `protocol` declares (ADR 0178).

    A process still holding an older protocol after a wheel swap registers the capability as that protocol has it.
    """
    held: dict[str, frozenset[str]] = {}
    for method, keywords in grown.items():
        function = getattr(protocol, method, None)
        parameters: Mapping[str, inspect.Parameter] = (
            inspect.signature(function).parameters if callable(function) else {}
        )
        present = frozenset(
            name
            for name in keywords
            if name in parameters
            and parameters[name].kind is inspect.Parameter.KEYWORD_ONLY
            and parameters[name].default is not inspect.Parameter.empty
        )
        if present:
            held[method] = present
    return MappingProxyType(held)


def _calendar_later(protocol: object) -> dict[str, Mode]:
    """The writes `Calendar` got later, those of them that the one the process holds has.

    An older one held after a wheel swap has fewer. Optional (ADR 0160): an adapter without them keeps loading.
    """
    later = ("set_working_location", "restore_event")
    return dict.fromkeys((name for name in later if callable(getattr(protocol, name, None))), "write")


_CALENDAR_GROWN: Final[Mapping[str, frozenset[str]]] = MappingProxyType(
    {
        "create_event": frozenset({"repeat"}),
        "update_event": frozenset({"series", "all_day", "notes_end"}),
        "cancel_event": frozenset({"series"}),
    }
)
"""What the writes of a calendar learned later (ADR 0248)."""


def _later_reads(sources: object) -> dict[str, Callable[..., object]]:
    """The reads `CalendarSources` got later, those of them that the one the process holds has; an older one doesn't."""
    reads = {name: getattr(sources, name, None) for name in ("event", "has_working_locations")}
    return {name: read for name, read in reads.items() if callable(read)}


def _chat_person(protocol: object) -> dict[str, Mode]:
    """`message_person` as a write, when the `Chat` the process holds has it.

    An older one held after a wheel swap doesn't. Optional and core-only (ADR 0185): an adapter without it keeps
    loading.
    """
    return {"message_person": "write"} if callable(getattr(protocol, "message_person", None)) else {}


def _capabilities(held: Mapping[str, Any]) -> Mapping[str, Capability]:
    """Every capability the core defines, by name, over the protocols in `held`."""
    return MappingProxyType(
        {
            capability.name: capability
            for capability in (
                Capability(
                    name="agent-runner",
                    title="Agent runner",
                    purpose="what runs a Heinzelmännchen's turn",
                    protocol=held["AgentRunner"],
                    summary="Bounded agent sessions with read-only tools, reporting draft, tool calls and cost.",
                    methods=MappingProxyType({"run": "read"}),
                ),
                Capability(
                    name="ai-access",
                    protocol=held["AiAccess"],
                    summary="How hz reaches AI: whether an option is there and signed in, and a cheap live check of "
                    "it.",
                    methods=MappingProxyType({"status": "read", "test": "read", "test_model": "read"}),
                    inspection_methods=frozenset({"status"}),
                    optional=frozenset({"test_model"}),
                ),
                Capability(
                    name="ai-models",
                    title="AI models",
                    purpose="models a plugin reaches its own way, run by hz's own engine",
                    protocol=held["AiModels"],
                    summary="Models a plugin reaches its own way: the models it offers, and a ready Pydantic AI model "
                    "for one, which hz's engine runs; each adapter is also an AI access option of the same name.",
                    methods=MappingProxyType({"models": "read", "model": "read"}),
                    automatic=False,
                    listed=False,
                ),
                Capability(
                    name="calendar",
                    title="Calendar",
                    purpose="where your meetings and free time come from",
                    protocol=held["Calendar"],
                    summary="The user's calendar: events in a window, with attendees and conferencing, free and busy "
                    "times; create, move, cancel and answer events, and set the working location, through publish "
                    "operations.",
                    methods=MappingProxyType(
                        {
                            "events": "read",
                            "free_busy": "read",
                            "create_event": "write",
                            "update_event": "write",
                            "cancel_event": "write",
                            "respond": "write",
                            **_calendar_later(held["Calendar"]),
                        }
                    ),
                    optional_reads=MappingProxyType(
                        {
                            "calendars": held["CalendarSources"].calendars,
                            "events_for": held["CalendarSources"].events_for,
                            **_later_reads(held["CalendarSources"]),
                        }
                    ),
                    checks=MappingProxyType({("free_busy", "people"): held["free_busy_people"]}),
                    optional=frozenset(_calendar_later(held["Calendar"])),
                    grown=_held_growth(held["Calendar"], _CALENDAR_GROWN),
                ),
                Capability(
                    name="chat",
                    title="Chat",
                    purpose="the channels your team talks in",
                    protocol=held["Chat"],
                    summary="Channels people talk in: read their messages; post through publish operations; notify "
                    "and ask the user in their own direct messages (ADR 0160).",
                    methods=MappingProxyType(
                        {
                            "messages": "read",
                            "post": "write",
                            "notify_self": "write",
                            "ask_self": "write",
                            **_chat_person(held["Chat"]),
                        }
                    ),
                    optional=frozenset({"notify_self", "ask_self", *_chat_person(held["Chat"])}),
                    core_only=frozenset({"notify_self", "ask_self", *_chat_person(held["Chat"])}),
                ),
                Capability(
                    name="code-host",
                    title="Code host",
                    purpose="pull requests and reviews",
                    protocol=held["CodeHost"],
                    summary="Repositories and their merged pull requests on a code host.",
                    methods=MappingProxyType({"merged_pull_requests": "read"}),
                ),
                Capability(
                    name="directory",
                    title="Directory",
                    purpose="who people are and who reports to whom",
                    protocol=held["Directory"],
                    summary="Who people are and who reports to whom: a directory of record, or guesses from 1:1s.",
                    methods=MappingProxyType({"person": "read", "reports": "read"}),
                ),
                Capability(
                    name="documents",
                    title="Documents",
                    purpose="the pages and docs you read and update",
                    protocol=held["Documents"],
                    summary="Documents: read their text and search them; replace a marked section through publish "
                    "operations. Several connectors may serve it at once.",
                    methods=MappingProxyType({"read": "read", "replace_section": "write", "search": "read"}),
                    multiple=True,
                    routes=MappingProxyType({"read": "ref", "replace_section": "ref"}),
                    fan_out=frozenset({"search"}),
                    optional=frozenset({"search"}),
                ),
                Capability(
                    name="files",
                    title="Files",
                    purpose="your files in the cloud, which a Heinzel finds, makes and changes for you",
                    protocol=Files,
                    summary="A person's files in the cloud: find, read, make, change, move, trash and bring back. "
                    "Nothing is deleted for good or shared.",
                    methods=MappingProxyType(
                        {
                            "find": "read",
                            "look": "read",
                            "content": "read",
                            "make": "write",
                            "change": "write",
                            "trash": "write",
                            "untrash": "write",
                        }
                    ),
                ),
                Capability(
                    name="mail",
                    automatic=False,
                    title="Mail",
                    purpose="the mailbox messages and meeting summaries come from",
                    protocol=held["Mail"],
                    summary="A mailbox the user reads: messages in a window by sender, subject or label, their text "
                    "and conversations; drafts, sending a draft and filing through publish operations. Several "
                    "connectors may serve it at once.",
                    methods=MappingProxyType(
                        {
                            "messages": "read",
                            "read": "read",
                            "thread": "read",
                            "draft": "read",
                            "create_draft": "write",
                            "send_draft": "write",
                            "relabel": "write",
                        }
                    ),
                    optional_reads=MappingProxyType(
                        {
                            "read_several": SeveralMails.read_several,
                            "attachments": MailFiles.attachments,
                            "attachment": MailFiles.attachment,
                        }
                    ),
                    multiple=True,
                    routes=MappingProxyType(
                        {
                            "read": "message",
                            "thread": "thread",
                            "draft": "draft",
                            "create_draft": "draft.reply_to",
                            "send_draft": "draft",
                            "relabel": "thread",
                            "attachment": "message",
                        }
                    ),
                    batches=MappingProxyType({"read_several": "messages", "attachments": "messages"}),
                    fan_out=frozenset({"messages"}),
                    ids=frozenset({"id", "thread"}),
                    ordered_by="received_at",
                    checks=MappingProxyType({("messages", "query"): held["MailQuery"].parse}),
                ),
                Capability(
                    name="meetings",
                    title="Meetings",
                    purpose="the meetings you took part in and their transcripts",
                    protocol=held["Meetings"],
                    summary="Meetings the user took part in, and their transcripts.",
                    methods=MappingProxyType({"ended": "read", "transcripts": "read", "transcript": "read"}),
                ),
                Capability(
                    name="team-graph",
                    title="Team graph",
                    purpose="how your team's promises flow and where they wait",
                    protocol=held["TeamGraph"],
                    summary="The team's graph of kept promises: artifacts, Heinzelmännchen and where the flow waits.",
                    methods=MappingProxyType({"snapshot": "read"}),
                ),
                Capability(
                    name="tracker",
                    title="Tracker",
                    purpose="issues and tickets",
                    protocol=held["Tracker"],
                    summary="Issues in an issue tracker: reading what changed; creating, claiming, moving, commenting "
                    "on, attaching to and closing issues through publish operations.",
                    methods=MappingProxyType(
                        {
                            "issues_updated": "read",
                            "create": "write",
                            "claim": "write",
                            "transition": "write",
                            "note": "write",
                            "attach": "write",
                            "close": "write",
                        }
                    ),
                    grown=_held_growth(held["Tracker"], {"create": frozenset({"fields"})}),
                ),
                Capability(
                    name="web-search",
                    title="Web search",
                    purpose="who searches the web for your Heinzels",
                    protocol=WebSearch,
                    summary="A service that searches the web: titles, addresses and passages for a few words. hz keeps "
                    "none of them after the answer they were for.",
                    methods=MappingProxyType({"service": "read", "search": "read"}),
                ),
                Capability(
                    name="local-model",
                    title="Model on this Mac",
                    purpose="which open model works on this Mac",
                    protocol=LocalModel,
                    summary="An open model that runs on this computer without a network: headings, sorting, short "
                    "summaries. The person downloads it with one press and can remove it again.",
                    methods=MappingProxyType({"now": "read", "ask": "read", "fetch": "write", "remove": "write"}),
                ),
            )
        }
    )


_BUILT_OVER = _held()
CAPABILITIES: Mapping[str, Capability] = _capabilities(_BUILT_OVER)
"""Every capability the core defines, by name."""


def registered_capabilities() -> Mapping[str, Capability]:
    """`CAPABILITIES`, or a table over the protocols the process holds now when a swap left it others.

    The published path registers this: a fresh load after a resident generation took over its protocols names those.
    """
    held = _held()
    if all(held[name] is _BUILT_OVER[name] for name in _PROTOCOL_PATHS):
        return CAPABILITIES
    return _capabilities(held)


def declared_unsupported(adapter: object, capability: Capability) -> frozenset[str]:
    """The methods of `capability` an adapter (class or instance) declares it doesn't support (ADR 0159).

    Read from its `unsupported` attribute, an iterable of method names; anything that isn't a method of the capability,
    or an attribute that isn't such an iterable, counts as nothing declared. An optional method the adapter doesn't
    define counts as declared too (ADR 0160).
    """
    absent = frozenset(name for name in capability.optional if not callable(getattr(adapter, name, None)))
    declared: object = getattr(adapter, "unsupported", ())
    if isinstance(declared, str | bytes) or not isinstance(declared, Iterable):
        return absent
    return absent | frozenset(name for name in cast("Iterable[object]", declared) if name in capability.handle_methods)  # type: ignore[misc]


def grown_keywords(capability: Capability, method: str) -> frozenset[str]:
    """The keywords `method` of `capability` grew by (ADR 0178); none for a capability declared before there were."""
    grown: Mapping[str, frozenset[str]] = getattr(capability, "grown", {})
    return grown.get(method, frozenset())


def older(expected: list[str], actual: list[str], grown: frozenset[str]) -> list[str]:
    """`expected`, parameters as `name` or `name=default`, without the `grown` ones `actual` leaves out (ADR 0178)."""
    names = {entry.partition("=")[0] for entry in actual}
    return [entry for entry in expected if (name := entry.partition("=")[0]) not in grown or name in names]


def capability_of(protocol: Any) -> Capability | None:  # noqa: ANN401 - any annotation
    """The capability whose protocol is `protocol`, or None."""
    return next((c for c in _published("CAPABILITIES", CAPABILITIES).values() if c.protocol is protocol), None)


@_resident
@dataclass(frozen=True, slots=True)
class Requirement:
    """A capability someone needs, in which modes, optionally pinned to one adapter."""

    capability: str
    modes: frozenset[Mode]
    adapter: str | None = None
    """A vendor pin: only this adapter will do, whatever is bound."""

    def __str__(self) -> str:
        """The requirement as it is written: `documents:read,write`, `google-workspace:documents:read`."""
        modes = ",".join(mode for mode in MODES if mode in self.modes)
        return f"{self.adapter}:{self.capability}:{modes}" if self.adapter else f"{self.capability}:{modes}"

    @classmethod
    def parse(cls, text: str) -> "Requirement":
        """Read a requirement string: `<capability>:<modes>` or `<adapter>:<capability>:<modes>`.

        Raises:
            ValueError: If the capability is unknown, a mode is missing or unknown, or the capability lacks the mode.
        """
        parts = text.strip().split(":")
        if len(parts) not in {2, 3}:
            msg = f"Requirement {text!r} must read `<capability>:<modes>`, e.g. `tracker:read` or `documents:read`"
            raise ValueError(msg)
        adapter = parts[0] if len(parts) == 3 else None  # noqa: PLR2004 - adapter, capability, modes
        name, modes_text = parts[-2], parts[-1]
        if adapter is not None and not _published("_ADAPTER", ADAPTER_NAME).fullmatch(adapter):
            msg = f"Requirement {text!r}: adapter {adapter!r} must match {_published('_ADAPTER', ADAPTER_NAME).pattern}"
            raise ValueError(msg)
        capabilities = _published("CAPABILITIES", CAPABILITIES)
        capability = capabilities.get(name)
        if capability is None:
            msg = f"Requirement {text!r}: unknown capability {name!r}; known: {', '.join(sorted(capabilities))}"
            raise ValueError(msg)
        words = [word.strip() for word in modes_text.split(",") if word.strip()]
        if not words or any(word not in MODES for word in words):
            msg = f"Requirement {text!r}: modes must be `read`, `write` or `read,write`"
            raise ValueError(msg)
        modes: frozenset[Mode] = frozenset(cast("Mode", word) for word in words)
        if missing := modes - capability.modes:
            msg = f"Requirement {text!r}: {name} has no {', '.join(sorted(missing))} mode"
            raise ValueError(msg)
        return cls(capability=name, modes=modes, adapter=adapter)


def parse_requirements(requires: Iterable[str]) -> tuple[Requirement, ...]:
    """Parse requirement strings, merging the modes of repeated capabilities.

    Raises:
        ValueError: If a requirement is malformed, or one capability is pinned to two adapters.
    """
    requirement_type = _published("Requirement", Requirement)
    merged: dict[str, Requirement] = {}
    for text in requires:
        requirement = requirement_type.parse(text)
        earlier = merged.get(requirement.capability)
        if earlier is not None:
            if earlier.adapter != requirement.adapter:
                msg = f"Requirement {text!r} conflicts with {earlier}: one adapter per capability"
                raise ValueError(msg)
            requirement = requirement_type(requirement.capability, earlier.modes | requirement.modes, earlier.adapter)
        merged[requirement.capability] = requirement
    return tuple(merged.values())


for _function in (declared_unsupported, capability_of, parse_requirements):
    _function.__module__ = _PUBLISHED_MODULE

__all__ = [
    "ADAPTER_NAME",
    "CAPABILITIES",
    "MODES",
    "NO_ADAPTER",
    "Capability",
    "Mode",
    "Requirement",
    "capability_of",
    "declared_unsupported",
    "grown_keywords",
    "older",
    "parse_requirements",
    "registered_capabilities",
]
