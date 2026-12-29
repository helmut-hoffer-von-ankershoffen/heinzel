"""Your new mail, read as one list: who wrote, about what, and how it begins.

Core knows no mailbox: it is read through whatever plugin provides `mail` (ADR 0028). Your Heinzel asks you once before
it reads any (ADR 0193). The only thing that leaves is an answer you have read as it goes out and pressed (ADR 0197).
"""

__lazy_modules__ = [
    "heinzel.modules.mail._answers",
    "heinzel.modules.mail._service",
]

from datetime import UTC, datetime, tzinfo
from inspect import signature
from typing import Annotated, Literal, TypedDict

from pydantic import AwareDatetime, Field
from rich.console import RenderableType

from heinzel import Kernel as Kernel
from heinzel import Mail, Module
from heinzel.kernel import CapabilityView
from heinzel.modules.mail._answers import look_in_sent, sent_answer, show_mail, whom_to_answer
from heinzel.modules.mail._models import MAX_ADDRESSES, MAX_HOURS, NewMail, OneMail, SentAnswer, WhomToAnswer
from heinzel.modules.mail._service import read_new
from heinzel.spec._in_sent import InSent
from heinzel.spec._own_turns import OWN_TURN
from heinzel.spec._place import Places, who_asks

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


Sign = Annotated[str, Field(pattern=r"^[a-f0-9]{12}$", description="The mail, by its sign in `hz mail new`.")]


def render_new(result: NewMail) -> RenderableType:
    """One row per mail, then what is missing."""
    from heinzel.modules.mail import _render  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return _render.render_new(result)


def _their_zone(kernel: Kernel) -> tzinfo | None:
    """The zone of the person's clock, while somebody asks; None for that of this Mac, as in a terminal (ADR 0251)."""
    return kernel.resolve(Places).person_clock() if who_asks() is not None and kernel.provides(Places) else None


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
    kernel: Kernel,
    hours: Annotated[
        int, Field(ge=1, le=MAX_HOURS, description="How far back to look, in hours, at most three days.")
    ] = 24,
) -> NewMail:
    """Show new mail in your inbox, and since when: who wrote, about what, if you read it, how it begins."""
    return read_new(mail, hours, datetime.now(UTC), _their_zone(kernel))


@module.operation(
    private=True,
    heads={"cli", "web", OWN_TURN},
    requires=["mail:read"],
    optional=True,
    **MAIL,
    **STAYS_HERE,
)
def show(mail: Mail, kernel: Kernel, which: Sign) -> OneMail:
    """Show one mail of the last days with its whole text."""
    return show_mail(mail, which, datetime.now(UTC), _their_zone(kernel))


@module.operation(private=True, heads={"cli", "web"}, requires=["mail:read"], optional=True, **MAIL, **STAYS_HERE)
def whom(mail: Mail, view: CapabilityView, which: Sign) -> WhomToAnswer:
    """Show whom an answer to a mail goes to, about what, and from which mailbox."""
    return whom_to_answer(mail, which, datetime.now(UTC), _mailboxes(view))


def _mailboxes(view: CapabilityView) -> tuple[str, ...]:
    """What connects the person's mailboxes, the one that serves first."""
    return view.bindings("mail")[0]


To = Annotated[list[str], Field(min_length=1, max_length=MAX_ADDRESSES, description="The addresses it goes to.")]
Subject = Annotated[str, Field(min_length=1, max_length=300, description="What stands over it.")]
Text = Annotated[str, Field(min_length=1, max_length=20_000, description="The whole answer, as it goes out.")]
Message = Annotated[str, Field(min_length=1, max_length=512, description="The mail, as `hz mail whom` names it.")]
Mark = Annotated[str, Field(pattern=r"^[a-f0-9]{24}$", description="hz's mark, from the card; it finds the answer.")]


@module.operation(private=True, read_only=False, heads=set(), agents="never", requires=["mail:read,write"], **MAIL)
def post_answer(  # noqa: PLR0913, PLR0917 - all that stands on the card, and nothing else, decides what leaves
    mail: Mail,
    view: CapabilityView,
    message: Message,
    to: To,
    subject: Subject,
    text: Text,
    mark: Mark,
    mailbox: Annotated[str, Field(max_length=100, description="What connects the mailbox it leaves from.")] = "",
    account: Annotated[str, Field(max_length=300, description="That mailbox's own name, if it has one.")] = "",
) -> SentAnswer:
    """Send an answer to a mail exactly as it stood on its card; only a press on that card gets here."""
    wanted = WhomToAnswer(message=message, to=to, subject=subject, mailbox=mailbox, account=account)
    return sent_answer(mail, wanted, text, mark, _mailboxes(view))


@module.operation(private=True, heads=set(), requires=["mail:read"], **MAIL)
def answer_in_sent(mail: Mail, message: Message, to: To, mark: Mark, pressed: AwareDatetime) -> InSent:
    """Look for an answer that was pressed in your Sent folder, by the mark hz put on it."""
    return look_in_sent(mail, WhomToAnswer(message=message, to=to, subject=""), mark, pressed, datetime.now(UTC))
