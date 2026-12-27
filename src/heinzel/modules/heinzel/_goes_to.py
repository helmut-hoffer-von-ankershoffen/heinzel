"""Which company gets what a Heinzel reads (ADR 0196).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Callable
from typing import TYPE_CHECKING, Final

from heinzel import Config, HeinzelError

if TYPE_CHECKING:
    from heinzel.kernel import AiModelsSource
    from heinzel.modules.heinzel._levels import HeinzelIntelligence
    from heinzel.modules.heinzel._plugin_choice import PluginModels

ANTHROPIC: Final = "Anthropic"
"""Who gets the texts of Claude Code."""


def company(source: "AiModelsSource | None") -> str:
    """Who gets what a turn on these models sends: an option that doesn't say is named itself; None is Claude Code."""
    return ANTHROPIC if source is None else source.goes_to or source.name


class GoesTo:
    """What the board asks about the chosen AI (`UserChatService`); reads settings, never calls a model."""

    _load: Callable[[], Config]
    _models: "PluginModels | None"
    _intelligence: "Callable[[str | None], HeinzelIntelligence | None]"
    _access: "Callable[[Config, HeinzelIntelligence | None], str | None]"

    def goes_to(self, session: str | None = None) -> str | None:
        """The company that gets what a turn of this Heinzel, or of a new one, sends now; None when no AI works."""
        try:
            access = self._access(self._load(), self._intelligence(session))
            if access == "claude-code":
                return company(None)
            if access is None or self._models is None or not self._models.offers(access):
                return None
            return company(self._models.source(access))
        except HeinzelError:
            return None
