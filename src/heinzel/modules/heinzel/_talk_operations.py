"""What the talk with a Heinzel runs on, and one press that changes it from the next answer on (ADR 0227).

For the person at the app, at a terminal or over the API. A Heinzel changes its own effort with a tool of its chat
(`_talk_tool`), so no agent has either of these.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._chat_access",
    "heinzel.modules.heinzel._key_limit",
    "heinzel.modules.heinzel._levels",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._talk_model",
    "heinzel.modules.heinzel._user_chat",
]

from collections.abc import Callable
from typing import TYPE_CHECKING, Annotated, Literal

from pydantic import Field

from heinzel import CurrentUser, HeinzelError, Module
from heinzel.kernel import Effort
from heinzel.kernel.ai._ai_models import ModelOffer, list_offers
from heinzel.modules.heinzel._chat_access import CLAUDE_CODE
from heinzel.modules.heinzel._key_limit import limit_behind
from heinzel.modules.heinzel._levels import asked_as, effort_for
from heinzel.modules.heinzel._model_names import EFFORT_TITLES, RanOn, ran_on, short
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import RequestId, SessionId
from heinzel.modules.heinzel._talk_model import (
    Wanted,
    choose_for_talk,
    claude_offers,
    named,
    newest,
    takes,
    wanted_in,
    why_not,
)
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.spec._ai_model_types import Level as Tier
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel.modules.heinzel._levels import LevelChoice
    from heinzel.modules.heinzel._plugin_choice import PluginTurnChoice

Request = Annotated[RequestId, Field(description="A stable client request id; reuse it only for an exact retry.")]
Identity = Annotated[SessionId, Field(description="The stable personal session id returned by new-chat or sessions.")]
_FIRST = {None: 0, "high": 1, "medium": 2, "low": 3}
"""The order to show: the one beyond the levels, then the strongest first."""


class EffortOffer(BaseModel):
    """One way for a model to think."""

    effort: Effort = Field(description="What set-chat-model takes.")
    title: str = Field(description="What a person reads, e.g. `Extra high`.")


class TalkOffer(BaseModel):
    """One model of the Heinzel's AI."""

    model: str = Field(description="What set-chat-model takes.")
    title: str = Field(description="Its name for a person, e.g. `Sonnet 5.6`.")
    line: str = Field(description="One plain line on what it is good for; may be empty.")
    efforts: list[EffortOffer] = Field(description="The efforts it takes, the least first; empty when it takes none.")
    usual_effort: Effort | None = Field(description="Its effort when nobody chooses one; none when it takes none.")
    usable: bool = Field(description="Whether the next answer can run on it.")
    why_not: str = Field(description="Why it can't be used now, in a sentence; empty when it can.")


class TalkChosen(BaseModel):
    """What somebody chose for this chat."""

    model: str | None = Field(description="The model; none where only the effort was chosen.")
    effort: Effort | None = Field(description="The effort; none where only the model was chosen.")
    by: Literal["person", "heinzel"] = Field(description="Who chose it.")


class ChatModel(BaseModel):
    """What the talk with a Heinzel runs on, and what it could run on."""

    session_id: SessionId = Field(description="The Heinzel.")
    provider: str | None = Field(description="The way to the AI it runs on.")
    company: str = Field(description="Whose models these are; empty when hz can't say.")
    chosen: TalkChosen | None = Field(description="What was chosen for this chat; none: the Heinzel's level decides.")
    next: RanOn | None = Field(description="What the next answer runs on; none when it can't start, see `problem`.")
    usual: RanOn | None = Field(description="What it would be without a choice, and what its jobs begin from.")
    models: list[TalkOffer] = Field(description="The models to choose from, in the order to show them.")
    problem: str | None = Field(description="Why no answer can start now, in a sentence; none when one can.")
    limit: str | None = Field(description="The setting whose limit in dollars is that reason; else none.")


def run_of(choice: "PluginTurnChoice | LevelChoice", offers: list[ModelOffer]) -> RanOn | None:
    """What a choice runs on, in words; None where its AI names no model."""
    offered: ModelOffer | None = getattr(choice, "offer", None)  # of a plugin; the other kind has the bare id
    model: str | None = offered.id if offered is not None else getattr(choice, "model", None)
    if model is None:
        return None
    offer = next((each for each in offers if each.id == model), None)
    return ran_on(model, short(offer.label) if offer is not None else model, choice.effort)


def _tried[T](read: Callable[[], T]) -> tuple[T | None, str | None]:
    try:
        return read(), None
    except HeinzelError as exc:
        return None, str(exc)


def way_of(chat: UserChatService, session: str | None) -> tuple[str | None, str, list[ModelOffer]]:
    """The way to the AI the Heinzel is on, whose models it brings, and these."""
    access = chat.access_of(session)
    if access == CLAUDE_CODE:
        return access, "Anthropic", claude_offers(chat.names_kept)
    if access is None or (source := chat.source_of(access)) is None:
        return access, "", []
    offers, _note = list_offers(source)
    offers = sorted((each for each in offers), key=lambda each: _FIRST[each.level])
    return access, source.goes_to or "", offers


def talk_offers(offers: list[ModelOffer], tier: Tier) -> list[TalkOffer]:
    """The models as a person chooses from them; `tier`: the level that says how hard one thinks without a choice."""
    return [
        TalkOffer(
            model=offer.id,
            title=short(offer.label),
            line=offer.description,
            efforts=[EffortOffer(effort=each, title=EFFORT_TITLES[each]) for each in offer.efforts]
            if offer.thinking is not None
            else [],
            usual_effort=effort_for(offer, offer.level or tier),
            usable=not why_not(offer),
            why_not=why_not(offer),
        )
        for offer in offers
    ]


def chat_model_view(chat: UserChatService, crud: SessionCrud, session: str) -> ChatModel:
    """What the next answer runs on and what could be chosen, without starting one."""
    way, problem = _tried(lambda: way_of(chat, session))
    access, company, offers = way if way is not None else (None, "", [])
    kept = newest(crud.repository.control_read(session).events)
    wanted = wanted_in(kept).on(access) if access is not None else Wanted()
    following, refused = _tried(lambda: chat.runs_on(session, wanted))
    usual, _ = _tried(lambda: chat.runs_on(session, Wanted()))
    problem = problem or refused or chat.access_problem(session)
    tier = asked_as(crud.intelligence(session)[0].level)[0]
    counts = kept is not None and wanted != Wanted() and (wanted.model or wanted.effort)
    return ChatModel(
        session_id=session,
        provider=access,
        company=company,
        chosen=TalkChosen(
            model=wanted.model,
            effort=wanted.effort,
            by="heinzel" if kept is not None and kept.data.get("by") == "heinzel" else "person",
        )
        if counts
        else None,
        next=run_of(following, offers) if following is not None and problem is None else None,
        usual=run_of(usual, offers) if usual is not None else None,
        models=talk_offers(offers, tier),
        problem=problem,
        limit=limit_behind(crud, session, problem),
    )


def would_run(chat: UserChatService, session: str, wanted: Wanted) -> RanOn:
    """What the next answer would run on with this choice.

    Raises:
        HeinzelError: If none can start on it.
    """
    if (run := run_of(chat.runs_on(session, wanted), way_of(chat, session)[2])) is None:
        msg = "This AI names no models, so hz can't say what it runs on"
        raise HeinzelError(msg)
    return run


def wanted_now(
    chat: UserChatService, crud: SessionCrud, session: str, model: str | None, effort: Effort | None
) -> Wanted:
    """The choice of the talk as it would be with this `model` and `effort`; nothing given stays as it is.

    Raises:
        HeinzelError: If nothing is asked, or this AI has no such model or the model doesn't take the effort.
    """
    if model is None and effort is None:
        msg = "Say what to change: a model, an effort or both"
        raise HeinzelError(msg)
    access, _, offers = way_of(chat, session)
    if model == "":
        return Wanted(None, effort, access)
    now = wanted_in(newest(crud.repository.control_read(session).events)).on(access or "")
    if not offers:
        msg = "This AI names no models, so there is none to choose here"
        raise HeinzelError(msg)
    offer = named(offers, model) if model is not None else None
    if offer is None and effort is not None:
        run = run_of(chat.runs_on(session, Wanted(now.model, None, access)), offers)
        offer = next((each for each in offers if run is not None and each.id == run.model), None)
    if effort is not None and offer is not None:
        takes(offer, effort)
    elif offer is not None and now.effort is not None and now.effort in offer.efforts and offer.thinking is not None:
        effort = now.effort
    return Wanted(offer.id if model is not None and offer is not None else now.model, effort, access)


def register_talk_operations(module: Module) -> None:
    """Declare what the chat runs on and the press that changes it; no agent has either."""

    @module.operation(private=True, heads={"cli", "web", "api-private"}, audience="everyday")
    def chat_model(chat: UserChatService, service: SessionCrud, session_id: Identity) -> ChatModel:
        """Show the model and effort of the talk with a Heinzel, and what there is to choose from."""
        return chat_model_view(chat, service, session_id)

    @module.operation(
        private=True, read_only=False, heads={"cli", "web", "api-private"}, audience="everyday", agents="never"
    )
    def set_chat_model(  # noqa: PLR0913, PLR0917 - flat private body
        chat: UserChatService,
        service: SessionCrud,
        current: CurrentUser,
        session_id: Identity,
        request_id: Request,
        model: Annotated[
            str | None,
            Field(
                description="A model chat-model offers, e.g. `haiku`; empty: back to the usual; null leaves it.",
                max_length=200,
            ),
        ] = None,
        effort: Annotated[Effort | None, Field(description="low, medium, high, xhigh or max; null leaves it.")] = None,
    ) -> ChatModel:
        """Choose the model and effort of a talk with a Heinzel, from its next answer on; its jobs keep theirs."""
        from heinzel.modules.heinzel._job_operations import owner_only  # noqa: PLC0415 - an hz in the middle of its update lacks it

        owner_only(current)
        choose_for_talk(service, session_id, wanted_now(chat, service, session_id, model, effort), request_id)
        return chat_model_view(chat, service, session_id)
