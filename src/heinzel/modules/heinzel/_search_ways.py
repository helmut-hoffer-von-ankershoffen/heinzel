"""Who can search the web for a Heinzel, in which order, and who gets the words (ADR 0213, 0226).

First the search service the person chose, once it has its key; then the search of the Heinzel's own AI, which goes the
way its answers go, so nobody new hears of the person: a model of a plugin that can search, or Claude Code. Where
neither is there, the turn has no tool for the web and says so.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._key_limit",
    "heinzel.modules.heinzel._models",
    "heinzel.modules.heinzel._search_claude_code",
    "heinzel.modules.heinzel._search_count",
    "heinzel.modules.heinzel._search_journal",
    "heinzel.modules.heinzel._search_words",
    "heinzel.modules.heinzel._two_places",
    "heinzel.modules.heinzel._web_count",
]

import asyncio
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Final, cast

from heinzel import Config, HeinzelError, Kernel
from heinzel.kernel.ai._ai_models import build_model, list_offers
from heinzel.modules.heinzel._key_limit import KeyLimit
from heinzel.modules.heinzel._models import HeinzelSettings
from heinzel.modules.heinzel._search import Asks, TurnSearch, turn_search
from heinzel.modules.heinzel._search_claude_code import ClaudeCodeSearch
from heinzel.modules.heinzel._search_count import SearchCount
from heinzel.modules.heinzel._search_journal import JournalNotes
from heinzel.modules.heinzel._search_service import ServiceSearch
from heinzel.modules.heinzel._search_source import (
    ANSWER_TOKENS,
    READS_TOKENS,
    USD,
    PluginSearch,
    SearchSource,
    can_search,
)
from heinzel.modules.heinzel._search_words import not_theirs, only_theirs, tells, typed_by
from heinzel.modules.heinzel._two_places import theirs
from heinzel.modules.heinzel._web_count import count_of

if TYPE_CHECKING:
    from pydantic_ai.capabilities import AbstractCapability
    from pydantic_ai.models import Model

    from heinzel.kernel import AiModelsSource, ModelOffer
    from heinzel.kernel import ProcessOutcome as Outcome
    from heinzel.modules.heinzel._claude_subscription_model import ClaudeSubscriptionModel
    from heinzel.modules.heinzel._data_rights import TurnDataRights
    from heinzel.modules.heinzel._engine import TurnDeps
    from heinzel.modules.heinzel._job_turn import JobTurn
    from heinzel.modules.heinzel._plugin_choice import PluginTurnChoice
    from heinzel.modules.heinzel._plugin_turn import PluginTurnGuard
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._turn_use import TurnMeter
    from heinzel.modules.heinzel._user_chat import UserChatService
    from heinzel.spec._web_search import WebSearchSource

_CAN: Final[dict[tuple[str, str, str], bool]] = {}
"""Whether a model can search, by its plugin, the version of that and its id: a plugin's code decides it, not a day."""


def model_can(source: "AiModelsSource", offer: "ModelOffer") -> bool:
    """Whether this model brings a search; no also while it can't be built."""
    key = (source.name, source.version, offer.id)
    if key not in _CAN:
        try:
            _CAN[key] = can_search(build_model(source, offer))
        except HeinzelError:  # another time it may
            return False
    return _CAN[key]


def plugin_search(
    plugin: "PluginTurnChoice",
    model: "Model",
    loop: asyncio.AbstractEventLoop,
    hook: "PluginTurnGuard",
    meter: "TurnMeter",
) -> SearchSource | None:
    """The search of the plugin whose `model` answers this turn; None when that brings none.

    The plugin's small model does it if it can, for it only passes the words on. `hook` is what holds the turn's own
    requests to the person's limits; it holds this one too, with the price of a search and what the model reads of it.
    """
    if not can_search(model):
        return None

    def which() -> "ModelOffer":
        small = (each for each in list_offers(plugin.source)[0] if each.level == "low" and each.available)
        return next((each for each in small if model_can(plugin.source, each)), plugin.offer)

    def guard(offer: "ModelOffer") -> "PluginTurnGuard":
        return replace(
            hook,
            offer=offer,
            settings={"max_tokens": ANSWER_TOKENS},
            record=partial(meter.record, beside=True),
            beside=USD if hook.billing == "api" else 0.0,
            unsaid=READS_TOKENS,
        )

    return PluginSearch(plugin.source, which, loop, guard)


def claude_code_search(
    model: "ClaudeSubscriptionModel", execute: "Callable[..., Outcome]", still: Callable[[], bool], meter: "TurnMeter"
) -> SearchSource:
    """The search of the Claude Code whose `model` answers this turn: the very program the turn has checked."""
    return ClaudeCodeSearch(model.program, execute, still, partial(meter.claude, beside=True))


def service_search(
    kernel: Kernel | None, crud: "SessionCrud", meter: "TurnMeter", job: "JobTurn | None"
) -> ServiceSearch | None:
    """The person's own search service, bound as `web-search`; None when there is none.

    One without its key is there too: the person hears why it did not search.
    """
    if (source := bound(kernel)) is None:
        return None
    run = job.run_id if job is not None else ""
    limit = KeyLimit(crud, meter.session, meter.turn, job=job is not None, run=run)
    return ServiceSearch(source, SearchCount(crud.repository), month_max, limit, meter)


@dataclass(frozen=True)
class Answers:
    """What answers a turn: its own search is the second choice."""

    model: "Model"
    still: Callable[[], bool]
    """Whether the turn's AI access is the same as when it began."""
    plugin: "PluginTurnChoice | None" = None
    """The plugin the model is from; None for Claude Code."""
    hooks: "Sequence[AbstractCapability[TurnDeps]]" = ()
    """What stands around its requests; for a plugin's model one of them holds them to the person's limits."""


def own_search(answers: Answers, execute: "Callable[..., Outcome]", meter: "TurnMeter") -> SearchSource | None:
    """The search that the AI of this turn brings; None when it brings none. Only on the loop the turn runs on."""
    from heinzel.modules.heinzel._plugin_turn import PluginTurnGuard  # noqa: PLC0415 - model execution only

    if answers.plugin is None:
        return claude_code_search(cast("ClaudeSubscriptionModel", answers.model), execute, answers.still, meter)
    hook = next((each for each in answers.hooks if isinstance(each, PluginTurnGuard)), None)
    if hook is None:  # nothing would hold its price
        return None
    return plugin_search(answers.plugin, answers.model, asyncio.get_running_loop(), hook, meter)


async def search_for(  # noqa: PLR0913, PLR0917 - whose turn, who answers it, and what it may read
    kernel: Kernel | None,
    crud: "SessionCrud",
    execute: "Callable[..., Outcome]",
    meter: "TurnMeter",
    answers: Answers,
    rights: "TurnDataRights | None",
    job: "JobTurn | None" = None,
    asks: Asks | None = None,
) -> TurnSearch | None:
    """What this turn may look up in the web; None when neither a service nor its own AI can.

    A service that waits for its key is no choice while the AI can do it: Settings says that the key is missing.
    """
    service, own = (
        await asyncio.to_thread(service_search, kernel, crud, meter, job),
        own_search(answers, execute, meter),
    )
    if service is not None and service.standing.key == "missing" and own is not None:
        service = None
    there = [way for way in (service, own) if way is not None]
    notes = JournalNotes(crud, meter.session, meter.turn)
    if not there:
        return None
    search = await asyncio.to_thread(turn_search, there, notes, rights, job, asks)
    search.count = count_of(meter.session, meter.turn)
    return search


async def search_in(
    chat: "UserChatService",
    meter: "TurnMeter",
    answers: Answers,
    rights: "TurnDataRights | None",
    may: "bool | JobTurn",
) -> TurnSearch | None:
    """What a turn of `chat` may look up in the web; None when it may not, as a job that does not say so."""
    job = None if isinstance(may, bool) else may
    if not (may if job is None else getattr(job, "searches", False)):
        return None
    kernel, crud = chat._tools_kernel, chat._crud  # noqa: SLF001 # pyright: ignore[reportPrivateUsage]
    asks = asks_in(crud, meter.session) if job is None else None  # in a job's run nobody reads along
    return await search_for(kernel, crud, chat._execute, meter, answers, rights, job, asks)  # noqa: SLF001 # pyright: ignore[reportPrivateUsage]


def asks_in(crud: "SessionCrud", session: str) -> Asks:
    """What a chat may search for by itself, and a helper it waits for: the chat could ask for the same words."""
    return Asks(
        partial(tells_now, crud, session), partial(theirs_now, crud, session), partial(others_now, crud, session)
    )


def asks_alone(crud: "SessionCrud", session: str) -> Asks:
    """The same for a helper that goes on when the chat's answer is there: only the person's own words."""
    asks = asks_in(crud, session)
    return Asks(lambda words: asks.words(words) or not asks.theirs(words), asks.theirs, asks.others, alone=True)


def tells_now(crud: "SessionCrud", session: str, words: str) -> bool:
    """Whether these words wait on a card though the person reads along: all of them, if the person wants that."""
    if Config.load(Path.home()).settings(HeinzelSettings, "heinzel").searches_ask_first:
        return True
    return tells(words, partial(typed_by, crud, session), theirs(datetime.now(UTC)).date())


def theirs_now(crud: "SessionCrud", session: str, words: str) -> bool:
    """Whether a search for these words is the person's own, so that its pages open without a card."""
    return only_theirs(words, partial(typed_by, crud, session), theirs(datetime.now(UTC)).date())


def others_now(crud: "SessionCrud", session: str, words: str) -> list[str]:
    """The words of a search that are not the person's own, so that the model can leave them out."""
    return not_theirs(words, partial(typed_by, crud, session), theirs(datetime.now(UTC)).date())


def month_max() -> int:
    """How often hz may ask a search service in a month, as the settings have it at this moment."""
    return Config.load(Path.home()).settings(HeinzelSettings, "heinzel").searches_month_max


def bound(kernel: Kernel | None) -> "WebSearchSource | None":
    """The bound service; none also when its plugin can't be built, for the AI's own search is there."""
    try:
        return kernel.web_search() if kernel is not None else None
    except HeinzelError:
        return None
