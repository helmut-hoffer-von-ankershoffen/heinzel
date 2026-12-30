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

from heinzel import Kernel, Module
from heinzel.modules.system.place._models import PlaceSettings, PlacesView, WorkspaceTown
from heinzel.modules.system.place._moved_places import MovedPlaceService
from heinzel.modules.system.place._named_models import NamedPlacesView
from heinzel.modules.system.place._named_places import NamedPlaceService
from heinzel.modules.system.place._service import PlaceService
from heinzel.services.core import _jobs_changed
from heinzel.spec._moved_places import MovedPlaces
from heinzel.spec._named_places import NamedPlaces
from heinzel.spec._place import Places  # not from heinzel: an older hz that updates itself lacks it there

module = Module("place", "Where you are and where this workspace runs, for the weather, the time and your Heinzels.")
module.settings(PlaceSettings)
module.service(PlaceService)
module.service(Places, PlaceService)  # the Heinzels, the web head and a weather plugin ask it by this type
module.service(NamedPlaceService)
module.service(NamedPlaces, NamedPlaceService)  # the places the person named, for rules, Heinzels and the web head
module.service(MovedPlaces, MovedPlaceService)  # those that come with a Heinzel from another workspace of the person

_HEADS: Final = frozenset({"cli", "web"})
Device = Annotated[str | None, Field(description="Which device, as `show` lists it; this one when left out.")]
Named = Annotated[str, Field(min_length=1, max_length=64, description="The place, by its name or its id.")]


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


def render_named(result: NamedPlacesView) -> RenderableType:
    """The places the person named, and what tells when they come and go."""
    if not result.on:
        return Text("“Places you name” is switched off in Settings.")
    lines = [
        f"{each.name}: {each.where or 'no town near it'}, up to {each.km:g} km, "
        + ("you are there" if each.near else "you are not there" if each.near is False else each.why)
        for each in result.places
    ]
    told = [f"Your {result.tells.name.split()[-1]} tells when you come and go."] if result.tells is not None else []
    empty = [] if lines else ["No place is named yet. Tell a Heinzel “I'm at home now”."]
    return Text("\n".join([*lines, *empty, *told, *filter(None, [result.missing])]))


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
    places: NamedPlaceService,
    *,
    know: Annotated[bool | None, Field(description="Whether hz may know where the device is; off forgets it.")] = None,
    jobs: Annotated[bool | None, Field(description="Whether jobs and alerts use its place.")] = None,
    device: Device = None,
) -> PlacesView:
    """Change whether hz knows where a device is, and whether your jobs and alerts use it."""
    view = service.switch(know=know, jobs=jobs, device=device)
    places.tidy()
    return view


@module.operation(read_only=False, render=render, private=True, heads=_HEADS, audience="everyday", agents="never")
def forget(
    service: PlaceService,
    places: NamedPlaceService,
    device: Annotated[
        str | None, Field(description="Which device, or `workspace` for this Mac; this device when left out.")
    ] = None,
) -> PlacesView:
    """Forget the place of a device, or of the workspace, at once."""
    view = service.forget(device)
    places.tidy()
    return view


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


@module.operation(render=render_named, private=True, heads=_HEADS, audience="everyday")
def named(service: NamedPlaceService) -> NamedPlacesView:
    """List the places you named, whether you are there, and which device tells it."""
    return service.view()


@module.operation(
    name="name-here",
    read_only=False,
    render=render_named,
    private=True,
    heads=_HEADS,
    audience="everyday",
    agents="never",
)
def name_here(
    service: NamedPlaceService,
    kernel: Kernel,
    name: Annotated[str, Field(min_length=1, max_length=40, description="What you call it: home, work or any other.")],
) -> NamedPlacesView:
    """Name the place where you are now; one that has this name already moves here."""
    service.name_here(name)
    _jobs_changed.tell(kernel.settings.state_dir)
    return service.view()


@module.operation(
    name="change-named",
    read_only=False,
    render=render_named,
    private=True,
    heads=_HEADS,
    audience="everyday",
    agents="never",
)
def change_named(
    service: NamedPlaceService,
    kernel: Kernel,
    place: Named,
    *,
    name: Annotated[str | None, Field(max_length=40, description="What you call it from now on.")] = None,
    km: Annotated[float | None, Field(description="How near counts as being there, 0.2 to 100 kilometres.")] = None,
) -> NamedPlacesView:
    """Call a place you named something else, or change how near counts as being there."""
    service.change(service.the_id(place), name=name, km=km)
    _jobs_changed.tell(kernel.settings.state_dir)
    return service.view()


@module.operation(
    name="forget-named",
    read_only=False,
    render=render_named,
    private=True,
    heads=_HEADS,
    audience="everyday",
    agents="never",
)
def forget_named(
    service: NamedPlaceService,
    kernel: Kernel,
    place: Named,
    *,
    sure: Annotated[bool, Field(description="Also when tasks need it; that part is then not known.")] = False,
) -> NamedPlacesView:
    """Forget a place you named."""
    service.forget_unless_needed(service.the_id(place), sure=sure)
    _jobs_changed.tell(kernel.settings.state_dir)
    return service.view()


@module.operation(
    name="restore-named",
    read_only=False,
    render=render_named,
    private=True,
    heads=_HEADS,
    audience="everyday",
    agents="never",
)
def restore_named(  # noqa: PLR0913, PLR0917 - a place as `named` listed it
    service: NamedPlaceService,
    kernel: Kernel,
    place: Annotated[str, Field(min_length=1, max_length=64, description="The id it had in the list.")],
    name: Annotated[str, Field(min_length=1, max_length=40, description="What it was called.")],
    km: Annotated[float, Field(description="How near counted as being there, in kilometres.")],
    point: Annotated[str, Field(min_length=1, max_length=64, description="Which point it was, by its id in the list.")],
) -> NamedPlacesView:
    """Undo: bring a place back that you forgot, within a day."""
    service.bring_back(place, name=name, km=km, point=point)
    _jobs_changed.tell(kernel.settings.state_dir)
    return service.view()


__all__ = [
    "NamedPlaceService",
    "NamedPlacesView",
    "PlaceService",
    "PlaceSettings",
    "PlacesView",
    "WorkspaceTown",
    "module",
]
