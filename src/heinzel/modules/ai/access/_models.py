"""Models and settings of the access module."""

from datetime import datetime
from typing import ClassVar, Literal

from pydantic import Field, field_validator

from heinzel import ModuleSettings
from heinzel.kernel import Effort
from heinzel.kernel.ai._ai_models import MODEL_ID_PATTERN
from heinzel.spec._model import BaseModel

ADAPTER_PATTERN = r"^[a-z][a-z0-9-]*$"
DEFAULT_MODELS = (
    "anthropic:claude-opus-5-5",
    "anthropic:claude-sonnet-5-5",
    "anthropic:claude-haiku-5-5",
    "openai:gpt-5",
)
"""Offered in the Model API's set-up dialog until a key's own listing replaces them; the one place they are named."""

AccessState = Literal["signed in", "not signed in", "not tested", "tested", "test failed", "needs setup", "error"]
Setup = Literal["model", "gateway", "sign-in", "client", "plugin-model"]
"""What setting an option up takes: a model and key, a gateway command, a sign-in, an optional Python client, or a
pick among a plugin's models."""
Use = Literal["chat", "turns", "coding"]
Outcome = Literal["answered", "unanswered", "skipped"]
"""What `hz ai access test --all` learned of one model: it answered, it didn't (marked unavailable until a test
answers), or no request was sent, e.g. its plugin marks it unavailable."""


class AccessSettings(ModuleSettings):
    """The core's generic company gateway option, `gateway`: the `[ai.access]` table or `HZ_AI_ACCESS__*` variables.

    A company CLI that grants access to AI, described by data: a status command, a test command, the hosts it reaches
    and the agent runner that serves its chat. Commands are argument lists run without a shell, with PATH, HOME,
    LANG, LC_*, TMPDIR and the names in `gateway_env` only. A project `hz.toml` can set none of this, because a
    repository someone else controls must not decide what runs on your machine.
    """

    section_title: ClassVar[str | None] = "AI access"  # the heading in Settings

    gateway_title: str = Field(
        default="Company AI gateway",
        max_length=64,
        title="Gateway name",
        description="What people pick your company's AI gateway by.",
        examples=["Example AI"],
        json_schema_extra={"x-expert": True},
    )
    gateway_summary: str = Field(
        default="Your company's AI gateway CLI, set up in AI access settings.",
        max_length=200,
        title="Gateway summary",
        description="One sentence on how the gateway reaches AI.",
        json_schema_extra={"x-expert": True},
    )
    gateway_status_command: list[str] = Field(
        default_factory=list[str],
        title="Status command",
        description="The command, one argument per item, that says whether you are signed in "
        "without calling a model: exit code 0 when signed in, optionally with a JSON "
        "object on its output naming signed_in, models and detail. The gateway isn't "
        "set up until this is.",
        examples=[["example", "ai", "status", "--json"]],
        json_schema_extra={"x-expert": True},
    )
    gateway_test_command: list[str] = Field(
        default_factory=list[str],
        title="Test command",
        description="One cheap live call, one argument per item, run only when you test the "
        "gateway: exit code 0 when it answered, optionally with a JSON object naming "
        "ok, detail, model and cost_usd.",
        examples=[["example", "ai", "ping"]],
        json_schema_extra={"x-expert": True},
    )
    gateway_sign_in: str = Field(
        default="",
        max_length=200,
        title="Sign-in command",
        description="The command that signs you in, shown as the fix when you aren't.",
        examples=["example login"],
        json_schema_extra={"x-expert": True},
    )
    gateway_runner: str | None = Field(
        default=None,
        pattern=ADAPTER_PATTERN,
        title="Gateway's agent runner",
        description="The agent runner that serves the gateway's chat and coding, such as your own "
        "command runner set to the gateway's agent CLI. Choosing the gateway as your "
        "AI access binds it.",
        json_schema_extra={"x-expert": True, "x-options": {"source": "adapters", "capability": "agent-runner"}},
    )
    gateway_hosts: list[str] = Field(
        default_factory=list[str],
        title="Gateway hosts",
        description="The hosts the gateway passes prompts to, as host names or addresses; shown "
        "wherever AI access is listed.",
        examples=["ai.example.com"],
        json_schema_extra={"x-expert": True},
    )
    gateway_models: list[str] = Field(
        default_factory=list[str],
        title="Gateway models",
        description="The models the gateway offers, when its status command doesn't say.",
        json_schema_extra={"x-expert": True},
    )
    gateway_env: list[str] = Field(
        default_factory=list[str],
        title="Variables passed to the gateway",
        description="Environment variables the gateway's commands get besides PATH, HOME, LANG, "
        "LC_* and TMPDIR. Heinzelmännchen's credential variables are never passed.",
        json_schema_extra={"x-expert": True},
    )
    chatgpt_model: str | None = Field(
        default=None,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$",
        title="ChatGPT model",
        description="The model used with your ChatGPT plan, one it offers through Sign in with ChatGPT; sign in first.",
        json_schema_extra={"x-expert": True, "x-options": {"source": "provider", "free": True}},
    )
    api: Literal["openai", "anthropic"] | None = Field(
        default=None,
        title="Endpoint API",
        description="Which API the Pydantic AI endpoint at the base address speaks: OpenAI's (the default) or "
        "Anthropic's Messages API, as a company proxy may. Headers from ANTHROPIC_CUSTOM_HEADERS in hz's environment "
        "are never sent there; the Claude Code runner and the engine runner's MCP servers still get the variable.",
        json_schema_extra={"x-expert": True},
    )
    plugin_model: str | None = Field(
        default=None,
        pattern=MODEL_ID_PATTERN,
        title="Plugin model",
        description="The model hz runs chat, drafts and schedules on when your AI access is a plugin's models, one it "
        "lists; its first available one when not set.",
        # The plugin's models; one it no longer lists stays shown, as Settings shows every stored value.
        json_schema_extra={
            "x-expert": True,
            "x-live": True,
            "x-options": {"source": "provider", "free": False},
        },  # read again before every turn
    )
    plugin_effort: Effort | None = Field(
        default=None,
        title="Plugin model effort",
        description="How hard a plugin's model thinks, low to max, for a model that takes an effort; the model's own "
        "default when not set.",
        json_schema_extra={"x-expert": True, "x-live": True},  # read again before every turn
    )

    model: str | None = Field(
        default=None,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,127}$",
        title="Pydantic AI model",
        description="The model Pydantic AI uses: vendor:model for a vendor's API, or the name your endpoint knows when "
        "a base address is set. Its key is the credential ai.access/api-key or the vendor's own variable.",
        examples=["anthropic:claude-sonnet-4-5"],
        json_schema_extra={"x-expert": True, "x-options": {"source": "provider", "free": True}},
    )
    base_url: str | None = Field(
        default=None,
        pattern=r"^https?://[^\s/?#@]+(/[^\s?#@]*)?$",  # no user:password@, ?query or #fragment: a key never hides here
        max_length=500,
        title="Pydantic AI endpoint",
        description="The address of an OpenAI-compatible endpoint, such as Ollama, LM Studio, vLLM or OpenRouter. "
        "A key is optional and goes only over https, or over http to this computer.",
        examples=["http://localhost:11434/v1"],
        json_schema_extra={
            "x-expert": True,
            # Presets for the endpoints people run on this computer; any other address can be typed.
            "x-options": {
                "source": "values",
                "values": ["http://localhost:11434/v1"],
                "labels": {"http://localhost:11434/v1": "Ollama on this computer"},
                "free": True,
            },
        },
    )

    ignored_in_project: ClassVar[frozenset[str]] = frozenset(
        {
            "model",
            "base_url",
            "gateway_title",
            "gateway_summary",
            "gateway_status_command",
            "gateway_test_command",
            "gateway_sign_in",
            "gateway_runner",
            "gateway_hosts",
            "gateway_models",
            "gateway_env",
            "chatgpt_model",
            "plugin_model",
            "plugin_effort",
            "api",
        }
    )


class Bindings(ModuleSettings):
    """The two bindings AI access reads afresh on every call: `[capabilities] ai_access` and `agent_runner`.

    Read again on each listing, like the theme, because `hz ui serve` keeps running while a terminal switches.
    """

    ai_access: str | None = "claude-code"
    agent_runner: str | None = "claude-code"

    @field_validator("ai_access", "agent_runner", mode="before")
    @classmethod
    def _unbound(cls, value: object) -> object:
        return None if value == "none" else value

    ignored_in_project: ClassVar[frozenset[str]] = frozenset({"ai_access", "agent_runner"})


class LastTest(BaseModel):
    """The last live check of an option, as `hz ai access test` kept it."""

    at: datetime = Field(description="When it ran, in UTC.")
    ok: bool = Field(description="Whether the option answered.")
    detail: str = Field(default="", description="The answer, or why it failed.")
    model: str | None = Field(default=None, description="The model that answered, when reported.")
    cost_usd: float | None = Field(default=None, description="What it cost in US dollars, when reported.")
    duration_seconds: float = Field(default=0.0, description="Wall-clock time of the check.")


class AccessOption(BaseModel):
    """One installed AI access option and what it says about itself."""

    name: str = Field(description="What `hz ai access use` takes, e.g. `claude-code`.")
    title: str = Field(description="What people pick it by, e.g. `Claude Code`.")
    summary: str = Field(description="One sentence on how it reaches AI.")
    module: str = Field(description="The qualified name of the module providing it, e.g. `system.runner`.")
    plugin: str | None = Field(description="The plugin it comes with, e.g. `heinzel-acme`; none when built in.")
    in_use: bool = Field(description="Whether it is the AI access in use.")
    status: AccessState = Field(
        description="`signed in` or `not signed in` as far as it tells offline; otherwise `tested` or `test failed` "
        "from the last `hz ai access test`, or `not tested`; `needs setup` when a setting, a sign-in or its "
        "optional client is missing: these options come with hz, they are never plugins to install."
    )
    needs: str = Field(
        default="",
        description="The one thing missing, in a few words, e.g. `Add a model and API key`; empty when nothing is.",
    )
    setup: Setup | None = Field(
        default=None,
        description="What setting it up takes: `model` (a model and API key), `gateway` (its commands), `sign-in` "
        "or `client` (an optional Python client hz installs); none when nothing is missing or hz can't tell.",
    )
    client: str | None = Field(
        default=None,
        description="For `client`: the optional client of hz itself it needs, e.g. `openai` (`heinzel[openai]`).",
    )
    detail: str = Field(default="", description="What it found, e.g. the CLI's path.")
    fix: str = Field(default="", description="A command that makes it usable; often empty.")
    models: list[str] = Field(default_factory=list[str], description="Models it offers or is configured with.")
    runner: str | None = Field(default=None, description="The agent runner that serves its chat and coding uses.")
    model: str | None = Field(default=None, description="The model it runs now, when it says.")
    key: Literal["kept", "missing"] | None = Field(
        default=None, description="Whether the API key a plugin's option takes is kept; none when it takes none."
    )
    goes_to: str = Field(
        default="",
        description="Who gets what you write and what your Heinzels read, e.g. `Anthropic`; empty when it doesn't say.",
    )
    limits: bool = Field(
        default=False,
        description="Whether each answer is billed and hz knows its price, so your limits in dollars hold.",
    )
    heinzels: bool = Field(
        default=False, description="Whether Heinzels can chat, use hz's tools and do their jobs through it."
    )
    core_engine: bool = Field(
        default=False, description="Whether hz's own engine runs chat, drafts and schedules on its models (a plugin's)."
    )
    model_titles: dict[str, str] = Field(
        default_factory=dict[str, str],
        description="What a person reads for a model it lists, e.g. `Claude Sonnet 5.6`; its id where it has none.",
    )
    unavailable_models: list[str] = Field(
        default_factory=list[str], description="Models it lists that didn't answer when last probed; still pickable."
    )
    suggested: list[str] = Field(
        default_factory=list[str],
        description="Models its set-up offers, newest first: the key's last listing, else current defaults.",
    )
    hosts: list[str] = Field(default_factory=list[str], description="Hosts it passes prompts to, when known.")
    last_test: LastTest | None = Field(default=None, description="The last `hz ai access test` of it, if any.")


class AccessUse(BaseModel):
    """What one use of AI runs today."""

    use: Use = Field(description="`chat`, `turns` of Heinzelmännchen, or `coding` handoffs.")
    access: str | None = Field(description="The AI access it follows: the one in use.")
    runs: str = Field(description="What actually runs it today, e.g. `the agent runner claude-code`.")


class AccessList(BaseModel):
    """Every installed AI access option, the one in use, and what each use of AI runs."""

    selected: str | None = Field(description="The AI access in use, `[capabilities] ai_access`; none when unset.")
    options: list[AccessOption] = Field(description="Every installed option, by name.")
    uses: list[AccessUse] = Field(description="Chat, turns and coding handoffs, and what runs each today.")
    note: str | None = Field(default=None, description="Why something isn't as configured, e.g. a runner mismatch.")
    next: list[str] = Field(default_factory=list[str], description="What to run next.")


class ModelTestResult(BaseModel):
    """One model's tiny request in `hz ai access test --all`."""

    model: str = Field(description="The model asked, e.g. `claude-sonnet-4-5`.")
    outcome: Outcome = Field(description="`answered`, `unanswered` (now marked unavailable) or `skipped`.")
    detail: str = Field(default="", description="The answer, or why it failed or was skipped.")
    duration_seconds: float = Field(default=0.0, description="Wall-clock time of its request.")
    input_tokens: int | None = Field(default=None, description="Tokens sent, when reported.")
    output_tokens: int | None = Field(default=None, description="Tokens produced, when reported.")


class AccessTestReport(BaseModel):
    """The outcome of `hz ai access test`, also kept for the listing."""

    name: str = Field(description="The option tested.")
    ok: bool = Field(description="Whether it answered.")
    detail: str = Field(default="", description="The answer, or why it failed.")
    fix: str = Field(default="", description="A command that fixes why it failed; often empty.")
    model: str | None = Field(default=None, description="The model that answered, when reported.")
    cost_usd: float | None = Field(default=None, description="What it cost in US dollars, when reported.")
    duration_seconds: float = Field(default=0.0, description="Wall-clock time of the check.")
    input_tokens: int | None = Field(default=None, description="Tokens sent, when reported; with `--all`, in total.")
    output_tokens: int | None = Field(
        default=None, description="Tokens produced, when reported; with `--all`, in total."
    )
    models: list[ModelTestResult] = Field(
        default_factory=list[ModelTestResult], description="With `--all`: each model tested, in the option's order."
    )
    untested: list[str] = Field(
        default_factory=list[str], description="With `--all`: models beyond the cap of one run, not asked."
    )
