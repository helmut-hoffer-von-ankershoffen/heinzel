"""Which plugin model a chat turn runs on, and what must still hold before each of its requests (ADR 0159)."""

__lazy_modules__ = ["heinzel.modules.heinzel._picture_destination"]

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol

from heinzel import ModelOffer
from heinzel.kernel import AiModelsSource, Effort
from heinzel.modules.heinzel._levels import HeinzelIntelligence, TurnLevel
from heinzel.modules.heinzel._models import HeinzelSettings
from heinzel.modules.heinzel._picture_destination import destination_of

if TYPE_CHECKING:
    from heinzel.modules.heinzel._picture_destination import PictureDestination


class PluginModels(Protocol):
    """Where a plugin's `ai-models` adapters come from: the kernel, for hz's own trusted engine (ADR 0159)."""

    def offers(self, access: str) -> bool:
        """Whether the AI access option `access` is a plugin's `ai-models` adapter."""
        ...

    def source(self, access: str) -> AiModelsSource:
        """That adapter, with its plugin's name and version."""
        ...


@dataclass(frozen=True, slots=True)
class PluginTurnChoice:
    """The plugin model a turn runs on: checked before the turn and again before each request."""

    limits: HeinzelSettings
    source: AiModelsSource
    offer: ModelOffer
    effort: Effort | None
    setting: str | None = None
    """`[ai.access] plugin_model` as configured, which the offer was chosen by; none for the first usable one."""
    configured_effort: Effort | None = None
    """`[ai.access] plugin_effort` as configured; `effort` is none for a model that takes no effort."""
    session: str | None = None
    """The Heinzel whose level chose the model; none for a turn without one, which `[ai.access]` chooses."""
    intelligence: HeinzelIntelligence | None = None
    """That Heinzel's level, provider and exact model as the turn started (ADR 0158)."""
    level: TurnLevel | None = None
    """What the turn records about its level."""

    destination: "PictureDestination" = field(init=False)
    """The destination the adapter named when selected, checked again before each model request."""

    def __post_init__(self) -> None:
        """Pin the destination before building the model or starting any requests."""
        object.__setattr__(self, "destination", destination_of(self.source))

    def held(self) -> tuple[object, ...]:
        """What hz owns and checks before every request of a turn: never the plugin's list, which may change."""
        held = (
            self.source.name,
            self.source.version,
            self.destination,
            self.setting,
            self.configured_effort,
            self.limits.subscription_budget_mode,
        )
        return held if self.intelligence is None else (*held, self.intelligence)

    def terms(self) -> dict[str, object]:
        """What binds an approved schedule or draft to this choice: access, plugin version, model, effort, budget."""
        return {
            "access": self.source.name,
            "distribution": self.source.distribution,
            "version": self.source.version,
            "model": self.offer.id,
            "effort": self.effort,
            "budget_mode": self.limits.subscription_budget_mode,
        }
