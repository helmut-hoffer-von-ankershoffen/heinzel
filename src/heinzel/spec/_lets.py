"""Lets: the typed declarations a module advertises to the kernel.

Each head picks the kinds of lets it understands. The CLI head turns every `OperationLet` into a command; an MCP head
would turn the same operations into tools and a REST head into endpoints, without the modules changing.

The declarations of `heinzel.kernel._lets` and `heinzel.kernel._spec`, which stay their published paths: every class
keeps its path as its `__module__`, and a process that holds a class there keeps its own after a wheel swap. The
checks read `schedule_problem`, `host_of`, `settings_parameters`, `NAME_PATTERN`, `CRON_ALIASES`, `AUDIENCES`,
`AGENT_WRITES`, `ByArguments`, `CAPABILITIES`, `MODES` and `NO_ADAPTER` on `heinzel.kernel._lets` at call time when it
is loaded, so setting one there (a test's `monkeypatch`) still applies.
"""

import inspect
import ipaddress
import re
import sys
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, Literal, cast, get_args
from urllib.parse import urlsplit

import pluggy
from rich.console import RenderableType

from heinzel.spec._agent_write_policy import AGENT_WRITES, AgentWrites, ByArguments
from heinzel.spec._basic_lets import Let, published_let
from heinzel.spec._capability_types import CAPABILITIES, MODES, NO_ADAPTER, Mode, Requirement
from heinzel.spec._config import ModuleSettings
from heinzel.spec._private_data import DataKind, data_problem
from heinzel.spec._signatures import whole_signature

_PUBLISHED_MODULE = "heinzel.kernel._lets"
_HOOKS_MODULE = "heinzel.kernel._spec"


def _published[T](name: str, default: T) -> T:
    """`name` on the published path when that module is loaded, else `default`: read on every call."""
    published = sys.modules.get(_PUBLISHED_MODULE)
    return default if published is None else cast("T", vars(published).get(name, default))


Audience = Literal["everyday", "expert"]
"""Who an operation is for: `everyday` is the small surface newcomers see, `expert` everything else (ADR 0041)."""
AUDIENCES: frozenset[str] = frozenset(get_args(Audience))
Consent = Literal["confirm", "click"]
"""How the app asks before a plugin view's write: `confirm` (a dialog) or `click` (saves on the click; ADR 0186)."""
CONSENTS: frozenset[str] = frozenset(get_args(Consent))
REMOVAL = re.compile(
    r"(?:^|[-_])(?:re|un)?(?:delete|remove|uninstall|erase|purge|destroy|wipe|drop|clear|reset|trash|revoke|overwrite|"
    r"send|publish|post|pay|mail|email|share|upload|buy|cancel|discard|transfer|notif(?:y|ie)|submit|subscribe|forget|"
    r"archive)s?[0-9]*(?:[-_]|$)"
)
"""A word anywhere in an operation's name that says it removes something or reaches others: never saved on a click.

Words split on `-` or `_` and may carry a `re`/`un` prefix, a plural `s` or trailing digits (`send_mail`, `resend`,
`unpublish`, `send2`). A click operation's name must match `CLICK_NAME`, so no other spelling slips past.
"""
CLICK_NAME = re.compile(r"^[a-z][a-z0-9_-]*$")
"""Names of `consent="click"` operations: lowercase words joined by `-` or `_` (no camelCase, dots or spaces)."""


NAME_PATTERN = re.compile(r"^[a-z][a-z0-9-]*$")
"""Names of modules, jobs and credentials: lowercase words joined by dashes."""
CRON_ALIASES = frozenset({"@yearly", "@annually", "@monthly", "@weekly", "@daily", "@midnight", "@hourly"})
CRON_FIELD = re.compile(r"^[0-9A-Za-z*/,?LW#-]+$", re.ASCII)
HOST_NAME = re.compile(
    r"^(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$", re.ASCII
)


def schedule_problem(schedule: str) -> str | None:
    """Why `schedule` isn't the shape of a cron expression, or None: five ASCII fields, or an alias like `@daily`.

    The kernel has no cron library, so it checks only the shape; `hz system daemon` and the workflow module check the
    values. ASCII only: Python reads a fullwidth zero (U+FF10) as a digit, a cron library might too, and nobody means
    it.
    """
    fields = schedule.split()
    cron_aliases = _published("CRON_ALIASES", CRON_ALIASES)
    if schedule in cron_aliases or (len(fields) == 5 and all(map(CRON_FIELD.fullmatch, fields))):  # noqa: PLR2004 - minute hour day month weekday
        return None
    aliases = ", ".join(sorted(cron_aliases))
    return f"schedule {schedule!r} must be five cron fields (minute hour day month weekday) or one of {aliases}"


def host_of(value: str) -> str | None:
    """The host name in `value`, a host name or a URL, lowercased; None if it names no valid host.

    Scheme, user information, port, path, query and fragment are dropped, so a URL with a token in it never reaches
    `hz system info`. Host names are ASCII (the punycode form of an international name); IP addresses are accepted.
    """
    try:
        host = urlsplit(value if "://" in value else f"//{value}").hostname
    except ValueError:  # malformed IPv6 brackets
        return None
    if not host:
        return None
    if ":" in host:
        try:
            return str(ipaddress.IPv6Address(host))
        except ValueError:
            return None
    return host if HOST_NAME.fullmatch(host) else None


def settings_parameters(func: Callable[..., Any]) -> dict[str, type[ModuleSettings]]:
    """The parameters of a function that reads only settings, each with the settings class it is annotated with.

    Raises:
        ValueError: If `func` is a class, takes no parameter, or a parameter is variadic or not annotated with a
            `ModuleSettings` subclass.
    """
    name = getattr(func, "__qualname__", repr(func))
    if isinstance(func, type):
        msg = f"Hosts of an adapter come from a function of its settings, not a class ({name})"
        raise ValueError(msg)  # noqa: TRY004 - a declaration error, like the others raised here
    try:
        parameters = inspect.signature(func, eval_str=True).parameters
    except (NameError, TypeError, ValueError) as exc:
        msg = f"Can't read the parameters of {name}: {exc}"
        raise ValueError(msg) from exc
    found: dict[str, type[ModuleSettings]] = {}
    for parameter in parameters.values():
        annotation = parameter.annotation
        if parameter.kind in {parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD, parameter.POSITIONAL_ONLY} or not (
            isinstance(annotation, type) and issubclass(annotation, ModuleSettings)
        ):
            msg = (
                f"{name} may only take its module's settings, by type (`settings: MySettings`), so that reading "
                f"hosts stays cheap and offline; {parameter.name!r} is not one"
            )
            raise ValueError(msg)
        found[parameter.name] = annotation
    if not found:
        msg = f"{name} takes no settings; give a list of hosts instead"
        raise ValueError(msg)
    return found


@published_let
@dataclass(frozen=True, kw_only=True, slots=True)
class OperationLet(Let):
    """A typed function that every head exposes.

    Parameters are described with `Annotated[T, pydantic.Field(description=...)]`, so each head can derive its own
    interface: CLI arguments and options, an MCP tool schema, a REST request model. Parameters whose type the kernel
    provides (the kernel, settings, services) are injected and never exposed.
    """

    __module__ = _PUBLISHED_MODULE

    func: Callable[..., Any]
    summary: str
    read_only: bool = True
    private: bool = False
    """Requires a trusted call identity; excluded from unauthenticated network heads (ADR 0068)."""
    render: Callable[[Any], RenderableType] | None = None
    """Presentation hint for human-facing heads. Machine-facing heads always use the JSON form of the result."""
    exit_code: Callable[[Any], int] | None = None
    """For heads with exit codes: the code for a result, e.g. non-zero when a health report is DOWN."""
    heads: frozenset[str] | None = None
    """Heads that expose the operation (`"cli"`, `"mcp"`, `"api"`); every head when None."""
    requires: tuple[Requirement, ...] = ()
    """Capabilities the operation asks for by type, besides its module's (ADR 0028); `write` only if not read-only.

    `write` doesn't imply `read`: a publish operation that also reads declares `documents:read,write`."""
    optional: bool = False
    """Whether it does without its own requirements when nothing serves them: it asks `CapabilityView.serves` and
    degrades, so an unmet one is listed in the matrix but isn't a doctor finding, and its handle refuses only when
    called. Read-only operations only (ADR 0028)."""
    health_on_demand: bool = False
    """Health may be neutral while explicitly unbound; runtime requirements stay mandatory (ADR 0130)."""
    health_feature: str = ""
    """Health only: the preview feature its own requirements belong to. They are listed only while it is on, and one
    that is unmet for want of an adapter or a mode is no doctor finding. Runtime checks are unchanged (ADR 0115)."""
    audience: Audience = "expert"
    """Who it is for in heads people browse (CLI help and completion, the web app's navigation): `everyday`
    operations are always listed, `expert` ones only in expert mode (`[hz] expert`). Hidden is never disabled: every
    operation runs when called, and machine heads (MCP, REST) list all of them (ADR 0041)."""
    aliases: tuple[str, ...] = ()
    """Old command paths that still run it for one minor release (`"workflow run"`), hidden from help: the CLI names
    the new command on stderr and MCP keeps the old tool name, marked deprecated (ADR 0051)."""
    agents: AgentWrites | ByArguments | None = None
    """What an agent's call of this write does (ADR 0162): `direct` runs, `approve` waits for the person, `never` is
    the person's own, `propose` is the behaviour before the policy. None, the default, is treated as `propose`.
    As strict as everything the operation can trigger. Write operations only."""
    request_body_limit: int | None = None
    """Maximum JSON request bytes on a private operation's HTTP routes. Opts its normal route into POST."""
    reversible: bool = False
    """The person can undo what it writes (ADR 0186); a claim its author makes, read in review."""
    destructive: bool = False
    """It deletes or removes something (ADR 0186)."""
    consent: Consent = "confirm"
    """How the app asks before a plugin view runs it: `confirm` (a dialog) or `click` (saves on the person's genuine
    click, for a private, reversible, non-destructive write agents never call; ADR 0186)."""
    data: DataKind | None = None
    """The kind of the person's data it reads or changes. The owner's Heinzel is then offered it: a read after the
    person's yes to the kind, a write as a proposal (ADR 0193). None keeps a private operation from every agent."""
    contained: bool = False
    """No text of its arguments leaves hz, except a choice from what hz already holds (ADR 0193). Without it a call
    counts as sending, and a turn nobody watches may not make it once it has read the person's data."""

    @property
    def http_method(self) -> Literal["GET", "POST"]:
        """The normal HTTP method, including private reads with a bounded JSON body."""
        return "GET" if self.read_only and self.request_body_limit is None else "POST"

    def __post_init__(self) -> None:
        """Refuse a read-only operation that declares a write.

        Raises:
            ValueError: If a read-only operation requires a `write` mode or carries an `agents` marker, the marker
                or the audience is unknown, a publish operation is optional, a request body limit is invalid, or
                the kind of data is unknown or not the one of a capability it requires.
        """
        if self.read_only and (writes := [str(r) for r in self.requires if "write" in r.modes]):
            msg = (
                f"Operation {self.name!r} can't require {', '.join(writes)}: writes happen only in publish operations "
                f"(read_only=False)"
            )
            raise ValueError(msg)
        if self.optional and not self.read_only:
            msg = (
                f"Operation {self.name!r} can't make its requirements optional: a publish operation's are checked "
                f"before it runs"
            )
            raise ValueError(msg)
        if self.agents is not None and self.read_only:
            msg = f"Operation {self.name!r} only reads, so it takes no agents= marker; agents run every read"
            raise ValueError(msg)
        agent_writes = _published("AGENT_WRITES", AGENT_WRITES)
        marker = _published("ByArguments", ByArguments)
        if self.agents is not None and not isinstance(self.agents, marker) and self.agents not in agent_writes:
            msg = f"Operation {self.name!r} has agents={self.agents!r}; use one of {', '.join(sorted(agent_writes))}"
            raise ValueError(msg)
        audiences = _published("AUDIENCES", AUDIENCES)
        if self.audience not in audiences:
            msg = f"Operation {self.name!r} has audience {self.audience!r}; use one of {', '.join(sorted(audiences))}"
            raise ValueError(msg)
        if self.request_body_limit is not None and (not self.private or self.request_body_limit <= 0):
            msg = f"Operation {self.name!r} needs a private operation and a positive request body limit."
            raise ValueError(msg)
        if problem := data_problem(self.name, self.data, self.requires):
            raise ValueError(problem)
        self._check_consent()

    def _check_consent(self) -> None:
        """Refuse an unknown consent, and `click` on an operation that doesn't qualify (ADR 0186).

        Raises:
            ValueError: If the consent is unknown, or `click` is declared on a read, a non-private write, a write an
                agent may call, one not declared reversible, a destructive one, one whose name is not lowercase words,
                or one that requires any capability (read or write: mail, chat, a calendar, documents, a model
                provider; anything beyond the plugin's own data). The module's requirements are checked by
                `Module.add`.
        """
        if self.consent not in CONSENTS:
            msg = f"Operation {self.name!r} has consent={self.consent!r}; use one of {', '.join(sorted(CONSENTS))}"
            raise ValueError(msg)
        needs = [str(r) for r in self.requires]
        missing = [
            why
            for why, wrong in (
                ("it only reads", self.read_only),
                ("it isn't private=True", not self.private),
                ('it doesn\'t declare agents="never"', self.agents != "never"),
                ("it isn't declared reversible=True", not self.reversible),
                ("it is declared destructive=True", self.destructive),
                (
                    f"its name isn't lowercase words joined by - or _ ({CLICK_NAME.pattern})",
                    not CLICK_NAME.fullmatch(self.name),
                ),
                ("its name says it removes or sends something", bool(REMOVAL.search(self.name))),
                (
                    f"it requires {', '.join(needs)} (requires=); a click may touch only the plugin's own data",
                    needs,
                ),
            )
            if wrong
        ]
        if self.consent == "click" and missing:
            msg = (
                f'Operation {self.name!r} can\'t save on a click: {"; ".join(missing)}. consent="click" is for a '
                f"small private write the person makes for themselves and can undo"
            )
            raise ValueError(msg)

    def signature(self) -> inspect.Signature:
        """The signature of `func`, with string annotations resolved."""
        return whole_signature(self.func)


@published_let
@dataclass(frozen=True, kw_only=True, slots=True)
class SettingsLet(Let):
    """Settings a module declares: read from its TOML table and `HZ_<MODULE>__*` variables, injected by type."""

    __module__ = _PUBLISHED_MODULE

    model: type[ModuleSettings]


@published_let
class CatchUp(StrEnum):
    """What a job does about schedule slots it missed while the machine slept or was off."""

    __module__ = _PUBLISHED_MODULE

    LATEST = "latest"
    """Run once, for the most recent missed slot."""
    ALL = "all"
    """Run once per missed slot, oldest first."""
    SKIP = "skip"
    """Run only for a slot that fell within the last tick interval; record the missed ones as skipped."""


@published_let
@dataclass(frozen=True, kw_only=True, slots=True)
class JobLet(Let):
    """Work the daemon runs on a schedule (ADR 0020). `func` is injected like an operation and never prints.

    The kernel checks the shape of the cron expression (five fields, or an alias like `@daily`) when the job is
    declared; `hz system daemon` checks the values and computes the slots, since the kernel has no cron library.
    A job has exactly one trigger: `schedule` (cron), `every` (an interval) or `resident` (ADR 0169).
    """

    __module__ = _PUBLISHED_MODULE

    func: Callable[..., Any]
    summary: str
    schedule: str = ""
    """A five-field cron expression in local time, e.g. `0 9 * * MON`; empty for an interval or resident job."""
    every: timedelta | None = None
    """Run at slots this far apart, on a fixed grid from the Unix epoch (ADR 0169)."""
    resident: bool = False
    """Keep one run going: the resident service starts it again whenever it exits (ADR 0169)."""
    max_parallel: int = 1
    """How many runs of this job the resident service runs at once."""
    overlap: Literal["skip", "queue"] = "skip"
    """A due slot while `max_parallel` runs are going: `skip` records it as skipped, `queue` runs it after them."""
    scope: Literal["personal"] = "personal"
    """`personal` jobs run on their owner's daemon; team jobs follow with the shared state repository."""
    timeout: timedelta = timedelta(minutes=15)
    retries: int = 0
    """How often a failing run is retried within the same tick."""
    catch_up: CatchUp = CatchUp.LATEST
    idempotency: Callable[[datetime], str] | None = None
    """The key of the run for a schedule slot; `<job>@<slot>` when None. A slot with a rendered key never reruns."""
    run_for_slot: Callable[[datetime], Any] | None = None
    """Optional slot-aware execution for compiled jobs; the daemon passes the intended scheduled time."""
    scheduled_only: bool = False
    """Refuse a manual wake when a job is authorized only for its scheduled slots."""
    max_tick_interval: timedelta | None = None
    """Reject scheduled dispatch if the actual daemon cadence is too slow for this job."""
    requires: tuple[Requirement, ...] = ()
    """Capabilities the job asks for by type, besides its module's (ADR 0028); always read-only."""

    def _check_trigger(self) -> None:
        """Refuse a job without exactly one valid trigger (ADR 0169).

        Raises:
            ValueError: If the trigger, its interval, `max_parallel` or `overlap` is invalid.
        """
        if sum([bool(self.schedule), self.every is not None, self.resident]) != 1:
            msg = f"Job {self.name!r} needs exactly one trigger: a schedule, an interval (every) or resident=True"
            raise ValueError(msg)
        if self.schedule and (problem := _published("schedule_problem", schedule_problem)(self.schedule)):
            msg = f"Job {self.name!r}: {problem}"
            raise ValueError(msg)
        if self.every is not None and self.every < timedelta(seconds=1):
            msg = f"Job {self.name!r}: the interval must be at least one second, not {self.every}"
            raise ValueError(msg)
        if self.max_parallel < 1:
            msg = f"Job {self.name!r}: max_parallel must be 1 or more, not {self.max_parallel}"
            raise ValueError(msg)
        overlap: object = self.overlap  # a Python caller can pass anything
        if overlap not in {"skip", "queue"}:
            msg = f"Job {self.name!r}: overlap must be skip or queue, not {self.overlap!r}"
            raise ValueError(msg)

    @property
    def trigger(self) -> Literal["cron", "every", "resident"]:
        """Which trigger starts the job."""
        if self.resident:
            return "resident"
        return "every" if self.every is not None else "cron"

    def __post_init__(self) -> None:
        """Refuse a job the daemon could never run.

        Raises:
            ValueError: If the name, schedule, timeout or retries are invalid.
        """
        name_pattern = _published("NAME_PATTERN", NAME_PATTERN)
        if not name_pattern.fullmatch(self.name):
            msg = f"Job name {self.name!r} must match {name_pattern.pattern}"
            raise ValueError(msg)
        self._check_trigger()
        if self.max_tick_interval is not None and self.max_tick_interval <= timedelta(0):
            msg = f"Job {self.name!r}: maximum tick interval must be positive"
            raise ValueError(msg)
        if self.timeout <= timedelta(0):
            msg = f"Job {self.name!r}: timeout must be positive, not {self.timeout}"
            raise ValueError(msg)
        if self.retries < 0:
            msg = f"Job {self.name!r}: retries must be 0 or more, not {self.retries}"
            raise ValueError(msg)
        if writes := [str(r) for r in self.requires if "write" in r.modes]:
            msg = f"Job {self.name!r} can't require {', '.join(writes)}: writes happen only in publish operations"
            raise ValueError(msg)


def served_modes(capability: str, modes: Iterable[Mode], adapter: str) -> frozenset[Mode]:
    """The modes an adapter named `adapter` declares for `capability`, checked against the capability (ADR 0028).

    Raises:
        ValueError: If the capability or a mode is unknown, or the adapter name is malformed or reserved.
    """
    capabilities = _published("CAPABILITIES", CAPABILITIES)
    spec = capabilities.get(capability)
    if spec is None:
        msg = f"Unknown capability {capability!r}; known: {', '.join(sorted(capabilities))}"
        raise ValueError(msg)
    served = frozenset(modes)
    if not served or not served <= spec.modes or not served <= set(_published("MODES", MODES)):
        msg = f"Adapter of {capability} must serve some of {sorted(spec.modes)}, not {sorted(served)}"
        raise ValueError(msg)
    name_pattern = _published("NAME_PATTERN", NAME_PATTERN)
    if not name_pattern.fullmatch(adapter):
        msg = f"Adapter name {adapter!r} must match {name_pattern.pattern}"
        raise ValueError(msg)
    no_adapter = _published("NO_ADAPTER", NO_ADAPTER)
    if adapter == no_adapter:
        msg = f"Adapter name {no_adapter!r} is reserved: `[capabilities] <capability> = {no_adapter!r}` binds nothing"
        raise ValueError(msg)
    return served


@published_let
@dataclass(frozen=True, kw_only=True, slots=True)
class ProviderLet(Let):
    """An adapter: implements a capability's protocol, in some modes, reaching some hosts (ADR 0028).

    Its name is `<adapter>:<capability>`. Configuration binds a capability to an adapter by the adapter's name
    (`[capabilities] tracker = "github"`); the kernel builds one instance from `factory`, injecting its parameters.
    """

    __module__ = _PUBLISHED_MODULE

    adapter: str
    """The name bindings use, e.g. `github` or `claude-code`."""
    capability: str
    """The capability implemented, e.g. `tracker`."""
    modes: frozenset[Mode]
    """The modes it serves; a requester never gets a mode its adapter lacks."""
    hosts: tuple[str, ...] = ()
    """Hosts it sends data to, e.g. `api.github.com`; empty when its configuration decides them."""
    factory: Callable[..., Any]
    configured_hosts: Callable[..., Iterable[str]] | None = None
    """When its settings decide the hosts: a function of the adapter module's settings, injected by type, returning
    host names or URLs. The kernel calls it when it builds the capability matrix and shows only host names."""
    links: tuple[str, ...] = ()
    """Hosts of the web addresses people open its items at, e.g. `docs.example.com` (ADR 0161): a link on one of
    them is routed to this adapter when several serve the capability. Empty when settings decide them, or when its
    `hosts` are those hosts too."""
    configured_links: Callable[..., Iterable[str]] | None = None
    """When its settings decide the link hosts: a function of the adapter module's settings, like `configured_hosts`."""
    automatic: bool = True
    """Whether it may serve without a binding when no other adapter would (ADR 0055); False waits to be chosen."""

    def __post_init__(self) -> None:
        """Refuse hosts that aren't host names, and a hosts function that reads more than settings.

        Raises:
            ValueError: If a host isn't a lowercase host name, both forms are given, or the function is invalid.
        """
        host_of_, parameters = _published("host_of", host_of), _published("settings_parameters", settings_parameters)
        if bad := [host for host in self.hosts if host_of_(host) != host]:
            msg = f"Adapter {self.name!r}: hosts must be host names such as api.example.com, not {bad}"
            raise ValueError(msg)
        if self.configured_hosts is not None:
            if self.hosts:
                msg = f"Adapter {self.name!r}: give hosts as a list or as a function of settings, not both"
                raise ValueError(msg)
            parameters(self.configured_hosts)
        if bad := [host for host in self.links if host_of_(host) != host]:
            msg = f"Adapter {self.name!r}: links must be host names such as docs.example.com, not {bad}"
            raise ValueError(msg)
        if self.configured_links is not None:
            if self.links:
                msg = f"Adapter {self.name!r}: give links as a list or as a function of settings, not both"
                raise ValueError(msg)
            parameters(self.configured_links)


@published_let
@dataclass(frozen=True, kw_only=True, slots=True)
class RequirementLet(Let):
    """A capability a whole module reads, declared with `Module(..., requires=[...])` and named after it (ADR 0028).

    Every operation, job, service, info and health provider of the module may ask for it by type. Only read modes:
    `write` is declared on the publish operation (`read_only=False`) that writes.
    """

    __module__ = _PUBLISHED_MODULE

    requirement: Requirement


PROJECT_NAME = "heinzel"

hookspec = pluggy.HookspecMarker(PROJECT_NAME)
hookimpl = pluggy.HookimplMarker(PROJECT_NAME)


def _published_hooks[T](contract: type[T]) -> type[T]:
    """Keep a resident hook specification authoritative: one class per process across a wheel swap."""
    contract.__module__ = _HOOKS_MODULE
    resident = sys.modules.get(_HOOKS_MODULE)
    if resident is not None and contract.__name__ in vars(resident):
        return cast("type[T]", vars(resident)[contract.__name__])
    return contract


@_published_hooks
class Spec:
    """Hooks the kernel calls on every registered module."""

    @hookspec
    def heinzel_lets(self) -> Sequence[Let]:
        """Return the lets the module advertises."""
        raise NotImplementedError


for _function in (schedule_problem, host_of, settings_parameters, served_modes):
    _function.__module__ = _PUBLISHED_MODULE

__all__ = [
    "AUDIENCES",
    "CONSENTS",
    "CRON_ALIASES",
    "CRON_FIELD",
    "HOST_NAME",
    "NAME_PATTERN",
    "PROJECT_NAME",
    "Audience",
    "CatchUp",
    "Consent",
    "JobLet",
    "Mode",
    "OperationLet",
    "ProviderLet",
    "Requirement",
    "RequirementLet",
    "SettingsLet",
    "Spec",
    "hookimpl",
    "hookspec",
    "host_of",
    "schedule_problem",
    "served_modes",
    "settings_parameters",
]
