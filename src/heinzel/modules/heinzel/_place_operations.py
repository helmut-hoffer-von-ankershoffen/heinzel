"""The list behind "+" and in Settings: which places there are, what each needs, and the presses on a row (ADR 0216).

hz's MCP client knows the places (`McpPlaces`); here each row gets this Heinzel's yes for its jobs beside it. In a chat
its person watches, a Heinzel can use every place that is ready: a look runs, a change waits on a card. All of this is
the person's: no agent sees the list as a tool, or presses anything on it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._chat_places",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._job_places",
    "heinzel.modules.heinzel._job_reader",
    "heinzel.modules.heinzel._session_crud",
]

from typing import Annotated, Any, Final, Literal

from pydantic import Field
from rich.console import RenderableType
from rich.text import Text

from heinzel import CurrentUser, HeinzelError, Kernel, Module
from heinzel.modules.heinzel._chat_places import off_here, switch_here
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_models import Access
from heinzel.modules.heinzel._job_operations import HEADS, _owner  # pyright: ignore[reportPrivateUsage]
from heinzel.modules.heinzel._job_place_models import MayTools
from heinzel.modules.heinzel._job_places import MCP, tool_words
from heinzel.modules.heinzel._job_reader import is_the_owner
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.services.core._computer import computer_name
from heinzel.services.core._heinzel_news import tell
from heinzel.services.session._tool_places import GONE, McpPlace, McpPlaces, SignInsNow, Source, State
from heinzel.spec._model import BaseModel

ByItself = Literal["no", "asked", "looks", "changes"]
_CHAT: Final = r"^hz-[0-9A-HJKMNP-TV-Z]{26}$"
Place = Annotated[str, Field(max_length=200, description="The place, as `tool-places` names it.")]


class PlaceFault(BaseModel):
    """What went wrong at a place the last time."""

    text: str = Field(description="What it was, in plain words.")
    at: str = Field(description="When, as an ISO time.")


class ToolPlace(BaseModel):
    """One place whose tools a Heinzel can use, or could: an MCP server."""

    place: str = Field(description="What the presses on this row take; it says nothing about the place.")
    name: str = Field(description="What people call it.")
    about: str = Field(description="What it is for, in one sentence; empty if hz doesn't know.")
    letter: str = Field(description="One or two letters for its round mark.")
    picture: str | None = Field(default=None, description="A picture of the page's own set, by name; none: the letter.")
    tools: int | None = Field(description="How many tools it has; none while hz has not asked.")
    state: State = Field(
        description="`ready` needs no sign-in, `signed-in` has one, `sign-in` waits for a press on Connect, `expired` "
        "for another one, `in-claude` for the person to connect it in Claude at `link` (without one Claude could not "
        "reach it: refresh it), `off` is not switched on, `not-possible` can't be used from hz, and `why` says what "
        "the person can do. `unknown` never answered hz: "
        "it is asked right now, unless `last_fault` says why not; look again in a second."
    )
    why: str = Field(description="Why it can't be used, or needs another press; else empty.")
    signing_in: str | None = Field(description="The sign-in that runs there now, by its id; none if there is none.")
    account: str = Field(description="As whom the person is signed in; empty if the place doesn't say.")
    since: str | None = Field(description="Since when, as an ISO time.")
    off_here: bool = Field(
        default=False,
        description="Whether the person switched it off for this Heinzel's chat; `state` says how the place itself is.",
    )
    by_itself: ByItself = Field(
        description="What this Heinzel may do there in its jobs: nothing, nothing yet as the question is open, look, "
        "or look and prepare changes."
    )
    yes_as: str | None = Field(description="What `ask-access` calls it; none while it can't be asked for.")
    last_used: str | None = Field(description="When a Heinzel used it last, as an ISO time.")
    last_fault: PlaceFault | None = Field(description="What went wrong there the last time.")
    source: Source = Field(
        description="Whether hz knows it by itself, Claude's or Codex's settings have it, the person added it, or it "
        "is connected in their Claude `account`."
    )
    link: str = Field(default="", description="The page in Claude where the person connects it; else empty.")
    needs_files: bool = Field(
        default=False,
        description="Whether macOS keeps it from what it reads until the person allows Full Disk Access "
        "(`open-file-access`).",
    )


class ClaudeAccount(BaseModel):
    """How the person's Claude account stands as a source of connectors."""

    asking: bool = Field(description="Whether hz is asking it right now; look again in a second.")
    could: int = Field(description="How many of its connectors work and are off here; `use-account` switches them on.")
    says: str = Field(description="What keeps hz from using it, in one line; empty if nothing does.")


class HiddenPlace(BaseModel):
    """A place the person took off the list."""

    place: str = Field(description="What `show-place` takes.")
    name: str = Field(description="What people call it.")


class ToolPlaces(BaseModel):
    """The places whose tools Heinzels can use here, or could."""

    places: list[ToolPlace] = Field(description="In the order to show them: what can be used comes first.")
    hidden: list[HiddenPlace] = Field(description="What the person removed and can bring back.")
    machine: str = Field(description="What people call the computer hz runs on; a sign-in is finished there.")
    here: bool = Field(description="Whether the page that asks runs on that computer.")
    account: ClaudeAccount | None = Field(
        default=None, description="The person's Claude account; none where hz does not use it."
    )


class PlaceRefreshed(ToolPlaces):
    """The list after one place was asked again what it offers."""

    said: str = Field(description="What came of it, in one sentence.")
    came: list[str] = Field(default_factory=list[str], description="The tools that are new, as words.")
    went: list[str] = Field(default_factory=list[str], description="The tools that are gone, as words.")
    waits: list[str] = Field(
        default_factory=list[str],
        description="Those of the new ones that change something: this Heinzel's jobs need another yes for them.",
    )


def render_tool_places(result: ToolPlaces) -> RenderableType:
    """One line for each place, and what it needs."""
    lines = [
        f"{each.name}  {each.state}  ({each.place}){f'  {each.why}' if each.why else ''}" for each in result.places
    ]
    return Text("\n".join([*([result.said] if isinstance(result, PlaceRefreshed) else []), *lines]) or "No places.")


def _here(kernel: Kernel) -> McpPlaces:
    return kernel.resolve(McpPlaces) if kernel.provides(McpPlaces) else McpPlaces()


def _tell(kernel: Kernel) -> None:
    """Say to every window that the list for all Heinzels is another one; it stands in no journal."""
    tell(kernel.resolve(CurrentUser).directory.parent, "", "places")


def _off(kernel: Kernel, session: str | None) -> frozenset[str]:
    """What is off in this chat alone."""
    return off_here(kernel.resolve(SessionCrud).repository.control_read(session).events) if session else frozenset()


def _yes(kernel: Kernel, session: str | None) -> dict[str, ByItself]:
    """What the jobs of one Heinzel may use, by the place's name in a yes."""
    if session is None:
        return {}
    stands = JobJournal(kernel.resolve(SessionCrud)).standing(session)
    asked = [ask.access for ask in stands.asks if ask.access is not None]
    found: dict[str, ByItself] = {may.place: "asked" for may in _tools(*asked)}
    yes: dict[str, ByItself] = {may.place: "changes" if may.changes else "looks" for may in _tools(stands.access)}
    return found | yes


def _tools(*given: Access) -> list[MayTools]:
    return [may for access in given for may in access.may if isinstance(may, MayTools)]


def _row(each: McpPlace, yes: dict[str, ByItself], signing: str | None, *, off: bool) -> ToolPlace:
    named = f"{MCP}{each.namespace}" if each.namespace else None
    return ToolPlace(
        place=each.place,
        name=each.name,
        about=each.about,
        letter=each.letter,
        tools=each.tools,
        state=each.state,
        why=each.why,
        signing_in=signing,
        account=each.account,
        since=each.since,
        off_here=off,
        by_itself=yes.get(named, "no") if named is not None else "no",
        yes_as=named,
        last_used=each.last_used,
        last_fault=PlaceFault(text=each.last_fault[0], at=each.last_fault[1]) if each.last_fault else None,
        source=each.source,
        link=each.link,
        needs_files=each.needs_files,
    )


def _list(kernel: Kernel, current: CurrentUser, session: str | None = None) -> dict[str, Any]:
    """The list as it stands now, with the yes of `session`."""
    here, yes, off = _here(kernel), _yes(kernel, session), _off(kernel, session)
    rows = here.places()  # first: whoever looks has the account asked
    claude = here.account()
    now = kernel.resolve(SignInsNow) if kernel.provides(SignInsNow) else SignInsNow()
    return {
        "places": [_row(each, yes, now.running(each.place), off=each.place in off) for each in rows],
        "hidden": [HiddenPlace(place=place, name=name) for place, name in here.hidden()],
        "machine": computer_name(),
        "here": current.context().authentication != "web-device",  # a phone or another computer that was paired
        "account": ClaudeAccount(asking=claude.asking, could=claude.could, says=claude.says) if claude else None,
    }


def _switch(kernel: Kernel, place: str, session: str | None, *, on: bool) -> None:
    """Switch a place for all Heinzels, or in the chat of one.

    Raises:
        HeinzelError: If there is no such place, or it can't be kept.
    """
    if session is None:
        _here(kernel).switch(place, on=on)
        _tell(kernel)
        return
    if place not in {each.place for each in _here(kernel).places()}:
        raise HeinzelError(GONE)
    switch_here(kernel.resolve(SessionCrud), session, place, on=on)


def _count(count: int, what: str) -> str:
    return f"{count} tool{'' if count == 1 else 's'} {'is' if count == 1 else 'are'} {what}"


def register_place_operations(module: Module) -> None:
    """Add the list and its presses to the Heinzels' module."""
    _register_steps(module)

    @module.operation(private=True, heads=HEADS, audience="everyday", render=render_tool_places)
    def tool_places(
        kernel: Kernel,
        current: CurrentUser,
        session_id: Annotated[
            str | None, Field(pattern=_CHAT, description="The Heinzel whose yes stands on each row; none in Settings.")
        ] = None,
    ) -> ToolPlaces:
        """List the places whose tools your Heinzels can use, and what each needs; none is asked.

        Raises:
            HeinzelError: If an agent asks.
        """
        if not is_the_owner(current):  # the list of Today's cards runs reads for an agent, too
            msg = "Only you see which places your Heinzels can use"
            raise HeinzelError(msg)
        return ToolPlaces(**_list(kernel, current, session_id))

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=render_tool_places
    )
    def refresh_place(kernel: Kernel, current: CurrentUser, place: Place) -> PlaceRefreshed:
        """Ask a place anew which tools it has."""
        _owner(current)
        try:
            new = _here(kernel).refresh(place)
        except HeinzelError as exc:
            return PlaceRefreshed(**_list(kernel, current), said=f"{exc}.")
        _tell(kernel)
        said = [_count(len(new.came), "new")] * bool(new.came) + [_count(len(new.went), "gone")] * bool(new.went)
        return PlaceRefreshed(
            **_list(kernel, current),
            said=f"{', '.join(said)}." if said else "Nothing changed.",
            came=tool_words(new.came),
            went=tool_words(new.went),
            waits=tool_words(new.changing),
        )

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=render_tool_places
    )
    def switch_place(
        kernel: Kernel,
        current: CurrentUser,
        place: Place,
        on: Annotated[bool, Field(description="Whether your Heinzels may use it.")],
        session_id: Annotated[
            str | None, Field(pattern=_CHAT, description="Only for this Heinzel's chat, from its next question on.")
        ] = None,
    ) -> ToolPlaces:
        """Switch a place on or off, for all your Heinzels or for one chat; jobs go by their own yes.

        Raises:
            HeinzelError: If there is no such place, or it can't be kept.
        """
        _owner(current)
        _switch(kernel, place, session_id, on=on)
        return ToolPlaces(**_list(kernel, current, session_id))

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=render_tool_places
    )
    def add_place(
        kernel: Kernel,
        current: CurrentUser,
        address: Annotated[str, Field(max_length=2000, description="Its https address, from the page of its maker.")],
        name: Annotated[str | None, Field(max_length=60, description="What you call it.")] = None,
    ) -> ToolPlaces:
        """Put an MCP server on your list by its address."""
        _owner(current)
        _here(kernel).add(address, name)
        _tell(kernel)
        return ToolPlaces(**_list(kernel, current))

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=render_tool_places
    )
    def remove_place(kernel: Kernel, current: CurrentUser, place: Place) -> ToolPlaces:
        """Take a place off your list and disconnect it; other apps keep theirs."""
        _owner(current)
        _here(kernel).remove(place)
        _tell(kernel)
        return ToolPlaces(**_list(kernel, current))

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=render_tool_places
    )
    def show_place(kernel: Kernel, current: CurrentUser, place: Place) -> ToolPlaces:
        """Bring back a place you removed."""
        _owner(current)
        _here(kernel).show(place)
        _tell(kernel)
        return ToolPlaces(**_list(kernel, current))


def _register_steps(module: Module) -> None:
    """Add the presses that are about no single row: the Claude account, and what macOS has to allow."""

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=render_tool_places
    )
    def use_account(kernel: Kernel, current: CurrentUser) -> ToolPlaces:
        """Switch on every connector that works in your Claude account; each can be switched off again."""
        _owner(current)
        _here(kernel).use_account()
        _tell(kernel)
        return ToolPlaces(**_list(kernel, current))

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=render_tool_places
    )
    def open_file_access(kernel: Kernel, current: CurrentUser) -> ToolPlaces:
        """Open Full Disk Access in System Settings, where you allow hz to read what a connector needs."""
        _owner(current)
        _here(kernel).open_files()
        return ToolPlaces(**_list(kernel, current))


__all__ = ["PlaceRefreshed", "ToolPlace", "ToolPlaces", "register_place_operations"]
