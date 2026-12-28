"""A picture of one of hz's own pages as you see it, for whoever builds a page and wants to look at it.

`hz shot heinzel --width 440 --dark` opens the page in a browser of its own, without a window, and writes a PNG. The
browser looks with a session that may only look and ends with the picture: nothing on the page is pressed or sent, and
no token is shown. `--open` shows a plugin's footer pane, which the app opens by its address. The command is on the
command line only (`_who`): no Heinzel and no plugin reads your pages through it.
"""

from pathlib import Path
from typing import Annotated

from pydantic import Field
from rich.console import RenderableType

from heinzel import CurrentUser, Kernel, Module, ViewLet
from heinzel.modules.shot._models import Look, Shot
from heinzel.spec._picture_sessions import PictureSessions

module = Module("shot", "A picture of one of hz's own pages, as you see it.")


def render_shot(shot: Shot) -> RenderableType:
    """Where the picture is, its size, and what may differ from the page you see."""
    from heinzel.modules.shot._render import render_shot as render  # noqa: PLC0415 - loaded only when rendered

    return render(shot)


@module.operation(heads={"cli"}, read_only=False, agents="never", render=render_shot)
def shot(  # noqa: PLR0913, PLR0917 - one option per thing to choose
    kernel: Kernel,
    user: CurrentUser,
    sessions: PictureSessions,
    page: Annotated[
        str,
        Field(description="The page's path inside hz, such as `heinzel`; for a plugin's page `acme/board` is enough."),
    ],
    width: Annotated[int, Field(ge=240, le=4000, description="The page's width; 440 is a phone.")] = 1280,
    height: Annotated[
        int | None, Field(ge=200, le=8000, description="The height of the picture; without it, the whole page.")
    ] = None,
    dark: Annotated[bool, Field(description="The dark page.")] = False,
    light: Annotated[bool, Field(description="The light page; that is also what you get without a choice.")] = False,
    lang: Annotated[
        str,
        Field(
            pattern=r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$",
            description="The browser's language, such as `en` or `de`; a page follows it as far as it is translated.",
        ),
    ] = "en",
    open: Annotated[  # noqa: A002 - the option's name
        str | None,
        Field(description="A plugin's footer pane to show open, such as `acme:library`; `library` when that is clear."),
    ] = None,
    out: Annotated[
        Path | None,
        Field(
            description="The PNG file to write; without it, a name after the page, in this folder. "
            "Nothing is written over: the next free name is taken."
        ),
    ] = None,
) -> Shot:
    """Take a picture of one of hz's own pages, as you see it; nothing on the page is pressed or changed."""
    from heinzel.modules.shot._service import take  # noqa: PLC0415 - a browser's pipe, only for a picture

    look = Look(width=width, height=height, dark=_dark(dark=dark, light=light), language=lang, pane=open)
    views = list(kernel.lets(ViewLet))
    plugins = {let.route for _, let in views if let.slot == "page" and let.route}
    panes = {f"{record.qualname}:{let.name}" for record, let in views if let.slot == "panel"}
    return take(user, sessions, page, look, out, plugins, panes)


def _dark(*, dark: bool, light: bool) -> bool:
    from heinzel import HeinzelError  # noqa: PLC0415 - only to refuse

    if dark and light:
        msg = "Choose --dark or --light, not both."
        raise HeinzelError(msg)
    return dark


__all__ = ["module"]
