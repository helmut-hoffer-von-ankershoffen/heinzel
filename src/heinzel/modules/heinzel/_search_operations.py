"""What a Heinzel searched for in the web, and your answer to a search it asks for (ADR 0213).

The answer is a press in the signed-in app and comes from nowhere else, as for a question about your data (ADR 0193).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._search_journal",
    "heinzel.modules.heinzel._search_standing",
    "heinzel.modules.heinzel._search_try",
    "heinzel.modules.heinzel._session_crud",
]

from typing import Annotated, Literal

from pydantic import Field, SecretStr
from rich.console import RenderableType

from heinzel import CurrentUser, HeinzelError, Kernel, Module
from heinzel.kernel import PRIVATE_WRITE
from heinzel.kernel.ai._agent_writes import caller_or_none
from heinzel.modules.heinzel._search_journal import DONE, READ, open_question, pages, press, searches
from heinzel.modules.heinzel._search_models import HeinzelSearches, SearchStanding, TurnSearches
from heinzel.modules.heinzel._search_standing import set_key, standing
from heinzel.modules.heinzel._search_try import SearchTried, try_key
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import RequestId, SessionId
from heinzel.spec._model import BaseModel

Key = Annotated[SecretStr, Field(min_length=1, max_length=4096, description="The key, as the service shows it.")]
Identity = Annotated[SessionId, Field(description="The stable personal session id returned by new-chat or sessions.")]


class SearchAnswered(BaseModel):
    """Your answer, and the message that carries it back into the conversation."""

    request_id: RequestId = Field(description="The accepted message to have answered now.")
    message: str = Field(description="What the message says, in hz's own words.")


def _pressed(current: CurrentUser, where: str = "Answer this on the card in the app's chat") -> None:
    """Hold an answer to a press of the owner in the signed-in app.

    Raises:
        HeinzelError: If it comes from anywhere or anybody else.
    """
    context, caller = current.context(), caller_or_none()
    if (
        context.principal != current.owner()
        or PRIVATE_WRITE not in context.permissions
        or (caller is not None and caller.kind != "person")
    ):
        msg = "Only you decide what a Heinzel searches for, and no agent does it for you"
        raise HeinzelError(msg)
    if context.authentication not in {"web-session", "web-device"}:
        msg = f"{where}; a yes is only ever a press there"
        raise HeinzelError(msg)


def _render(result: HeinzelSearches) -> RenderableType:
    from heinzel.modules.heinzel._search_render import render_searches  # noqa: PLC0415 - only a terminal draws it

    return render_searches(result)


def _render_standing(result: SearchStanding) -> RenderableType:
    from heinzel.modules.heinzel._search_render import render_standing  # noqa: PLC0415 - only a terminal draws it

    return render_standing(result)


def _turns(service: SessionCrud, session: str) -> list[TurnSearches]:
    """What its newest answers looked up, oldest first: the turns have their order from the journal."""
    searched, read = searches(service, session), pages(service, session)
    began = {
        event.turn: event.seq
        for event in reversed(service.repository.control_read(session).events)
        if event.kind in {DONE, READ}
    }
    turns = sorted(searched.keys() | read.keys(), key=lambda turn: began.get(turn, 0))
    return [TurnSearches(turn_id=turn, searched=searched.get(turn, []), read=read.get(turn, [])) for turn in turns]


def register_search_operations(module: Module) -> None:
    """Declare what a person sees and decides about a Heinzel's searches."""

    @module.operation(private=True, heads={"cli", "web", "api-private"}, audience="everyday", render=_render)
    def web_searches(service: SessionCrud, session_id: Identity) -> HeinzelSearches:
        """Show what this Heinzel looked up in the web, and the search or the page it asks you to allow."""
        return HeinzelSearches(
            session_id=session_id,
            question=open_question(service, session_id),
            turns=_turns(service, session_id),
        )

    @module.operation(private=True, heads={"cli", "web", "api-private"}, audience="everyday", render=_render_standing)
    def web_search_standing(service: SessionCrud, kernel: Kernel) -> SearchStanding:
        """Show who searches the web for your Heinzels, and how many searches are left this month; asks nobody."""
        return standing(kernel, service)

    # Web only by design, like the key of a plugin's AI: on the command line `hz system credential set` does it.
    @module.operation(private=True, read_only=False, heads={"web"}, audience="everyday")
    def set_web_search_key(kernel: Kernel, service: SessionCrud, value: Key) -> SearchStanding:
        """Give your search service the key you typed; it is kept in your keychain and never shown again.

        Raises:
            HeinzelError: If there is no service, or the key can't be kept; never with the key in the message.
        """
        set_key(kernel, value.get_secret_value().strip())
        return standing(kernel, service)

    @module.operation(private=True, read_only=False, heads={"web"}, audience="everyday")
    def remove_web_search_key(kernel: Kernel, service: SessionCrud) -> SearchStanding:
        """Remove the key of your search service from your keychain.

        Raises:
            HeinzelError: If there is no service, or the keychain can't remove it.
        """
        set_key(kernel, None)
        return standing(kernel, service)

    @module.operation(private=True, read_only=False, heads={"web"}, audience="everyday", agents="never")
    def try_web_search_key(kernel: Kernel, service: SessionCrud, current: CurrentUser) -> SearchTried:
        """Try your search key with one paid search for fixed words, and keep nothing of the answer.

        Raises:
            HeinzelError: If there is no service, or it is not you who pressed in the app.
        """
        _pressed(current, "Try the key with its button in Settings")
        return try_key(kernel, service)

    @module.operation(private=True, read_only=False, heads={"web"}, audience="everyday", agents="never")
    def answer_web_search(
        service: SessionCrud,
        current: CurrentUser,
        session_id: Identity,
        question: Annotated[str, Field(pattern=r"^search-[0-9a-f]{32}$", description="The question you answer.")],
        answer: Annotated[
            Literal["yes", "no"], Field(description="`yes` sends exactly these words, once; `no` sends nothing.")
        ],
    ) -> SearchAnswered:
        """Allow a Heinzel the search or the page on its card, or not; only your own press counts."""
        _pressed(current)
        message = press(service, session_id, question, answer)
        return SearchAnswered(request_id=message.request_id, message=message.text)
