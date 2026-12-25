"""Your new mail, read as one list: who wrote, about what, and how it begins.

Core knows no mailbox: it is read through whatever plugin provides `mail` (ADR 0028). Your Heinzel asks you once before
it reads any (ADR 0193), and nothing here writes, files or sends.
"""

__lazy_modules__ = ["heinzel.modules.mail._service"]

from datetime import UTC, datetime
from inspect import signature
from typing import Annotated, Literal, TypedDict

from pydantic import Field
from rich.console import RenderableType

from heinzel import Mail, Module
from heinzel.modules.mail._models import MAX_HOURS, NewMail
from heinzel.modules.mail._service import read_new
from heinzel.spec._own_turns import OWN_TURN

module = Module("mail", "Your new mail as one list: who wrote, about what, and how it begins.")


class _Kind(TypedDict, total=False):
    data: Literal["mail"]


class _Contained(TypedDict, total=False):
    contained: bool


# An older hz that updates itself loads this new file while its own `operation`, still in memory, knows neither name.
_KNOWN = signature(module.operation).parameters
MAIL: _Kind = {"data": "mail"} if "data" in _KNOWN else {}
STAYS_HERE: _Contained = {"contained": True} if "contained" in _KNOWN else {}
"""It takes a number of hours and no word: nothing a Heinzel has read can leave hz as a search in the mailbox."""


def render_new(result: NewMail) -> RenderableType:
    """One row per mail, then what is missing."""
    from heinzel.modules.mail import _render  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return _render.render_new(result)


@module.operation(
    private=True,
    heads={"cli", "web", OWN_TURN},
    requires=["mail:read"],
    optional=True,
    **MAIL,
    **STAYS_HERE,
    render=render_new,
)
def new(
    mail: Mail,
    hours: Annotated[
        int, Field(ge=1, le=MAX_HOURS, description="How far back to look, in hours, at most three days.")
    ] = 24,
) -> NewMail:
    """Show what came into your inbox lately, and since when: who wrote, about what, if you read it, how it begins."""
    return read_new(mail, hours, datetime.now(UTC))
