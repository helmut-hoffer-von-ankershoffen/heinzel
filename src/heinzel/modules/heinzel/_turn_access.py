"""Which AI a Heinzel's turn runs on, and whether it can run now (ADR 0159, 0202).

The Heinzel's own provider comes before the configured one, and its level chooses the model (ADR 0158). A turn runs on
exactly that way or not at all.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._chat_access",
    "heinzel.modules.heinzel._job_model",
    "heinzel.modules.heinzel._job_turn",
    "heinzel.modules.heinzel._key_limit",
    "heinzel.modules.heinzel._model_names",
    "heinzel.modules.heinzel._model_versions",
    "heinzel.modules.heinzel._picture_destination",
    "heinzel.modules.heinzel._senses",
    "heinzel.modules.heinzel._turn_ahead",
]

import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from heinzel import Config, HeinzelError, ModelUnavailableError
from heinzel.kernel import CapabilitySettings, RunnerSnapshot, RunnerSnapshotProvider
from heinzel.kernel.ai._ai_models import PluginModelChoice, build_model, choose, list_offers
from heinzel.modules.heinzel._chat_access import CLAUDE_CODE, key_pays, no_chat_access, no_price, unpriced
from heinzel.modules.heinzel._job_model import given, held_to, nearest_effort, on_this_way
from heinzel.modules.heinzel._job_turn import intelligence_of
from heinzel.modules.heinzel._key_limit import used_up
from heinzel.modules.heinzel._levels import (
    LEVEL_EFFORT,
    HeinzelIntelligence,
    Level,
    LevelChoice,
    declared_levels,
    resolve,
)
from heinzel.modules.heinzel._model_names import seen
from heinzel.modules.heinzel._model_versions import (
    by_version,
    claude_job_offers,
    gone,
    marked_for_jobs,
    note_answer,
    sure_offers,
)
from heinzel.modules.heinzel._models import HeinzelSettings
from heinzel.modules.heinzel._picture_destination import destination_of
from heinzel.modules.heinzel._plugin_choice import PluginTurnChoice
from heinzel.modules.heinzel._senses import look_around
from heinzel.modules.heinzel._talk_model import Wanted, claude_offers, named, newest, takes, wanted_in, with_effort
from heinzel.modules.heinzel._turn_ahead import ASKED
from heinzel.services.ai._sign_in import signed_out
from heinzel.services.core._logging import log_event

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.kernel import AiModelsSource
    from heinzel.modules.heinzel._job_turn import JobTurn
    from heinzel.modules.heinzel._plugin_choice import PluginModels
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._turn_use import TurnMeter
    from heinzel.services.core._claude_wire import ClaudeUse
    from heinzel.spec._ai_model_types import ModelOffer

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class TalkModel:
    """The model of a talk at one level."""

    model: str
    title: str
    prices: str | None
    """Whose list prices hold for it."""
    named: bool
    """Whether it has to be chosen by its name: the level alone would bring another one."""


def not_for_talks(model: str) -> bool:
    """Whether a person shouldn't be answered by `model`: Haiku said it had made cards that it never made."""
    return "haiku" in model.lower()


class TurnAccess:
    """What the chat, the jobs and their cards ask about the chosen AI; reads settings, never calls a model."""

    _crud: "SessionCrud"
    _load: Callable[[], Config]
    _models: "PluginModels | None"
    _runner_settings: RunnerSnapshotProvider
    _tools_kernel: "Kernel | None"

    def wanted(self, session: str) -> Wanted:
        """The model and effort chosen for the talk with this Heinzel, for its next answer (ADR 0227)."""
        return wanted_in(newest(self._crud.repository.control_read(session).events))

    def access_of(self, session: str | None) -> str | None:
        """The way to the AI this Heinzel is on: its own, or the one chosen in Settings, as for one that is made now.

        Raises:
            HeinzelError: If Heinzels can't work through its own.
        """
        return self._access(self._load(), intelligence_of(self._crud, session, None))

    def source_of(self, access: str) -> "AiModelsSource | None":
        """The plugin that brings the way `access`; None for any other way."""
        return self._models.source(access) if self._models is not None and self._models.offers(access) else None

    @property
    def names_kept(self) -> Path | None:
        """Where the names of Claude Code's models are kept; None for a chat outside of an hz."""
        return self._tools_kernel.settings.state_dir if self._tools_kernel is not None else None

    def for_a_turn(
        self, session: str, job: "JobTurn | None", *, talk: bool
    ) -> "tuple[PluginTurnChoice | None, LevelChoice | None]":
        """The model a turn runs on from its first to its last request: a plugin's, or else Claude Code's.

        In a `talk` it is the one chosen for it; that is read here and once, so an answer that is being written stays
        on what it began with. A run of a job has what was chosen for that job, and else what the Heinzel's level says.
        """
        if talk:
            look_around(self._tools_kernel, self._crud)
        wanted = self.wanted(session) if talk and job is None else None
        plugin = self.plugin_selected(session, job, wanted)
        return plugin, self.claude_level(session, job, wanted) if plugin is None else None

    def build_ahead(self, session: str | None) -> None:
        """Build the model a turn of this Heinzel would run on, without calling it; then rehearse a turn beside it."""
        wanted = self.wanted(session) if session is not None else None
        plugin, model = self.plugin_selected(session, None, wanted), None
        if plugin is not None:
            model = build_model(plugin.source, plugin.offer)
        else:
            from heinzel.modules.heinzel import _claude_subscription_model  # noqa: F401, PLC0415 - model runtime only for a chat # pyright: ignore[reportUnusedImport]
        from heinzel.modules.heinzel import _rehearsal  # noqa: PLC0415 - once, before the first turn

        try:
            if _rehearsal.nobody_works(self._crud.repository, ASKED):
                _rehearsal.rehearse(self._tools_kernel, model, ASKED)
        except Exception as exc:  # noqa: BLE001 - the first turn does all of it by itself, only later
            log_event(logger, "chat.rehearsal.failed", error=type(exc).__name__)

    def hears(self, meter: "TurnMeter", asked: str | None = None) -> "Callable[[ClaudeUse], None]":
        """What each request of the bridge to Claude Code is told to: `meter`, and which model answered for `asked`."""
        folder = self.names_kept

        def hear(use: "ClaudeUse") -> None:
            meter.claude(use)
            note_answer(folder, CLAUDE_CODE, asked, use.model)

        return hear

    def last_named(self) -> dict[str, str]:
        """Which model answered last for each family of Claude Code; nothing where none has yet."""
        return seen(self.names_kept) if self.names_kept is not None else {}

    def runs_on(self, session: str, wanted: Wanted, job: "JobTurn | None" = None) -> "PluginTurnChoice | LevelChoice":
        """The one place that turns a model and an effort into what a run takes, on the Heinzel's own AI.

        `wanted.model`: an id or a word such as `haiku`; what is left out the level decides. A `PluginTurnChoice` goes
        to `_plugin_model`, a `LevelChoice` as `level` to `_claude_model`.

        Raises:
            HeinzelError: If this AI has no such model, the model doesn't take the effort, or no answer can start now.
        """
        if (plugin := self.plugin_selected(session, job, wanted)) is not None:
            return plugin
        if (level := self.claude_level(session, job, wanted)) is not None:
            return level
        self.selected(session)  # says which AI it is that no Heinzel can work with
        msg = "No AI is chosen that a Heinzel can work with"
        raise HeinzelError(msg)

    def plugin_selected(
        self, session: str | None = None, job: "JobTurn | None" = None, wanted: Wanted | None = None
    ) -> PluginTurnChoice | None:
        """The plugin model a turn runs on, `_choice`, once hz knows what it costs where a key pays.

        Raises:
            HeinzelError: As `_choice`, or if hz knows no price for the model.
        """
        choice = self._choice(session, job, wanted)
        if choice is not None and (problem := unpriced(choice.source, choice.offer.id)):
            raise HeinzelError(problem)
        return choice

    def _choice(
        self, session: str | None, job: "JobTurn | None", wanted: Wanted | None = None
    ) -> PluginTurnChoice | None:
        """The plugin model the selected AI access runs on hz's engine, or None for Claude Code (ADR 0159).

        With a `session`, the Heinzel's level and provider choose it (ADR 0158), and in a run what its `job` needs.
        `wanted`: the model and effort of a talk or a helper, which come before the level (ADR 0227).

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
        wanted, level = wanted.on(access) if wanted is not None else Wanted(), None
        run = False
        if intelligence is not None:
            marked, chosen = declared_levels(offers), getattr(job, "runs_on", None)
            own = None if getattr(job, "small", False) and marked else intelligence.model
            if job is not None:
                chosen = given(chosen, own, access)
                offers = sure_offers(lambda: list_offers(source), self.names_kept, access, *held_to(chosen, access))
                marked = marked_for_jobs(marked, offers)
            wanted, run = on_this_way(chosen, wanted, access, offers, marked)
            exact = named(offers, wanted.model).id if wanted.model else own
            picked = resolve(access, intelligence.level, marked, offers, exact=exact)
            picked = with_effort(picked, wanted, {offer.id: offer for offer in offers}, run=run)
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
        if wanted.effort is not None:
            if not run:
                takes(offer, wanted.effort)
            effort = nearest_effort(offer, wanted.effort) if run else wanted.effort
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
        held = (
            source.name,
            source.version,
            destination_of(source),
            choice.plugin_model,
            choice.plugin_effort,
            limits.subscription_budget_mode,
        )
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

    def talks_on(self, session: str) -> "dict[Level, TalkModel]":
        """The model a talk with this Heinzel would run on, quick and as needed, whatever it is set to now.

        No level for hard questions: measured, the largest model was no better there, slower and twice as dear.

        A model that says it did what it did not do is not offered for a talk, so "quick" is then the everyday model
        with less thinking. Empty when its AI marks no level or can't be asked now.
        """
        intelligence = intelligence_of(self._crud, session, None)
        if intelligence is None:
            return {}
        try:
            access = self._access(self._load(), intelligence)
            offers: list[ModelOffer] = []
            if access == CLAUDE_CODE:
                from heinzel.kernel._claude_code import LEVEL_MODELS  # noqa: PLC0415 - Claude Code's levels only there

                declared, prices = dict(LEVEL_MODELS), None
            elif access is not None and self._models is not None and self._models.offers(access):
                source = self._models.source(access)
                offers, _note = list_offers(source)
                declared, prices = declared_levels(offers), source.prices
            else:
                return {}
            levels: tuple[Level, ...] = ("low", "auto")
            picked: dict[Level, str | None] = {
                level: resolve(access, level, declared, offers).model for level in levels
            }
        except HeinzelError:
            return {}
        titles = {offer.id: offer.title for offer in offers}
        found: dict[Level, TalkModel] = {}
        for level, model in picked.items():
            named = model is not None and not_for_talks(model)
            talks = picked["auto"] if named else model
            if talks is None or (named and (access == CLAUDE_CODE or not_for_talks(talks))):
                continue  # Claude Code can't be held to a model, so there the level would bring back the wrong one
            found[level] = TalkModel(talks, titles.get(talks) or talks.replace("-", " ").title(), prices, named)
        return found

    def claude_level(
        self, session: str, job: "JobTurn | None" = None, wanted: Wanted | None = None
    ) -> LevelChoice | None:
        """The Claude Code model a turn of the Heinzel runs on, by Claude Code's own levels (ADR 0158).

        None without a Heinzel, or when the access isn't Claude Code. `wanted`: the model and effort of a talk or a
        helper (ADR 0227). The effort is then said in every case, as the level has it where nobody chose one, and so
        it is for a `job`, which names all it runs on (ADR 0256). Only a call with neither leaves it out; such a call
        only looks which model it would be and starts no turn of a talk.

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
        chosen, folder = getattr(job, "runs_on", None), self.names_kept
        own = None if getattr(job, "small", False) else intelligence.model
        if job is not None and by_version():
            chosen = given(chosen, own, provider)
        named_one = wanted is not None or chosen is not None
        offers, marked = claude_offers(folder) if named_one else [], dict(LEVEL_MODELS)
        if job is not None:
            offers = claude_job_offers(folder, provider, held_to(chosen, provider)[0]) if by_version() else offers
            marked = marked_for_jobs(marked, offers, None if named_one else gone(folder, provider))
        asked = wanted.on(provider) if wanted is not None else Wanted()
        asked, run = on_this_way(chosen, asked, CLAUDE_CODE, offers, marked)
        if wanted is None and asked == Wanted():
            usual = resolve(provider, intelligence.level, marked, [], exact=own)
            return usual if job is None else replace(usual, effort=LEVEL_EFFORT[usual.record.ran])
        wanted = asked
        exact = named(offers, wanted.model).id if wanted.model else intelligence.model
        picked = resolve(provider, intelligence.level, marked, offers, exact=exact)
        return with_effort(picked, wanted, {offer.id: offer for offer in offers}, run=run)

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
