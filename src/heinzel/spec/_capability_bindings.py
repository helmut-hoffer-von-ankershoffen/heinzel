"""The declarations of capability bindings (ADR 0028, 0055, 0161): the `[capabilities]` settings, who asks, the matrix.

`heinzel.kernel._bindings` stays the published path: every class and function keeps it as its `__module__` and is
re-exported there. Kernel-free declarations only; the runtime that binds adapters and hands out handles is in
`heinzel.services.core._capabilities` and `heinzel.services.core._capability_routing`.
"""

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any, ClassVar, Literal, cast

from pydantic import Field, field_validator, model_validator

from heinzel.spec._capability_types import (
    NO_ADAPTER,
    Mode,
    Requirement,
)
from heinzel.spec._config import ModuleSettings
from heinzel.spec._lets import ProviderLet
from heinzel.spec._published import publish_namespace as _publish_namespace

CAPABILITIES_SECTION = "capabilities"
RequesterKind = Literal["module", "operation", "job"]
How = Literal["configured", "automatic", "default", "off", "unbound"]
"""How a capability got its adapter (ADR 0055): a configured binding; the only installed adapter, chosen
automatically while nothing is configured; the core's default; `off`, configured to `none`; or none at all."""
HOWS: tuple[How, ...] = ("configured", "automatic", "default", "off", "unbound")


def _options(capability: str, *, multiple: bool = False) -> dict[str, Any]:
    """The JSON Schema extra of a binding: its values are the installed adapters of `capability`, or `none`.

    The web head resolves the source into a list to choose from, so no binding is ever typed (ADR 0055); a capability
    several adapters may serve at once (ADR 0161) is a list of switches instead.
    """
    options: dict[str, Any] = {"source": "adapters", "capability": capability, "none": NO_ADAPTER}
    if multiple:
        options["multiple"] = True
    return {"x-options": options}


def _names(value: object) -> object:
    """A binding to several adapters as a list of names: from a list, or a comma-separated string (`a,b`).

    Raises:
        ValueError: If `none` is listed with adapters.
    """
    if isinstance(value, str) and "," in value:
        value = value.split(",")
    if isinstance(value, (list, tuple)):
        names = [str(item).strip() for item in cast("Iterable[object]", value)]
        names = list(dict.fromkeys(name for name in names if name))
        if NO_ADAPTER in names and len(names) > 1:
            msg = f"{NO_ADAPTER!r} binds nothing; it can't be listed with adapters ({', '.join(names)})"
            raise ValueError(msg)
        return names
    return value


class CapabilitySettings(ModuleSettings):
    """Which adapter serves each capability: the `[capabilities]` table or `HZ_CAPABILITIES__<CAPABILITY>` variables.

    Keys are capability names with `_` or `-` (`code_host` or `code-host`); values are adapter names, as
    `hz system capability list` shows them, or `none` for no adapter at all. While a capability has no binding, the
    only installed adapter that provides it serves it automatically, else the core's default if it has one, else
    nobody (ADR 0055); an adapter registered with `automatic=False` serves only once it is bound. A project `hz.toml`
    can't bind: only the site, user and `HZ_CONFIG` files and the environment can.
    """

    section_title: ClassVar[str | None] = "Which connector serves what"  # the heading in Settings

    agent_runner: str | None = Field(
        default="claude-code",
        title="Agent runner",
        description=(
            "What runs drafts and chats: Claude Code (the default), your own command, or a runner a plugin brings."
        ),
        json_schema_extra=_options("agent-runner"),
    )
    ai_access: str | None = Field(
        default="claude-code",
        title="AI access",
        description="How Heinzelmännchen reaches AI: Claude Code (the default), your company's AI "
        "gateway, Pydantic AI, or a way a plugin brings.",
        json_schema_extra=_options("ai-access"),
    )
    calendar: str | None = Field(
        default=None,
        title="Calendar",
        description="The connector that reads your calendar, such as Google.",
        json_schema_extra=_options("calendar"),
    )
    chat: str | None = Field(
        default=None,
        title="Chat",
        description="The connector for team chat, such as Slack.",
        json_schema_extra=_options("chat"),
    )
    code_host: str | None = Field(
        default=None,
        title="Code host",
        description="The connector for pull requests and code, such as GitHub.",
        json_schema_extra=_options("code-host"),
    )
    directory: str | None = Field(
        default="one-on-ones",
        title="Directory",
        description=(
            "Who reports to whom: guessed from recurring one-on-ones in your calendar (the default, each "
            "guess for you to confirm), or read from a directory a plugin connects."
        ),
        json_schema_extra=_options("directory"),
    )
    documents: str | list[str] | None = Field(
        default=None,
        title="Documents",
        description="The connectors for documents and pages, such as Google Docs and Confluence; switch on several.",
        json_schema_extra=_options("documents", multiple=True),
    )
    mail: str | list[str] | None = Field(
        default=None,
        title="Mail",
        description="The connectors that read your mail, such as Google and a mailbox elsewhere; switch on several.",
        json_schema_extra=_options("mail", multiple=True),
    )
    meetings: str | None = Field(
        default=None,
        title="Meetings",
        description="The connector for meeting summaries, such as Zoom.",
        json_schema_extra=_options("meetings"),
    )
    tracker: str | None = Field(
        default=None,
        title="Tracker",
        description="The connector for issues, such as GitHub or Jira.",
        json_schema_extra=_options("tracker"),
    )
    team_graph: str | None = Field(
        default="hz-graph",
        title="Team graph",
        description=(
            "What draws your team's graph: the built-in graph of your team's contracts and telemetry (the "
            "default), or one a plugin brings."
        ),
        json_schema_extra=_options("team-graph"),
    )
    files: str | None = Field(
        default=None,
        title="Files",
        description="Where a Heinzel finds, makes and changes your files, such as Google Drive.",
        json_schema_extra=_options("files"),
    )
    web_search: str | None = Field(
        default=None,
        title="Web search",
        description=(
            "Who searches the web for your Heinzels, such as Brave Search. Without a service, or without its key, the "
            "search of their own AI does it."
        ),
        json_schema_extra=_options("web-search"),
    )
    local_model: str | None = Field(
        default=None,
        title="Model on this Mac",
        description=(
            "The open model that runs on this computer, such as the one of the plugin On this Mac. Without one, or "
            "until it is downloaded, Apple's model or simple rules do its work."
        ),
        json_schema_extra=_options("local-model"),
    )

    ignored_in_project: ClassVar[frozenset[str]] = frozenset(
        {
            "agent_runner",
            "ai_access",
            "calendar",
            "chat",
            "code_host",
            "directory",
            "documents",
            "files",
            "local_model",
            "mail",
            "meetings",
            "team_graph",
            "tracker",
            "web_search",
        }
    )

    @model_validator(mode="before")
    @classmethod
    def _dashes(cls, data: Any) -> Any:  # noqa: ANN401 - raw settings input
        if isinstance(data, Mapping):
            return {str(key).replace("-", "_"): value for key, value in cast("Mapping[str, Any]", data).items()}
        return data  # pragma: no cover - pydantic-settings always passes a mapping

    @field_validator("documents", "mail", mode="before")
    @classmethod
    def _several(cls, value: object) -> object:
        return _names(value)

    def bound(self, capability: str) -> str | None:
        """The adapter configured or defaulted for `capability`, or None; `none` and an empty value are None.

        Of several adapters (ADR 0161), the first: the default, where a call that names no item goes. Doesn't choose
        automatically: that needs the installed adapters, which `Capabilities.binding` knows.
        """
        names = self.bound_all(capability)
        return names[0] if names else None

    def bound_all(self, capability: str) -> tuple[str, ...]:
        """Every adapter configured or defaulted for `capability`, the default first; empty for none (ADR 0161)."""
        value = cast("str | list[str] | None", getattr(self, capability.replace("-", "_"), None))
        values = value if isinstance(value, list) else [value]
        return tuple(name for name in values if name is not None and name not in {"", NO_ADAPTER})

    def configured(self, capability: str) -> bool:
        """Whether a configuration file or variable sets `capability`, to an adapter or to `none`."""
        return capability.replace("-", "_") in self.model_fields_set

    @classmethod
    def unknown(cls, keys: Iterable[str]) -> list[str]:
        """The `keys` of the `[capabilities]` table that name no capability, e.g. typos."""
        return sorted(key for key in keys if key.replace("-", "_") not in cls.model_fields)

    def defaulted(self, capability: str) -> bool:
        """Whether `capability` would be bound by the core's default, because no configuration or variable sets it."""
        field = capability.replace("-", "_")
        default = type(self).model_fields[field].default if field in type(self).model_fields else None
        return default is not None and not self.configured(capability)


@dataclass(frozen=True, slots=True)
class Requester:
    """Who asks for capabilities: an operation, a job, or a module for its services, info and health providers."""

    module: str
    """Qualified name of the module."""
    kind: RequesterKind
    name: str
    """The operation or job name; the module's own name for module-level requirements."""
    requires: tuple[Requirement, ...]
    """What it declared itself."""
    inherited: tuple[Requirement, ...] = ()
    """What its module declared, which it may use too (read modes only)."""
    publishes: bool = False
    """Whether it is a publish operation (`read_only=False`), the only kind that gets `write`."""
    optional: bool = False
    """Whether it does without its own requirements when nothing serves them (an optional operation): an unmet one
    is no doctor finding, and its injected handle refuses only when called."""
    health_feature: str = ""
    """Health-only metadata: the feature flag or switch the requester's own requirements belong to."""
    serves: tuple[tuple[str, str], ...] = ()
    """For a module that only provides adapters, the (capability, adapter) pairs it provides: its requirements are
    needed only while one of them serves someone."""

    health_on_demand: bool = False
    """Health-only metadata; never relaxes the requester's execution authority."""

    inspects: tuple[Requirement, ...] = ()
    """Separate inventory authority, consulted only by adapter enumeration, never bound handle injection."""

    data: str = ""
    """Health-only metadata: the kind of the person's data an operation is for (ADR 0193). Who asks for it hears what
    is missing, so a computer without the connector is no doctor finding."""

    @property
    def label(self) -> str:
        """How messages and the matrix name it: `digest` for the module, `digest weekly` for an operation or job."""
        return self.module if self.kind == "module" else f"{self.module} {self.name}"

    def grant(self, capability: str) -> tuple[Requirement | None, frozenset[Mode]]:
        """The requirement that applies to `capability` and the modes this requester gets from it."""
        found = [r for r in (*self.requires, *self.inherited) if r.capability == capability]
        if not found:
            return None, frozenset()
        declared = frozenset[Mode]().union(*(r.modes for r in found))
        modes = declared if self.publishes else declared - {"write"}
        pin = next((r.adapter for r in found if r.adapter), None)
        return Requirement(capability, declared, pin), modes


@dataclass(frozen=True, slots=True)
class Adapter:
    """A registered adapter: the module advertising it, its distribution and its declaration."""

    module: str
    distribution: str
    let: ProviderLet


@dataclass(frozen=True, slots=True)
class CapabilityUse:
    """One row of the matrix: who needs which capability in which modes, through which adapter and hosts."""

    requester: str
    """Who declared it: a module, or `<module> <operation or job>`."""
    kind: RequesterKind
    requirement: str
    """As declared, e.g. `documents:read` or `github:tracker:read`."""
    capability: str
    modes: tuple[Mode, ...]
    adapter: str | None
    """The adapter that serves it: the pinned or bound one, or the one in `setting`; None if none can."""
    hosts: tuple[str, ...]
    """Hosts that adapter reaches, declared or read from its settings; empty if unknown, or none serves."""
    problem: str | None
    """Why the requirement is unmet; None when it is met."""
    optional: bool = False
    """Whether the requester does without it when it is unmet, so that is no doctor finding."""
    health_on_demand: bool = False
    """Whether this own unpinned requirement permits health-only explicit deferral."""
    setting: str | None = None
    """The module's own setting that names the adapter, e.g. `suggest.tracker`; None if the binding decides."""
    chosen: str | None = None
    """The adapter `setting` names, installed or not; None while it names none."""


class Adapters[P](Mapping[str, P]):
    """Handles on every installed adapter of a capability, by adapter name; ask for `Adapters[AiAccess]` (ADR 0057).

    For the module that owns choosing among a capability's adapters, which lists them all with their status, not just
    the bound one. Injected only into a function whose operation or module declared the capability; read modes only.
    """

    __slots__ = ("_handles",)

    def __init__(self, handles: Mapping[str, object]) -> None:
        """Hold the handles, by adapter name."""
        self._handles = dict(handles)

    def __getitem__(self, name: str) -> P:
        """The handle on the adapter called `name`.

        Raises:
            KeyError: If no installed adapter of the capability has that name.
        """
        return cast("P", self._handles[name])

    def __iter__(self) -> Iterator[str]:
        """The adapter names, sorted."""
        return iter(self._handles)

    def __len__(self) -> int:
        """How many adapters there are."""
        return len(self._handles)

    def __repr__(self) -> str:
        return f"<Adapters {', '.join(self._handles)}>"


# The kernel path stays the home of every class and function (pickles, resident processes).
_publish_namespace(globals(), "heinzel.kernel._bindings")
