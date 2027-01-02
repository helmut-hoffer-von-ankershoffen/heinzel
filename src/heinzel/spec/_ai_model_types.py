"""The `ai-models` interface: a plugin tells hz which models it has and hands over a Pydantic AI model (ADR 0159).

This is the whole contract between a plugin and hz for AI models, version `AI_MODELS_INTERFACE`:

- `models()` lists the models on offer as `ModelOffer`s; only `id` is required.
- `model(model_id)` returns a ready `pydantic_ai.models.Model`, built however the plugin likes.
- `test(model_id)` is optional: a plugin's own live check of one model.

How the plugin reaches its models, and how it signs in, is its own business: hz never sees it. hz runs the model
with Pydantic AI itself: its `Agent`, streaming, message history and usage. A plugin never runs an agent.

An adapter of `ai-models` is an AI access option of the same name without more code: the kernel derives the
`ai-access` adapter, so `hz ai access use <name>`, Settings and the chat's model picker work.

Compatibility: within interface 1.x, changes are additive only. `ModelOffer` gains optional fields with defaults
and ignores fields it doesn't know. The protocol gains optional methods only, which hz detects before calling.
`AI_MODELS_INTERFACE` names the version a Core implements; a plugin may check it at import.

The declarations of `heinzel.kernel.ai._ai_models`: the interface's types, limits and the adapter's source; listing,
choosing and building models are services (`heinzel.services.ai._models`). Classes keep their published module, so
pickles and resident processes keep reading them at `heinzel.kernel.ai._ai_models`. The file has its own name, not
`_ai_models`, so a process that holds these classes from `heinzel.kernel._ai_models` is not told to load them a
second time under that name.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, ClassVar, Literal, Protocol

from pydantic import ConfigDict, Field, StringConstraints

from heinzel.spec._agent_models import Billing, Effort
from heinzel.spec._config import ModuleSettings
from heinzel.spec._errors import HeinzelError
from heinzel.spec._model import BaseModel
from heinzel.spec._text import clean_text

if TYPE_CHECKING:
    from heinzel.spec._ai_access import AiAccess

_PUBLISHED_MODULE = "heinzel.kernel.ai._ai_models"

AI_MODELS_INTERFACE = "1.0"
"""The `ai-models` interface this Core implements, `major.minor`: within a major version, changes are additive."""

MODEL_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,199}$"
"""What a model id may be: what endpoints and proxies use (`gpt-5`, `claude-sonnet-4-5`, `team/llama3.1:8b`), with no
spaces, quotes or control characters, so it is safe in a command line, a log line and a configuration value."""

ModelId = Annotated[str, StringConstraints(pattern=MODEL_ID_PATTERN)]

Thinking = Literal["adaptive", "budget"]
"""How a model is asked to think harder, in Anthropic's Messages API: `adaptive` (`thinking: {type: adaptive}` plus
`output_config: {effort}`, Pydantic AI's `anthropic_effort`) for newer models, `budget` (`thinking: {type: enabled,
budget_tokens}`) for older ones. A plugin whose models speak another API leaves it unset and maps effort itself."""

Level = Literal["low", "medium", "high"]
"""A model's tier in its plugin's list: hz picks a model by level with `model_for_level` (ADR 0159)."""

EFFORT_BUDGETS: dict[Effort, int] = {"low": 2048, "medium": 8192, "high": 16384, "xhigh": 32768, "max": 63999}
"""The thinking budget in tokens hz asks a `budget` model for at each effort."""


class ModelOffer(BaseModel):
    """One model a plugin offers: what the chat's picker and Settings show, and what `model` takes.

    Only `id` is required. Frozen, and fields hz doesn't know are ignored, so a newer plugin works with an older hz.
    """

    __module__ = _PUBLISHED_MODULE

    model_config = ConfigDict(frozen=True, extra="ignore")

    id: ModelId = Field(description="The id hz passes to `model()` and keeps in settings, e.g. `claude-sonnet-4-5`.")
    title: str = Field(
        default="", max_length=200, description="What the picker and a reply's header show; the id when empty."
    )
    description: str = Field(default="", max_length=500, description="One line on what it is good for; optional.")
    aliases: list[ModelId] = Field(
        default_factory=list[str], description="Other ids people may know it by; shown, never passed to `model()`."
    )
    context_window: int | None = Field(
        default=None, ge=1, description="How many tokens it reads at most, when the plugin knows; none when not."
    )
    efforts: list[Effort] = Field(
        default_factory=list[Effort],
        description="The efforts it takes, low to max; empty when it takes none. Only with `thinking` set.",
    )
    tools: bool = Field(
        default=True, description="Whether it calls tools; chat and drafts need it, so hz runs only models that do."
    )
    thinking: Thinking | None = Field(
        default=None,
        description="How hz asks it for an effort: `adaptive` or `budget` (Anthropic's two styles); none when hz "
        "passes no effort and the plugin's model keeps its own settings.",
    )
    available: bool = Field(
        default=True,
        description="False when it didn't answer when the plugin last checked: hz keeps it in the picker, marked "
        "unavailable, and refuses a turn on it before starting, naming others to pick.",
    )
    level: Level | None = Field(
        default=None,
        description="Its tier, `low`, `medium` or `high`, when the plugin marks one: hz picks the model of a level "
        "by it. At most one offer per level; none when unmarked.",
    )

    @property
    def label(self) -> str:
        """What people see: its title, else its id."""
        return self.title or self.id


class ModelUnavailableError(HeinzelError):
    """A model isn't offered or doesn't answer now; the message names models to pick instead (ADR 0159).

    Core raises it before a turn on a model `models()` doesn't list or marks unavailable. A plugin's `model()` raises
    it for an id it doesn't know or can't serve now.
    """

    __module__ = _PUBLISHED_MODULE

    def __init__(self, model_id: str, others: list[str] | None = None, reason: str = "") -> None:
        """Say which model is unavailable, why in a few words, and which to pick instead."""
        self.model_id = model_id
        self.others = list(others or [])
        why = f" ({reason})" if reason else ""
        if self.others:
            also = f" (also offered: {', '.join(self.others[1:5])})" if len(self.others) > 1 else ""
            instead = f" Pick another: hz system config set ai.access.plugin_model {self.others[0]}{also}"
        else:
            instead = " No other model is offered now."
        super().__init__(f"The model {model_id} is unavailable{why}.{instead}")


class AiModels(Protocol):
    """A plugin's models, run by hz's Pydantic AI engine (capability `ai-models`, interface 1.0, ADR 0159).

    Provide it with `module.provides("ai-models", modes={"read"}, hosts=[...], name="acme")`. Optional plain
    attributes `title` and `summary` (str) name the AI access option; the adapter's name is used when absent. Two more
    say what an answer costs: `billing`, `"plan"` when a subscription pays and else `"api"`, and `prices`, the provider
    whose list prices hold for these models, e.g. `"anthropic"`; without it hz records tokens and no dollars.
    Optional method: `test(model_id: str) -> AccessTest`, the plugin's own live check; without it, hz sends one short
    request through `model()`. Optional method: `sign_in()`, a mapping of what hz shows of the sign-in, answered offline
    and at once: `signed_in` (true, false or none when unsure), `says` (which one it uses, or how to get one), `needs`
    (the one thing missing, in a few words), `fix` (a command) and `key` (`"kept"` or `"missing"` when it takes a key).
    One that takes a key also has `keep_key(key: str)` and `forget_key()`, which hz calls when the person types a key in
    Settings or removes it; keep it with your module's own credentials.
    """

    def models(self) -> list[ModelOffer]:
        """The models on offer now, the default first. Mode: read.

        Answer from your own cache, in milliseconds. hz calls it off the event loop, at most one call at a time, with
        a 5-second timeout, and reuses an answer for a few seconds. When a call fails or times out, hz shows the last
        good list and says so. A row that isn't a valid `ModelOffer` is skipped, not the list.
        """
        ...

    def model(self, model_id: str) -> Any:  # noqa: ANN401 - a pydantic_ai Model; the kernel doesn't import the SDK
        """A ready `pydantic_ai.models.Model` for `model_id`, built however you like. Mode: read.

        Build it without calling it. hz calls this only with an id `models()` listed and didn't mark unavailable, off
        the event loop, once per turn. For an id you don't know or can't serve now, raise `ModelUnavailableError`.
        hz runs the model: its requests, tools, streaming, history, limits and usage records.
        """
        ...


AiModels.__module__ = _PUBLISHED_MODULE


UNAUTHORIZED = frozenset({401, 403})
TOO_LONG_STATUS = frozenset({400, 413})
TOO_LONG = re.compile(
    r"prompt is too long|context[ _-]?(length|window)|maximum context|too many (input )?tokens|request too large",
    re.IGNORECASE,
)
"""What a provider says when a request is longer than the model reads; matched, never shown."""
BUSY = frozenset({429, 503, 529})


class PluginModelError(HeinzelError):
    """A plugin's model failed a request; the message says what kind of failure, never the provider's words."""

    __module__ = _PUBLISHED_MODULE

    def __init__(self, message: str, *, before_response: bool = False) -> None:
        """Keep whether it failed before any response of the turn: then nothing was answered and no tool ran."""
        super().__init__(message)
        self.before_response = before_response


GOES_TO_LIMIT = 80

OUTPUT_TOKENS = 16384
"""The most a plugin's model may write in one response besides its thinking, hz's cap on that path (ADR 0159)."""


PROMPT_CACHE: dict[str, Any] = {"anthropic_cache_instructions": True, "anthropic_cache_tool_definitions": True}
"""Pydantic AI's own Anthropic prompt-cache settings: a multi-request turn reads its instructions and tool definitions
from the cache. Only Anthropic's models read `anthropic_*` settings; others ignore them."""


@dataclass(frozen=True, slots=True)
class AiModelsSource:
    """An installed `ai-models` adapter with where it comes from, for hz's own engine and the derived option."""

    __module__ = _PUBLISHED_MODULE

    name: str
    """The adapter's name: also the AI access option's, e.g. `acme`."""
    module: str
    """The qualified name of the module providing it."""
    distribution: str
    """The plugin's distribution, e.g. `heinzel-acme`."""
    version: str
    """The plugin's version: a change makes approved schedules ask again (their access fingerprint changes)."""
    adapter: AiModels
    """The adapter itself: only hz's trusted core code holds it, never a requester's handle."""
    kept: Path | None = None
    """Where the last good list's ids are kept across a restart, a private file in the profile's state; none: memory
    only."""
    unanswered: Path | None = None
    """Where hz keeps the ids of models that didn't answer `hz ai access test --all`, a private file in the profile's
    state; none: nothing is kept and no model is marked."""

    @property
    def billing(self) -> Billing:
        """Who pays for an answer: `plan` when the plugin says a subscription does, else `api`."""
        return "plan" if getattr(self.adapter, "billing", None) == "plan" else "api"

    @property
    def prices(self) -> str | None:
        """The provider whose list prices hold for these models; None when the plugin names none."""
        named = getattr(self.adapter, "prices", None)
        return named if isinstance(named, str) and named else None

    def recipient(self) -> tuple[str, str]:
        """The display label and exact declaration from the same read. Only the label is for display."""
        try:
            named = getattr(self.adapter, "goes_to", None)
        except Exception:  # noqa: BLE001 - a plugin unable to name its recipient has no destination
            return "", ""
        if not isinstance(named, str):
            return "", ""
        return " ".join(clean_text(named).split())[:GOES_TO_LIMIT], named

    @property
    def goes_to(self) -> str:
        """Who gets what is sent: a company, or an address; empty when the plugin doesn't say."""
        return self.recipient()[0]


class AiModelOptions:
    """Turns an `ai-models` adapter into its AI access option; the `ai` module provides the subclass (ADR 0159).

    A base class rather than a protocol, so the kernel can resolve it by type, like `UsageLog`.
    """

    __module__ = _PUBLISHED_MODULE

    def option(self, name: str, source: Callable[[], AiModelsSource]) -> "AiAccess":
        """The `ai-access` adapter of the `ai-models` adapter `name`, which `source` builds on first use.

        Raises:
            NotImplementedError: Always, here; the subclass builds it.
        """
        raise NotImplementedError


LIST_TIMEOUT = 5.0
"""How long hz waits for a plugin's `models()`; it should answer from its cache in milliseconds."""
LIST_TTL = 3.0
"""How long a list is reused before hz asks the plugin again, so Settings polling doesn't hit it on every read."""
MAX_OFFERS = 500
NONE_CHOSEN = "(none chosen)"
DETAIL_LIMIT = 300


KEPT_FIELDS = frozenset({"id", "level", "available", "tools"})
"""What hz keeps of a good list across a restart: ids and what picking a model needs, never titles or descriptions."""


class PluginModelChoice(ModuleSettings):
    """The plugin model hz runs and its effort, as `[ai.access]` says: read by hz's engine before each turn.

    The `ai.access` module declares these fields for Settings and documentation; this reader is the kernel's own, so
    the engine doesn't depend on that module (ADR 0159).
    """

    __module__ = _PUBLISHED_MODULE

    plugin_model: str | None = Field(default=None, pattern=MODEL_ID_PATTERN)
    plugin_effort: Effort | None = None

    ignored_in_project: ClassVar[frozenset[str]] = frozenset({"plugin_model", "plugin_effort"})
