"""The place module of system: where you are and where the workspace runs, each with its clock (ADR 0251).

The device you write from says where you are, with your yes; the Heinzel app on the workspace's own Mac says where that
Mac is. hz keeps the newest place of each and no earlier one, and names the town from its own list; only a town that
isn't in it is asked online, while that is switched on. No agent can set or switch any of it, and one from outside hears
at most the workspace's town.
"""

from typing import Annotated, Final

from pydantic import Field
from rich.console import RenderableType
from rich.text import Text

from heinzel import Module, Places
from heinzel.modules.system.place._models import PlaceSettings, PlacesView, WorkspaceTown
from heinzel.modules.system.place._service import PlaceService

module = Module("place", "Where you are and where this workspace runs, for the weather, the time and your Heinzels.")
module.settings(PlaceSettings)
module.service(PlaceService)
module.service(Places, PlaceService)  # the Heinzels, the web head and a weather plugin ask it by this type

_HEADS: Final = frozenset({"cli", "web"})
Device = Annotated[str | None, Field(description="Which device, as `show` lists it; this one when left out.")]


def render(result: PlacesView) -> RenderableType:
    """Both places, each with its clock."""
    lines = [f"You:       {result.you.note} Your clock: {result.you.time:%a %H:%M} ({result.you.clock})"]
    lines.append(
        f"Workspace: {result.workspace.note} Its clock: {result.workspace.time:%a %H:%M} ({result.workspace.clock})"
    )
    if result.together:
        lines.append("Both are one place.")
    if not result.towns:
        lines.append("hz has no list of towns here, so it can't name one.")
    lines += sorted({said.place.credit for said in (result.you, result.workspace) if said.place and said.place.credit})
    lines += [f"  {each.id}  {each.name}{', this one' if each.this else ''}" for each in result.devices]
    return Text("\n".join(lines))


def render_town(result: WorkspaceTown) -> RenderableType:
    """The workspace's town and clock."""
    unnamed = "A place hz has no name for" if result.known else "Not known"
    credit = f"\n{result.credit}" if result.credit else ""
    return Text(f"{', '.join(filter(None, (result.town, result.country))) or unnamed} ({result.clock}){credit}")


@module.operation(render=render, private=True, heads=_HEADS, audience="everyday")
def show(service: PlaceService) -> PlacesView:
    """Show where you are and where this workspace runs, with the clock of each."""
    return service.view()


@module.operation(render=render_town)
def town(service: PlaceService) -> WorkspaceTown:
    """Tell the town and the time zone this workspace runs in; never where its person is."""
    return service.for_others()


@module.operation(read_only=False, render=render, private=True, heads=_HEADS, audience="everyday", agents="never")
def switch(
    service: PlaceService,
    *,
    know: Annotated[bool | None, Field(description="Whether hz may know where the device is; off forgets it.")] = None,
    jobs: Annotated[bool | None, Field(description="Whether jobs and alerts use its place and clock.")] = None,
    device: Device = None,
) -> PlacesView:
    """Change whether hz knows where a device is, and whether your jobs and alerts use it."""
    return service.switch(know=know, jobs=jobs, device=device)


@module.operation(read_only=False, render=render, private=True, heads=_HEADS, audience="everyday", agents="never")
def forget(
    service: PlaceService,
    device: Annotated[
        str | None, Field(description="Which device, or `workspace` for this Mac; this device when left out.")
    ] = None,
) -> PlacesView:
    """Forget the place of a device, or of the workspace, at once."""
    return service.forget(device)


@module.operation(
    name="look-up", read_only=False, render=render, private=True, heads=_HEADS, audience="everyday", agents="never"
)
def look_up(service: PlaceService) -> PlacesView:
    """Find the town set by hand, online when hz's own list doesn't have it; takes 5 seconds at most."""
    return service.look_up()


@module.operation(
    name="tell-others", read_only=False, render=render, private=True, heads=_HEADS, audience="everyday", agents="never"
)
def tell_others(
    service: PlaceService,
    *,
    tell: Annotated[bool, Field(description="Whether other programs may hear the workspace's town.")],
) -> PlacesView:
    """Change whether other programs, such as an agent over MCP, may hear the workspace's town."""
    return service.tell_others(tell=tell)


__all__ = ["PlaceService", "PlaceSettings", "PlacesView", "WorkspaceTown", "module"]
