"""Models of the workflow module: the contract frontmatter (ADR 0021) and its settings; results are in `_results`.

The frontmatter models are the source of truth for the format; `docs/schemas/contract-frontmatter-1.json` is generated
from them. They implement the 0.2 subset of ADR 0021: keys the ADR names but 0.2 doesn't build are refused with a
message saying so, never silently ignored.
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._input_cursor",
]

import inspect
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, ClassVar, Literal, Self, cast, get_type_hints

from pydantic import (
    BeforeValidator,
    ConfigDict,
    Field,
    JsonValue,
    PlainSerializer,
    PlainValidator,
    StrictInt,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    WithJsonSchema,
    field_validator,
    model_validator,
)
from pydantic_core import PydanticCustomError

from heinzel import ModuleSettings, Window
from heinzel.kernel import (
    CAPABILITIES,
    WINDOW_PATTERN,
    Capability,
    Requirement,
    Span,
    format_duration,
    parse_duration,
    parse_window,
    schedule_problem,
    user_config_dir,
)
from heinzel.modules.heinzel._input_cursor import RECHECK_MAX, RECHECK_MIN, WATCHED
from heinzel.spec._model import BaseModel

SCHEMA_VERSION = 1
"""The version of the frontmatter format this Heinzelmännchen reads (`hz.schema`)."""
SUFFIX = ".prose.md"
"""Contract files are `<name>.prose.md`."""
RUNNER = "agent-runner"
NOT_INPUTS = frozenset({RUNNER, "ai-models"})
"""Capabilities a contract can't read as an input: what runs a turn, and a plugin's models (ADR 0159)."""
"""Every contract renders with an agent session, so it always requires `agent-runner:read`."""
MAX_TIMEOUT = timedelta(hours=2)
MAX_RETENTION_DAYS = 36_500
"""A century: a bound against typos (0, not a huge number, means forever); `datetime` would fail near 739,000."""
DRAFTS = ("workflow", "drafts")
"""Where drafts are saved, below the data directory: one directory per contract, `<namespace>-<name>`."""
DRAFT_STAMP = "%Y%m%dT%H%M%SZ"
"""Draft file names start with the render's time, so a listing sorts by it and retention ages by it."""
DRAFT_NAME = re.compile(r"(?P<stamp>\d{8}T\d{6}Z)(?:-(?P<n>[1-9]\d*))?(?P<suffix>\.record\.json|\.md|\.json)")
"""The names a render gives drafts and records: `<stamp>[-<n>]` and the suffix; only these are ever pruned."""
RUNNER_IS_CONFIGURATION = (
    "the runner and model are configuration: `[capabilities] agent_runner`, `[system.runner] model`"
)
GUIDE = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel/blob/main/docs/HEINZELMAENNCHEN.md"
"""The guide every empty state and starter contract points at: the journey and the contract reference."""

NAME = r"^[a-z](?:-?[a-z0-9])*$"
"""Contract names: lowercase words joined by single dashes; a subset of the kernel's job names."""
APPROVAL = r"^[a-z](?:-?[a-z0-9])*(?:@sha256:[0-9a-f]{64})?$"
IDENT = r"^[a-z][a-z0-9_]*$"
MAX_NAME_LENGTH = 64
Slug = Annotated[str, StringConstraints(pattern=NAME, max_length=MAX_NAME_LENGTH)]
Ident = Annotated[str, StringConstraints(pattern=IDENT, max_length=64)]


Duration = Annotated[
    timedelta,
    BeforeValidator(parse_duration),
    PlainSerializer(format_duration, return_type=str),
    WithJsonSchema({"type": "string", "pattern": r"^[1-9][0-9]*[smhd]$", "examples": ["7d", "10m"]}),
]
"""A duration as people write it: `30s`, `10m`, `2h`, `7d`."""


def deferred(key: str, why: str) -> PydanticCustomError:
    """The error for a key ADR 0021 names that this version doesn't build yet."""
    return PydanticCustomError("deferred", "`{key}` is not supported yet: {why}", {"key": key, "why": why})


def at(path: tuple[str | int, ...], message: str) -> PydanticCustomError:
    """An error about the value at `path` below the model raising it, so the diagnostic points at its line."""
    return PydanticCustomError("contract", "{message}", {"message": message, "path": list(path)})


class _Strict(BaseModel):
    """Frontmatter parts: unknown keys are errors, keys ADR 0021 names but 0.2 lacks say so."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)
    deferred_keys: ClassVar[dict[str, str]] = {}

    @model_validator(mode="before")
    @classmethod
    def _refuse_deferred(cls, data: Any) -> Any:  # noqa: ANN401 - raw YAML
        keys = list(cast("dict[str, Any]", data)) if isinstance(data, dict) else []
        for key in keys:
            if key in cls.deferred_keys:
                raise deferred(key, cls.deferred_keys[key])
        return data  # pyright: ignore[reportUnknownVariableType] - raw YAML, validated next


WindowSpan = Annotated[
    Span,
    PlainValidator(parse_window),
    PlainSerializer(str, return_type=str),
    WithJsonSchema({"type": "string", "pattern": WINDOW_PATTERN, "examples": ["7d", "next 7d"]}),
]
"""A window as people write it: `7d` or `last 7d` looks back from the run, `next 7d` ahead (a calendar's week)."""
CONTRACT_INPUT = re.compile(
    r"contract:(?P<namespace>me|team)/(?P<name>[a-z](?:-?[a-z0-9])*)#(?P<output>[a-z][a-z0-9_]*)"
)
"""An input that reads another contract's output, `contract:<namespace>/<name>#<output>`: an edge of the graph."""


class Input(_Strict):
    """Data fetched before the agent session starts: a capability's read method, or another contract's output.

    Inputs are how contracts link: a contract maintains its outputs, and one that reads another's output depends on it,
    so the workflow is the graph of contracts these inputs draw (ADR 0021).
    """

    deferred_keys: ClassVar[dict[str, str]] = {
        "source": "inputs name a capability read method (`read`), never a vendor URI (ADR 0028)",
        "query": "pass the method's arguments in `args`",
        "facets": "input facets come with fingerprints and memo keys",
        "required": "every input is required in this version",
    }

    read: str = Field(
        pattern=r"^(?:[a-z][a-z0-9-]*\.[a-z][a-z0-9_]*|contract:(?:me|team)/[a-z](?:-?[a-z0-9])*#[a-z][a-z0-9_]*)$",
        description="What fetches it: a capability read method, `<capability>.<method>`, e.g. "
        "`tracker.issues_updated` (`hz system capability list` shows them), or another contract's output, "
        "`contract:<namespace>/<name>#<output>`, e.g. `contract:me/weekly-digest#digest`.",
    )
    args: dict[str, JsonValue] = Field(
        default_factory=dict,
        description="Arguments of the method besides its time window, e.g. `{project: APP}`.",
    )
    window: WindowSpan | None = Field(
        default=None,
        description="For methods that take a time window: back from the run, `7d` or `last 7d`, or ahead of it, "
        "`next 7d` (e.g. a calendar's coming week); at most 366d.",
    )
    stage: Literal["draft"] | None = Field(
        default=None,
        description="For a contract's output: `draft` reads its newest local draft. Required, since nothing is "
        "published yet; published truth comes with approvals (ADR 0020).",
    )
    recheck: Duration | None = Field(
        default=None,
        description="For `tracker.issues_updated`: how often the daemon looks for issues that moved, `5m` to `7d`; "
        "a moved issue wakes the contract with cause `input`, once (ADR 0021).",
    )

    @property
    def upstream(self) -> tuple[str, str, str] | None:
        """The contract output it reads, `(namespace, name, output)`, or None for a capability read."""
        match = CONTRACT_INPUT.fullmatch(self.read)
        return (match["namespace"], match["name"], match["output"]) if match else None

    @property
    def capability(self) -> str:
        """The capability it reads, e.g. `tracker`; `contract` for another contract's output."""
        return "contract" if self.upstream else self.read.partition(".")[0]

    @property
    def method(self) -> str:
        """The method it calls, e.g. `issues_updated`; empty for another contract's output."""
        return "" if self.upstream else self.read.partition(".")[2]

    @model_validator(mode="after")
    def _method_and_arguments(self) -> Self:
        if self.recheck is not None:
            if self.read != WATCHED:
                raise at(("recheck",), f"only {WATCHED} wakes a contract on a change: remove `recheck`")
            if not RECHECK_MIN <= self.recheck <= RECHECK_MAX:
                raise at(("recheck",), "recheck must be between 5m and 7d")
        if (upstream := self.upstream) is not None:
            return self._contract_input(upstream)
        if self.stage is not None:
            raise at(("stage",), "only an input that reads a contract's output has a stage: remove `stage`")
        return self._capability_input()

    def _capability_input(self) -> Self:
        spec = CAPABILITIES.get(self.capability)
        if spec is None or self.capability in NOT_INPUTS:
            known = ", ".join(sorted(name for name in CAPABILITIES if name not in NOT_INPUTS))
            raise at(("read",), f"{self.capability!r} is not a capability an input can read; known: {known}")
        mode = spec.methods.get(self.method)
        if mode is None:
            methods = ", ".join(f"{self.capability}.{m}" for m, mo in spec.methods.items() if mo == "read")
            raise at(("read",), f"{self.capability} has no method {self.method!r}; read methods: {methods}")
        if mode != "read":
            raise at(("read",), f"{self.read} writes; inputs only read, and writes happen in publish operations")
        hints = get_type_hints(getattr(spec.protocol, self.method))
        parameters = [p for p in inspect.signature(getattr(spec.protocol, self.method)).parameters if p != "self"]
        windows = [p for p in parameters if hints.get(p) is Window]
        named = [p for p in parameters if p not in windows]
        if windows and self.window is None:
            raise at(("window",), f"{self.read} lists changes in a time window: set `window`, e.g. 7d")
        if not windows and self.window is not None:
            raise at(("window",), f"{self.read} takes no time window: remove `window`")
        if unknown := sorted(set(self.args) - set(named)):
            raise at(("args", unknown[0]), f"{self.read} has no argument {unknown[0]!r}; it takes {', '.join(named)}")
        if missing := [p for p in named if p not in self.args]:
            raise at(("args",), f"{self.read} needs `args: {{{missing[0]}: ...}}`")
        for name in named:
            if problem := self._argument_problem(spec, name, hints[name]):
                raise problem
        return self

    def _argument_problem(self, spec: Capability, name: str, hint: Any) -> PydanticCustomError | None:  # noqa: ANN401 - a type hint
        """Why the argument `name` lacks the method's type or fails the capability's own check of it; None if not."""
        try:
            TypeAdapter(hint).validate_python(self.args[name])
        except ValidationError as exc:
            return at(("args", name), f"{name}: {exc.errors()[0]['msg']}")
        if check := spec.checks.get((self.method, name)):
            try:
                check(str(self.args[name]))  # a str: validated above
            except ValueError as exc:
                return at(("args", name), f"{name}: {exc}")
        return None

    def _contract_input(self, upstream: tuple[str, str, str]) -> Self:
        if len(upstream[1]) > MAX_NAME_LENGTH:
            raise at(("read",), f"contract names are at most {MAX_NAME_LENGTH} characters")
        if self.args or self.window is not None:
            key = "args" if self.args else "window"
            raise at((key,), f"{self.read} is a contract's output: it takes no `{key}`; remove it")
        if self.stage != "draft":
            raise at(
                ("stage",),
                f"{self.read}: nothing is published yet, so set `stage: draft` to read its newest draft; "
                "published truth comes with approvals (ADR 0020)",
            )
        return self

    def arguments(self, run: datetime) -> dict[str, Any]:
        """The method's keyword arguments for a run at `run`: `args`, plus the window back from or ahead of it."""
        if self.upstream is not None:
            return {}
        spec = CAPABILITIES[self.capability]
        hints = get_type_hints(getattr(spec.protocol, self.method))
        arguments: dict[str, Any] = dict(self.args)
        for name, hint in hints.items():
            if hint is Window and self.window is not None:
                arguments[name] = self.window.at(run)
        return arguments


class Output(_Strict):
    """What the agent drafts; in 0.2 the draft is saved locally and nothing is published automatically."""

    deferred_keys: ClassVar[dict[str, str]] = {
        "target": "drafts are saved locally until approvals exist (ADR 0020)",
        "facets": "output facets come with fingerprints and memo keys",
    }

    format: Literal["markdown", "json"] = Field(
        default="markdown", description="What the agent writes: `markdown` (the default) or `json`."
    )


class Publish(_Strict):
    """A write the draft is meant for, through a publish operation; recorded, never run automatically in 0.2."""

    deferred_keys: ClassVar[dict[str, str]] = {
        "auto_approve": "approval policies come with approvals (ADR 0020)",
        "target": "the publish operation's own arguments say where it writes",
    }

    action: str = Field(
        pattern=r"^[a-z][a-z0-9-]*(\.[a-z][a-z0-9-]*)+$",
        description="The publish operation (`read_only=False`) that would write it, `<module>.<operation>`, e.g. "
        "`notes.publish`; it declares `write` itself, the contract never does (ADR 0028).",
    )
    output: Ident = Field(description="The output it publishes, a key of `hz.outputs`.")


class Agent(_Strict):
    """Limits of the agent session. Which runner and model run it is configuration, never the contract's (ADR 0029)."""

    deferred_keys: ClassVar[dict[str, str]] = {
        "runner": RUNNER_IS_CONFIGURATION,
        "model": RUNNER_IS_CONFIGURATION,
        "effort": "agent runners take no effort setting yet (ADR 0029)",
        "max_turns": "Claude Code has no turn limit flag yet (ADR 0029)",
    }

    tools: list[str] = Field(
        default_factory=list,
        description="Read-only tools the agent may use, in the runner's naming (e.g. `Read`, `Grep`); empty for the "
        "runner's read-only default. The agent gets no hz tools: inputs are fetched before it starts.",
    )
    max_usd: float | None = Field(
        default=None,
        gt=0,
        allow_inf_nan=False,
        description="Most one run may cost in US dollars; your `[heinzel] max_usd` caps it whatever it says.",
    )


class Hz(_Strict):
    """Everything Heinzelmännchen reads from a contract, under one `hz:` key (ADR 0021)."""

    deferred_keys: ClassVar[dict[str, str]] = {
        key: why
        for keys, why in (
            (
                ("owner", "maintainers"),
                "owners and maintainers come with the team state repository and people (ADR 0024)",
            ),
            (("tags",), "tags come with a filter in `hz heinzel list`"),
            (("freshness", "on", "idempotency"), "memo keys and input wakes come with fingerprints (ADR 0020)"),
            (("tools",), "the agent gets no hz tools in this version; inputs are fetched before it starts (ADR 0029)"),
            (("concurrency",), "concurrency comes with leases in the team state repository (ADR 0020)"),
            (("cost",), "set a per-run cap with `agent.max_usd`; daily ceilings come later"),
            (("overrides",), "contracts don't override each other yet; names must be unique"),
        )
        for key in keys
    }

    schema_: Literal[1] = Field(alias="schema", description="Version of the frontmatter format: 1.")
    title: str = Field(min_length=1, max_length=80, description="Display name, shown in lists and the daemon's jobs.")
    scope: Literal["personal"] = Field(
        default="personal",
        description="Who runs it: `personal`, on your own daemon. Team scope comes with the state repository.",
    )
    schedule: str | None = Field(
        default=None,
        description="When the daemon runs it: five cron fields in local time, e.g. `0 7 * * MON`. Without one it runs "
        "only with `hz heinzel wake`.",
    )
    requires: list[str] = Field(
        default_factory=list,
        description="Capabilities it reads, `<capability>:read`, e.g. `tracker:read`; `agent-runner:read` is implied. "
        "Configuration decides which adapter serves each; a contract never pins one nor writes.",
    )
    inputs: dict[Ident, Input] = Field(
        default_factory=dict, description="Data fetched before the agent starts, by name; each needs its capability."
    )
    outputs: dict[Ident, Output] = Field(
        description="What the agent drafts, by name: exactly one in this version.",
        json_schema_extra={"minProperties": 1, "maxProperties": 1},
    )
    publishes: list[Publish] = Field(
        default_factory=list[Publish],
        description="Where the draft is meant to go, through publish operations; recorded, never run automatically.",
    )
    agent: Agent = Field(default_factory=Agent, description="Limits of the agent session.")
    timeout: Duration = Field(
        default=timedelta(minutes=10),
        description="How long the agent session may take.",
        json_schema_extra={"default": "10m"},
    )
    retries: StrictInt = Field(
        default=0,
        ge=0,
        le=3,
        description="Retries within a daemon tick after a failed run; the cost cap covers all attempts together.",
    )
    catch_up: Literal["latest", "skip"] = Field(
        default="latest", description="Missed schedule slots: `latest` runs once for the newest, `skip` none."
    )

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.schedule is not None and (problem := cron_problem(self.schedule)):
            raise at(("schedule",), problem)
        if not timedelta(0) < self.timeout <= MAX_TIMEOUT:
            raise at(("timeout",), f"timeout must be at most {format_duration(MAX_TIMEOUT)}")
        granted = self.requirements()
        for name, spec in self.inputs.items():
            if spec.upstream is None and spec.capability not in granted:
                raise at(("inputs", name, "read"), f"{spec.read} needs `{spec.capability}:read` in `hz.requires`")
        if len(self.outputs) != 1:
            raise at(("outputs",), "name exactly one output; several outputs come with output facets")
        for index, publish in enumerate(self.publishes):
            if publish.output not in self.outputs:
                raise at(("publishes", index, "output"), f"no output named {publish.output!r} in `hz.outputs`")
        return self

    def requirements(self) -> dict[str, Requirement]:
        """What it requires, by capability, `agent-runner:read` included; checked when the model is validated."""
        return self._parse_requirements()

    def _parse_requirements(self) -> dict[str, Requirement]:
        found: dict[str, Requirement] = {}
        for index, text in enumerate(self.requires):
            try:
                requirement = Requirement.parse(text)
            except ValueError as exc:
                raise at(("requires", index), str(exc)) from exc
            if requirement.adapter is not None:
                raise at(
                    ("requires", index),
                    f"{text!r} pins the adapter {requirement.adapter!r}: a contract names capabilities; "
                    "configuration decides the adapter ([capabilities] in your user file)",
                )
            if "write" in requirement.modes:
                raise at(
                    ("requires", index),
                    f"{text!r} writes: a contract only reads; writes go through `publishes`, whose operation declares "
                    "write itself",
                )
            if requirement.capability in found:
                raise at(("requires", index), f"{requirement.capability} is required twice")
            found[requirement.capability] = requirement
        found.setdefault(RUNNER, Requirement(RUNNER, frozenset({"read"})))
        return found


class Frontmatter(_Strict):
    """The YAML frontmatter of a contract: OpenProse-compatible identity on top, Heinzelmännchen's keys under `hz`."""

    model_config = ConfigDict(
        title="Heinzelmännchen contract frontmatter (schema 1)", extra="forbid", frozen=True, populate_by_name=True
    )

    name: Slug = Field(description="The contract's name: lowercase words joined by dashes; equals the file stem.")
    kind: Literal["responsibility"] = Field(description="The OpenProse kind: `responsibility`.")
    description: str = Field(min_length=1, max_length=1024, description="What the workflow keeps true, and for whom.")
    id: str | None = Field(
        default=None, pattern=r"^[0-9A-HJKMNP-TV-Z]{26}$", description="OpenProse's minted id (Crockford base32)."
    )
    version: str | None = Field(
        default=None,
        pattern=r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(-[0-9A-Za-z.-]+)?$",
        description="The author's own semantic version.",
    )
    hz: Hz = Field(description="Heinzelmännchen's keys.")


def cron_problem(schedule: str) -> str | None:
    """Why a cron expression can't schedule a job, or None if it can.

    The shape is the kernel's own check, the one `JobLet` applies (five ASCII fields or an alias such as `@daily`), so
    a contract that passes here always compiles; croniter then checks the values.
    """
    from croniter import CroniterBadDateError, croniter  # noqa: PLC0415 - only needed when a contract has a schedule

    if problem := schedule_problem(schedule):
        return f"invalid {problem}; e.g. 0 7 * * MON"
    if not schedule.startswith("@") and not croniter.is_valid(schedule):
        return f"invalid schedule {schedule!r}: a field is out of range, e.g. minute 0-59, hour 0-23, weekday MON-SUN"
    # The daemon's own never-fires check (`system.daemon`'s schedule module), repeated because modules don't import
    # each other's private files; keep the two in step.
    try:
        croniter(schedule, datetime(2000, 1, 1)).get_next(datetime)  # noqa: DTZ001 - wall-clock arithmetic is naive
    except CroniterBadDateError:
        return f"invalid schedule {schedule!r}: it never fires, e.g. 30 February"
    return None


class HeinzelSettings(ModuleSettings):
    """Where contracts are found: the `[heinzel]` table or `HZ_HEINZEL__*` variables.

    A project `hz.toml` can't set any of them: a repository someone else controls must not decide which prompts your
    daemon runs with your agent and your capabilities.
    """

    section_title: ClassVar[str | None] = "Contracts"  # the heading in Settings

    user_dir: Path = Field(
        default_factory=lambda: user_config_dir() / "workflows",
        title="Your contracts",
        description="The folder of your own contracts; those with a schedule run on your daemon.",
    )
    schedule_team: list[str] = Field(
        default_factory=list,
        title="Team contracts you run",
        description="Team contracts your daemon runs on their schedule, by name; add @sha256: and "
        "a hash to run only the version you approved. The others run only when "
        "started by hand, so a team's contracts don't run on everyone's daemon.",
        examples=[["weekly-report"]],
        json_schema_extra={"x-expert": True, "x-options": {"source": "provider", "free": True}},
    )

    max_usd: float = Field(
        default=1.0,
        gt=0,
        allow_inf_nan=False,
        title="Most per run",
        description="The most one run of a contract may cost in US dollars, scheduled or by hand, "
        "whatever the contract asks for. A scheduled run's retries share it.",
        json_schema_extra={"x-unit": "usd"},
    )

    all_month_max_usd: float = Field(
        default=20.0,
        gt=0,
        allow_inf_nan=False,
        title="Most for all Heinzels and month",
        description="The most all your Heinzels together may cost in US dollars in a calendar month when a key pays "
        "for each answer, on this computer. Then each of them says so and asks the AI nothing more until next month, "
        "or until you raise this. No other AI takes over.",
        json_schema_extra={"x-unit": "usd", "x-live": True},  # read again before every request
    )
    session_max_usd: float = Field(
        default=10.0,
        gt=0,
        allow_inf_nan=False,
        title="Most per Heinzel and month",
        description="The most one Heinzel may cost in US dollars in a calendar month when a key pays for each answer: "
        "its chat and its jobs together. Then it says so and asks the AI nothing more until next month, or until you "
        "raise this. What a plan covers doesn't count.",
        json_schema_extra={"x-unit": "usd", "x-live": True},  # read again with every chat turn
    )
    message_max_usd: float = Field(
        default=1.0,
        ge=0,
        allow_inf_nan=False,
        title="Most per message",
        description="The most one answer of a Heinzel may cost in US dollars when a key pays for it, also in a run of "
        "a job. Then it stops and says so; it may pass this by its last step.",
        json_schema_extra={"x-unit": "usd", "x-live": True},  # read again with every chat turn
    )

    jobs_day_max_usd: float = Field(
        default=1.0,
        gt=0,
        allow_inf_nan=False,
        title="Most per day for a Heinzel's jobs",
        description="The most the jobs of one Heinzel may use in a day in US dollars at list prices, on a plan too, "
        "unless you choose another amount inside it, under Customize. "
        "Then none of them starts by itself until tomorrow, or until you raise this. One that has begun is finished, "
        "so a day may pass this a little; Try it now still works.",
        json_schema_extra={"x-unit": "usd", "x-live": True},  # read again before every run
    )

    dreaming: bool = Field(
        default=True,
        title="Dreaming at night",
        description="Once a night each Heinzel you talked with thinks back on its day: it keeps what matters in its "
        "notes, tidies them and goes on with the story of its life. It uses the small model of your AI, where it names "
        "one, and never starts on battery or while you work. Off, no Heinzel does; for a single one, pause it on its "
        "page.",
        json_schema_extra={"x-live": True},  # read again each time a night is due, and before each of its steps
    )

    learn_skills: bool = Field(
        default=True,
        title="Make skills from what you say",
        description="When you correct a Heinzel or show it how something is done, it writes that down as a skill, or "
        "changes the one that is there. Its answer says so, with Undo. Off, it does so only when you ask.",
        json_schema_extra={"x-live": True},  # read again before every answer, and each time a skill is written
    )

    searches_month_max: int = Field(
        default=1000,
        ge=0,
        le=1_000_000,
        title="Most web searches a month",
        description="How often all your Heinzels together may ask your search service, such as Brave Search, in a "
        "calendar month on this computer. After that the search of their own AI does it until next month, or until you "
        "raise this.",
        json_schema_extra={"x-live": True},  # read again before every search
    )

    searches_ask_first: bool = Field(
        default=False,
        title="Ask me before a search when the Heinzel has read something private",
        description="The words of a search go to your search service, such as Brave Search, or to the company of the "
        "Heinzel's AI. Switched off, a topic from your mail or calendar can be among them; a number, an address or a "
        "key that you did not type still waits for your yes. A job and a helper always ask.",
        json_schema_extra={"x-live": True},  # read again before every search
    )

    pictures_max_mb: int = Field(
        default=200,
        ge=0,
        le=10_000,
        title="Most pictures from the web in one chat",
        description="A Heinzel shows pictures from the web in its answers, and hz keeps them with the chat. This is "
        "how much they may take in one chat, in megabytes: 200 are about 1,000 pictures. After that it answers with "
        "links. 0 switches pictures from the web off.",
        json_schema_extra={"x-live": True},  # read again with every chat turn
    )

    subscription_budget_mode: Literal["usd-cap", "plan-unknown"] = Field(
        default="plan-unknown",
        title="Subscription chat budget",
        description="Subscription plans use provider limits and report unknown dollar cost; USD caps govern APIs. "
        "With a dollar cap, every turn must stay under the dollar limit, so subscription turns are blocked for now.",
        json_schema_extra={"x-live": True},  # read again with every chat turn
    )

    chat_requests: int = Field(
        default=40,
        ge=2,
        le=90,
        title="Most steps per answer",
        description="How often a Heinzel may ask its AI while it works on one message of yours. The last step is kept "
        "for its answer: what is done and what is left.",
        json_schema_extra={"x-live": True},  # read again with every chat turn
    )
    chat_minutes: int = Field(
        default=10,
        ge=2,
        le=60,
        title="Longest work on one message",
        description="How long a Heinzel may work on one message of yours. The last minute is kept for its answer.",
        json_schema_extra={"x-unit": "minutes", "x-live": True},  # read again with every chat turn
    )
    chat_history_kb: int = Field(
        default=48,
        ge=4,
        le=240,
        title="Conversation the AI rereads",
        description="How much of the conversation so far goes to the AI word for word with each message, in kilobytes. "
        "The saved conversation always stays complete.",
        json_schema_extra={"x-expert": True, "x-live": True},  # read again with every chat turn
    )

    retention_days: int = Field(
        default=90,
        ge=0,
        le=MAX_RETENTION_DAYS,
        title="Keep drafts for",
        description="How long drafts and the inputs they were made from are kept, counted from "
        "when they were made; 0 keeps them forever. Receipts are always kept, with a "
        "hash of the draft instead of its text.",
        json_schema_extra={"x-unit": "days"},
    )

    shared_folder: Path | None = Field(
        default=None,
        title="Shared folder",
        description="The folder all your Heinzels share with you: their notes, a page about each of them, and the "
        "files they make. Empty: Heinzel in your home folder. What is there already is not moved.",
        json_schema_extra={"x-live": True},
    )

    note_lists: bool = Field(
        default=True,
        title="Lists in the folder of your notes",
        description="A list of your notes and a log of what changed on which day, as files beside the notes, so that "
        "other programs find their way in the folder. What you write in them yourself stays. Switched off, hz takes "
        "its part out again when a note changes next.",
        json_schema_extra={"x-live": True},
    )

    outside_agents: bool = Field(
        default=True,
        title="Agents on this computer may work with your Heinzels",
        description="A program of yours, such as Claude Code, can find your Heinzels, give them tasks and ask how "
        "far they are. What a Heinzel would change or send still waits for your own press.",
        json_schema_extra={"x-hidden": True, "x-live": True},  # its switch is on the MCP page
    )
    outside_agents_over_http: bool = Field(
        default=False,
        title="Agents that come with a token may do so, too",
        description="The same for agents that reach hz over the network with a token you made.",
        json_schema_extra={"x-hidden": True},  # as above; the tools of that server are listed as it starts
    )

    ignored_in_project: ClassVar[frozenset[str]] = frozenset(
        {
            "outside_agents",
            "outside_agents_over_http",
            "shared_folder",
            "note_lists",
            "user_dir",
            "schedule_team",
            "max_usd",
            "all_month_max_usd",
            "session_max_usd",
            "message_max_usd",
            "jobs_day_max_usd",
            "dreaming",
            "learn_skills",
            "searches_month_max",
            "searches_ask_first",
            "pictures_max_mb",
            "subscription_budget_mode",
            "chat_requests",
            "chat_minutes",
            "chat_history_kb",
            "retention_days",
        }
    )

    @field_validator("schedule_team")
    @classmethod
    def _approvals(cls, entries: list[str]) -> list[str]:
        for entry in entries:
            if not re.fullmatch(APPROVAL, entry):
                msg = f"{entry!r} must be a contract name, or `name@sha256:<64 hex digits>` to pin its content"
                raise ValueError(msg)
        return entries

    def approval(self, name: str) -> tuple[bool, str | None]:
        """Whether `schedule_team` names the team contract `name`, and the SHA-256 it pins, if any."""
        for entry in self.schedule_team:
            entry_name, _, digest = entry.partition("@")
            if entry_name == name:
                return True, digest or None
        return False, None
