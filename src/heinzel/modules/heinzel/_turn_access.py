"""Which AI a Heinzel's turn runs on, and whether it can run now (ADR 0159, 0202).

The Heinzel's own provider comes before the configured one, and its level chooses the model (ADR 0158). A turn runs on
exactly that way or not at all.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._chat_access",
    "heinzel.modules.heinzel._job_turn",
    "heinzel.modules.heinzel._key_limit",
]

from collections.abc import Callable
from typing import TYPE_CHECKING

from heinzel import Config, HeinzelError, ModelUnavailableError
from heinzel.kernel import CapabilitySettings, RunnerSnapshot, RunnerSnapshotProvider
from heinzel.kernel.ai._ai_models import PluginModelChoice, choose, list_offers
from heinzel.modules.heinzel._chat_access import CLAUDE_CODE, key_pays, no_chat_access, no_price, unpriced
from heinzel.modules.heinzel._job_turn import intelligence_of
from heinzel.modules.heinzel._key_limit import used_up
from heinzel.modules.heinzel._levels import HeinzelIntelligence, LevelChoice, declared_levels, resolve
from heinzel.modules.heinzel._models import HeinzelSettings
from heinzel.modules.heinzel._plugin_choice import PluginTurnChoice
from heinzel.services.ai._sign_in import signed_out

if TYPE_CHECKING:
    from heinzel.modules.heinzel._job_turn import JobTurn
    from heinzel.modules.heinzel._plugin_choice import PluginModels
    from heinzel.modules.heinzel._session_crud import SessionCrud


class TurnAccess:
    """What the chat, the jobs and their cards ask about the chosen AI; reads settings, never calls a model."""

    _crud: "SessionCrud"
    _load: Callable[[], Config]
    _models: "PluginModels | None"
    _runner_settings: RunnerSnapshotProvider

    def plugin_selected(self, session: str | None = None, job: "JobTurn | None" = None) -> PluginTurnChoice | None:
        """The plugin model a turn runs on, `_choice`, once hz knows what it costs where a key pays.

        Raises:
            HeinzelError: As `_choice`, or if hz knows no price for the model.
        """
        choice = self._choice(session, job)
        if choice is not None and (problem := unpriced(choice.source, choice.offer.id)):
            raise HeinzelError(problem)
        return choice

    def _choice(self, session: str | None, job: "JobTurn | None") -> PluginTurnChoice | None:
        """The plugin model the selected AI access runs on hz's engine, or None for Claude Code (ADR 0159).

        With a `session`, the Heinzel's level and provider choose it (ADR 0158), and in a run what its `job` needs.

        Raises:
            HeinzelError: If the plugin's models can't serve a turn now: the dollar caps can't be enforced, or the
                chosen model is unavailable (`ModelUnavailableError`, naming others to pick).
        """
        if self._models is None:
            return None
        config = self._load()
        intelligence = intelligence_of(self._crud, session, job)
        access = self._access(config, intelligence)
        if access is None or not self._models.offers(access):
            return None
        limits = config.settings(HeinzelSettings, "heinzel")
        choice = config.settings(PluginModelChoice, "ai.access")
        source = self._models.source(access)
        if capped := no_price(source, limits.subscription_budget_mode):
            raise HeinzelError(capped)
        offers, _note = list_offers(source)
        level = None
        if intelligence is not None:
            picked = resolve(access, intelligence.level, declared_levels(offers), offers, exact=intelligence.model)
            level = picked.record
            if picked.model is not None:
                offer = choose(offers, picked.model, picked.effort)
                setting = (choice.plugin_model, choice.plugin_effort)
                return PluginTurnChoice(limits, source, offer, picked.effort, *setting, session, intelligence, level)
        # No Heinzel, or a plugin that marks no level: its pinned default runs, as Settings set it. The pin belongs to
        # the way chosen in Settings; a Heinzel on a way of its own gets that plugin's first usable model.
        chosen = access == config.settings(CapabilitySettings, "capabilities").ai_access
        pinned = (choice.plugin_model, choice.plugin_effort) if chosen else (None, None)
        offer = choose(offers, *pinned)
        effort = pinned[1] if offer.thinking is not None else None
        return PluginTurnChoice(
            limits, source, offer, effort, choice.plugin_model, choice.plugin_effort, session, intelligence, level
        )

    def _plugin_held(self, session: str | None = None, job: "JobTurn | None" = None) -> tuple[object, ...] | None:
        """What `held` says now, read from the configuration and the profile only: no call to the plugin."""
        if self._models is None:
            return None
        config = self._load()
        intelligence = intelligence_of(self._crud, session, job)
        access = self._access(config, intelligence)
        if access is None or not self._models.offers(access):
            return None
        choice = config.settings(PluginModelChoice, "ai.access")
        limits = config.settings(HeinzelSettings, "heinzel")
        source = self._models.source(access)
        held = (source.name, source.version, choice.plugin_model, choice.plugin_effort, limits.subscription_budget_mode)
        return held if intelligence is None else (*held, intelligence)

    def access_problem(self, session: str | None = None) -> str | None:
        """Why no turn can start on the chosen AI access, without calling a model; None when one can.

        A day that its jobs have used up is none: they wait for the next one, and the talk goes on (`_job_limit`).
        """
        try:
            held = self._plugin_held(session)
            if held is None or self._models is None:
                self.selected(session)
                return None
            source = self._models.source(str(held[0]))
            mode = self._load().settings(HeinzelSettings, "heinzel").subscription_budget_mode
            if (problem := no_price(source, mode) or signed_out(source)) or not key_pays(source):
                return problem
            self.plugin_selected(session)
            return None if session is None else used_up(self._crud, session)
        except ModelUnavailableError:  # the turn says so, and names the others
            return None
        except HeinzelError as exc:
            return str(exc)

    def _access(self, config: Config, intelligence: HeinzelIntelligence | None) -> str | None:
        """The AI access a turn runs on: the Heinzel's provider when it has one, else the configured one.

        Raises:
            HeinzelError: If Heinzels can't work through the Heinzel's own provider.
        """
        configured = config.settings(CapabilitySettings, "capabilities").ai_access
        if intelligence is None or intelligence.provider is None or intelligence.provider == configured:
            return configured
        if intelligence.provider != CLAUDE_CODE and (
            self._models is None or not self._models.offers(intelligence.provider)
        ):
            raise HeinzelError(no_chat_access(intelligence.provider, None, own=True))
        return intelligence.provider

    def claude_level(self, session: str, job: "JobTurn | None" = None) -> LevelChoice | None:
        """The Claude Code model a turn of the Heinzel runs on, by Claude Code's own levels (ADR 0158).

        None without a Heinzel, or when the access isn't Claude Code.

        Raises:
            HeinzelError: If the Heinzel has an exact model, which Claude Code's chat can't be held to.
        """
        intelligence = intelligence_of(self._crud, session, job)
        if intelligence is None:
            return None
        from heinzel.kernel._claude_code import LEVEL_MODELS  # noqa: PLC0415 - Claude Code's levels only on its path

        config = self._load()
        provider = self._access(config, intelligence)
        if provider != CLAUDE_CODE:  # not Claude Code: its levels don't apply, and `selected` refuses the turn
            return None
        return resolve(provider, intelligence.level, LEVEL_MODELS, [], exact=intelligence.model)

    def selected(self, session: str | None = None) -> tuple[HeinzelSettings, RunnerSnapshot]:
        """The limits and the Claude Code settings a turn runs on; with a `session`, the Heinzel's own AI counts.

        Raises:
            HeinzelError: If the turn's AI isn't Claude Code, or its settings don't hold for a subscription.
        """
        config = self._load()
        choices = config.settings(CapabilitySettings, "capabilities")
        access = self._access(config, intelligence_of(self._crud, session, None))
        # The runner is the configured access' own choice: a Heinzel that names Claude Code itself doesn't need it.
        runs = choices.agent_runner if access == choices.ai_access else access
        runner = self._runner_settings.snapshot(config)
        limits = config.settings(HeinzelSettings, "heinzel")
        if access != CLAUDE_CODE or runs != CLAUDE_CODE:
            raise HeinzelError(no_chat_access(access, runs))
        if limits.subscription_budget_mode != "plan-unknown":
            msg = "Claude subscription usage has unknown dollar cost and cannot enforce the configured USD caps"
            raise HeinzelError(msg)
        from heinzel.modules.heinzel._claude_subscription_model import require_no_model_override  # noqa: PLC0415 - model runtime only when checking selected AI access

        require_no_model_override(runner.model)
        return limits, runner
