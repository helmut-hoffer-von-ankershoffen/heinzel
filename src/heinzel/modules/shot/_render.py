"""The picture's file on the command line."""

from rich.console import Group, RenderableType
from rich.text import Text

from heinzel.modules.shot._models import Shot


def render_shot(shot: Shot) -> RenderableType:
    """Where the picture is, its size, and what may differ from the page you see."""
    kind = "dark" if shot.dark else "light"
    lines = [Text(str(shot.file)), Text(f"{shot.page}, {kind}, {shot.width} x {shot.height}", style="dim")]
    return Group(*lines, *(Text(note) for note in shot.notes))
