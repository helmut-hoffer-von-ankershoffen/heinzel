"""The AI access capability: how hz reaches AI, whatever the way (ADR 0057).

An option is one way to reach AI: the Claude Code CLI, a model API through Pydantic AI, a company gateway CLI. Its
adapter says whether it is there and signed in without spending anything (`status`), and runs one cheap live check
when asked (`test`). `[capabilities] ai_access` is the one choice; the `ai` module lists every installed option.

The declarations of `heinzel.kernel.ai._ai`; recording an entry is a service (`heinzel.services.ai._usage`). Classes
keep their published module, so pickles and resident processes keep reading them at `heinzel.kernel.ai._ai`. The file
has its own name, not `_ai`, so a process that holds these classes from `heinzel.kernel._ai` is not told to load them
a second time under that name.
"""

import math
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Annotated, Any, Literal, Protocol, cast

from pydantic import Field, StringConstraints, model_validator

from heinzel.spec._agent_models import AgentResult, Billing, Effort
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

_PUBLISHED_MODULE = "heinzel.kernel.ai._ai"


class AccessStatus(BaseModel):
    """What an AI access option says about itself without calling a model."""

    __module__ = _PUBLISHED_MODULE

    title: str = Field(description="What people pick it by, e.g. `Claude Code` or `Acme AI gateway`.")
    summary: str = Field(description="One sentence on how it reaches AI, e.g. `The Claude Code CLI and its login`.")
    installed: bool = Field(description="Whether what it needs is there, e.g. its CLI on PATH or its configuration.")
    signed_in: bool | None = Field(
        default=None, description="Whether it is signed in, as far as it can tell offline; none when it can't."
    )
    detail: str = Field(default="", description="What it found, e.g. the CLI's path or who is signed in.")
    fix: str = Field(default="", description="A command that makes it usable, e.g. `claude auth login`; often empty.")
    models: list[str] = Field(
        default_factory=list[str], description="Models it offers or is configured with, e.g. `sonnet`; may be empty."
    )
    runner: str | None = Field(
        default=None,
        description="The `agent-runner` adapter that serves its chat and coding uses, e.g. `claude-code`; none when it "
        "has no agent.",
    )
    efforts: list[Effort] = Field(
        default_factory=list[Effort], description="The efforts it can be asked for, low to max; empty when none."
    )
    billing: Billing | None = Field(
        default=None,
        description="`plan`: a subscription login, so a cost shown is what it would cost at API prices, covered by "
        "the plan; `api`: billed per token; none when it can't tell.",
    )
    model: str | None = Field(
        default=None, description="The model it runs now, one of `models`, when it says; none when it doesn't."
    )
    goes_to: str = Field(
        default="",
        description="Who gets what a person writes and what a Heinzel reads: a company, e.g. `Anthropic`, or an "
        "address; empty when the option doesn't say.",
    )
    limits: bool = Field(
        default=False, description="Whether each answer is billed and hz knows its price, so limits in dollars hold."
    )
    needs: str = Field(default="", description="The one thing missing, in a few words; empty when nothing is.")
    key: Literal["kept", "missing"] | None = Field(
        default=None, description="Whether the API key it can take is kept; none when it takes none here."
    )
    core_engine: bool = Field(
        default=False,
        description="Whether hz's own Pydantic AI engine runs chat, drafts and schedules on its models (a plugin's "
        "`ai-models`, ADR 0159), so no agent runner is involved.",
    )
    heinzels: bool = Field(
        default=False, description="Whether Heinzels can chat, use hz's tools and do their jobs through it."
    )
    model_titles: dict[str, str] = Field(
        default_factory=dict[str, str],
        description="What a person reads for a model in `models`, e.g. `Claude Sonnet 5.6`; its id where it has none.",
    )
    unavailable_models: list[str] = Field(
        default_factory=list[str],
        description="Models in `models` that didn't answer when last probed: shown marked unavailable, still pickable.",
    )
    suggested: list[str] = Field(
        default_factory=list[str],
        description="Models to offer when one is picked, newest first: the key's last listing, else current defaults; "
        "any other one can still be typed.",
    )


class AccessTest(BaseModel):
    """The outcome of one live check of an AI access option."""

    __module__ = _PUBLISHED_MODULE

    ok: bool = Field(description="Whether the option answered.")
    detail: str = Field(default="", description="What happened, e.g. the answer or why it failed.")
    fix: str = Field(default="", description="A command that fixes why it failed; often empty.")
    model: str | None = Field(default=None, description="The model that answered, when the option reports it.")
    cost_usd: float | None = Field(default=None, description="What the check cost in US dollars, when reported.")
    duration_seconds: float = Field(default=0.0, description="Wall-clock time of the check.")
    input_tokens: int | None = Field(default=None, description="Tokens sent, when the option reports them.")
    output_tokens: int | None = Field(default=None, description="Tokens produced, when the option reports them.")
    skipped: bool = Field(
        default=False,
        description="Whether no request was sent, e.g. a model its plugin marks unavailable: nothing was learned.",
    )


CoreUsageCause = Literal["chat", "ask", "scheduled", "render", "handoff", "test"]
"""Why a core run spent tokens: a chat message, a one-off question, a scheduled or a manual render, a coding handoff,
or a live test of an AI access option."""

PLUGIN_CAUSE_PATTERN = r"^[a-z][a-z0-9-]{0,31}\.[a-z][a-z0-9-]{0,31}$"
"""A plugin's own cause, namespaced by the plugin: `<plugin>.<cause>`, e.g. `acme.probe` (ADR 0159)."""

UsageCause = CoreUsageCause | Annotated[str, StringConstraints(pattern=PLUGIN_CAUSE_PATTERN)]
"""Why a run spent tokens: a core cause, or a plugin's namespaced one."""


COUNTS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")


class UsageEntry(BaseModel):
    """What one run spent, for `hz ai usage` and the footer meter: counts and ids only, never prompt or answer text."""

    __module__ = _PUBLISHED_MODULE

    at: datetime = Field(description="When the run ended, in UTC.")
    cause: UsageCause = Field(description="Why it ran, e.g. `chat` or `scheduled`.")
    access: str | None = Field(default=None, description="The AI access option it went through, e.g. `claude-code`.")
    runner: str | None = Field(default=None, description="The agent runner that ran it, e.g. `claude-code`.")
    model: str | None = Field(default=None, description="The model that answered, when reported.")
    billing: Billing | None = Field(
        default=None,
        description="`plan`: a subscription covers it, and the cost says what it is worth at list prices; `api`: "
        "billed per token; none when the option can't tell.",
    )
    heinzel: str | None = Field(
        default=None, description="Whom it ran for: a Heinzel's name, or a Heinzelmännchen like `release-notes`."
    )
    session: str | None = Field(default=None, description="The Heinzel's chat it ran in, by its id.")
    turn: str | None = Field(default=None, description="The answer it was for; several requests make one answer.")
    job: str | None = Field(default=None, description="The Heinzel's job it was a run of, by its id.")
    job_title: str | None = Field(default=None, description="That job's name at the time.")
    input_tokens: int = Field(default=0, ge=0, description="Tokens sent, without cache reads.")
    output_tokens: int = Field(default=0, ge=0, description="Tokens produced.")
    cache_read_tokens: int = Field(default=0, ge=0, description="Input tokens read from the prompt cache.")
    cache_write_tokens: int = Field(default=0, ge=0, description="Input tokens written to the prompt cache.")
    cost_usd: float | None = Field(default=None, ge=0, description="What it cost in US dollars; none when unknown.")

    @model_validator(mode="before")
    @classmethod
    def _reported(cls, data: Any) -> Any:  # noqa: ANN401 - raw input
        """What a runner or gateway reported, made safe, so building an entry never fails the run it records.

        A count that isn't a whole non-negative number is 0; a cost that isn't a finite non-negative number is unknown.
        """
        if not isinstance(data, dict):
            return data
        fields = dict(cast("dict[str, Any]", data))
        for name in COUNTS:
            value = fields.get(name)
            fields[name] = value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0
        cost: object = fields.get("cost_usd")
        number = float(cost) if isinstance(cost, int | float) and not isinstance(cost, bool) else math.nan
        fields["cost_usd"] = number if math.isfinite(number) and number >= 0 else None
        return fields

    @property
    def tokens(self) -> int:
        """Every token the run moved, cache reads and writes included."""
        return self.input_tokens + self.output_tokens + self.cache_read_tokens + self.cache_write_tokens

    @classmethod
    def of(cls, result: AgentResult, cause: UsageCause, heinzel: str | None = None) -> "UsageEntry":
        """The entry of an agent run, from what its runner reported."""
        usage = result.usage
        return cls(
            at=datetime.now(UTC),
            cause=cause,
            runner=result.runner or None,
            model=result.model,
            heinzel=heinzel,
            input_tokens=usage.input_tokens or 0,
            output_tokens=usage.output_tokens or 0,
            cache_read_tokens=usage.cache_read_tokens or 0,
            cache_write_tokens=usage.cache_write_tokens or 0,
            cost_usd=usage.cost_usd,
        )


class UsageLog:
    """Where runs record what they spent; the `ai` module provides the subclass (ADR 0057).

    A base class rather than a protocol, so that the kernel can inject it by type, like `Notifications`.
    """

    __module__ = _PUBLISHED_MODULE

    def record(self, entry: UsageEntry) -> None:
        """Keep `entry`; it never raises, so recording never fails a run.

        Raises:
            NotImplementedError: Always, here; the subclass records.
        """
        raise NotImplementedError


class AiAccess(Protocol):
    """One way hz reaches AI (capability `ai-access`)."""

    def status(self) -> AccessStatus:
        """Whether the option is there and signed in, without calling a model or spending anything. Mode: read."""
        ...

    def test(self) -> AccessTest:
        """Run the smallest live check the option has; this may cost a little. Mode: read.

        A failing check is a result, not an error.
        """
        ...

    def test_model(self, model_id: str) -> AccessTest:
        """Optional: one tiny live request to `model_id`, one of `status().models`, bounded by the option. Mode: read.

        Only when a person asks (`hz ai access test --all`), never on its own. The option remembers whether the model
        answered, so the model picker marks one that didn't unavailable until a later test answers; a model its
        provider marks unavailable is skipped. A failing request is a result, not an error.
        """
        ...


AiAccess.__module__ = _PUBLISHED_MODULE


@dataclass(frozen=True, repr=False)
class AiAccessWebAttempt:
    """One OAuth launch and exchange for the local web head. Keep transaction data out of diagnostics."""

    __module__ = _PUBLISHED_MODULE

    url: str
    state: str
    exchange: "Callable[[str, str | None], Awaitable[Callable[[], bool]]]"
    """Verify a code and return the separate keychain commit. The commit reports whether plan usage was granted."""


class AiAccessWebSignIn:
    """An interactive local sign-in service selected by the trusted web head (ADR 0057)."""

    __module__ = _PUBLISHED_MODULE

    def prepare_web_login(self, redirect_uri: str) -> AiAccessWebAttempt:
        """Build a sign-in for the loopback redirect URI owned by the head.

        Raises:
            NotImplementedError: The built-in provider implements this service.
        """
        raise NotImplementedError
