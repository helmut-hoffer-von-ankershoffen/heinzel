"""The text an action would send to somebody, as it goes out: for whom, about what, and all of it (ADR 0197).

A person says yes to a text, not to arguments. hz finds it by the names a tool gives its arguments; where it can't
tell, the card stays the plain one, with every value under its name. Whatever stands here is what the press runs with:
the parts are the arguments themselves, and what is no part of the text stands below it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import json
from collections.abc import Mapping
from typing import TYPE_CHECKING, Final, NamedTuple

from pydantic import Field, JsonValue

from heinzel.modules.system.runner.chat._action_value import ActionValue
from heinzel.services.session._says_it_changes import act_of
from heinzel.services.session._whom import COPIES, WHOM, named
from heinzel.spec._model import BaseModel
from heinzel.spec._text import display_name
from heinzel.spec._unseen import show_unseen

ANSWER: Final = ("mail", "post-answer")
"""hz's own way to answer a mail; `message` is how the mailbox names that mail, which says nothing to a person."""
COMMAND: Final = ("heinzel", "run-command")
CODE: Final = ("heinzel", "code-send")
_HANDS: Final = "calendar-put calendar-change calendar-cancel files-make files-change files-trash hands-together"
HANDS: Final = frozenset(("heinzel", name) for name in _HANDS.split())
"""What a Heinzel does in its person's calendar and files (ADR 0248)."""
_ABOUT: Final = ("subject", "title")
_HIDDEN: Final = frozenset({"message", "mailbox", "account"})
"""What an answer to a mail goes with that has its own place on the card, or says nothing to a person."""
_TEXT: Final = ("text", "body", "message", "content", "markdown", "comment", "caption")
_AT_ONCE: Final = "As soon as you press Approve."


if TYPE_CHECKING:
    from heinzel.modules.system.runner.chat._models import ChatAction


class Letter(BaseModel):
    """A text that would go to somebody."""

    whom: list[str] = Field(
        description="Who gets it, each exactly as the tool gets it, e.g. an address or a channel; a copy says so "
        "behind it, `(Cc)`."
    )
    mailbox: str = Field(default="", description="Which of the person's mailboxes it leaves from; empty: not known.")
    subject: str = Field(default="", description="What stands over it; empty when it has none.")
    text: str = Field(
        description="The whole text; a character nobody sees is written out, e.g. `⟨U+202E⟩`. Empty once cleared."
    )
    leaves: str = Field(default=_AT_ONCE, description="When it goes out, in a sentence.")
    more: list[ActionValue] = Field(
        default_factory=list[ActionValue], description="Every other value it would go with, in full."
    )


class _Parts(NamedTuple):
    whom: str
    subject: str
    text: str


def answers_a_mail(action: "ChatAction") -> bool:
    """Whether hz wrote this card, for a run or in the chat: no agent is offered that operation, or names a place."""
    return bool(action.run or action.place == ANSWER[0]) and (action.module, action.operation) == ANSWER


def only_on_a_card(action: "ChatAction") -> bool:
    """Whether no agent is offered that operation: only hz writes such a card.

    For an answer, for a command or code (ADR 0224), and for the person's calendar and files (ADR 0248).
    """
    return answers_a_mail(action) or (action.module, action.operation) in {COMMAND, CODE, *HANDS}


def _parts(action: "ChatAction") -> _Parts | None:
    """The arguments that are the text, for whom and about what; None when it sends no text to anybody."""
    if act_of(action.operation) not in {"send", "publish"} and (action.module, action.operation) != ANSWER:
        return None
    given = action.arguments
    whom, text = named(given, WHOM), named(given, _TEXT)
    if (action.module, action.operation) == ANSWER:
        text = "text"
    if not whom or not _people(given.get(whom)) or not isinstance(given.get(text), str):
        return None
    if action.cleared is None and not str(given[text]).strip():
        return None
    subject = named(given, _ABOUT)
    return _Parts(whom, subject if isinstance(given.get(subject), str) else "", text)


def _people(value: JsonValue | None) -> list[str]:
    several = value if isinstance(value, list) else [value]
    named = [str(each) for each in several if isinstance(each, str | int) and str(each).strip()]
    return named if len(named) == len(several) else []


def rest_of(action: "ChatAction") -> dict[str, JsonValue]:
    """What an action goes with beside its text, for whom and about what."""
    parts = _parts(action) or ()
    hidden = _HIDDEN if (action.module, action.operation) == ANSWER else _copies(action.arguments) if parts else ()
    return {name: value for name, value in action.arguments.items() if name not in {*parts, *hidden}}


def _copies(arguments: Mapping[str, JsonValue]) -> dict[str, str]:
    """The arguments that name who gets a copy, with the word for it."""
    return {
        name: COPIES[name.casefold()] for name, each in arguments.items() if name.casefold() in COPIES and _people(each)
    }


def _mailbox(action: "ChatAction") -> str:
    """The mailbox an answer leaves from: its address or name, and what connects it."""
    if (action.module, action.operation) != ANSWER:
        return ""
    account, name = (str(action.arguments.get(each) or "") for each in ("account", "mailbox"))
    connector = display_name(name) if name else ""
    return f"{show_unseen(account)} ({connector})" if account and connector else show_unseen(account) or connector


def letter_of(action: "ChatAction", more: list[ActionValue]) -> Letter | None:
    """The text it would send, with `more` as its other values; None when hz can't tell that it sends one."""
    if (parts := _parts(action)) is None:
        return None
    given = action.arguments
    copies = [f"{show_unseen(each)} ({word})" for name, word in _copies(given).items() for each in _people(given[name])]
    return Letter(
        whom=[*map(show_unseen, _people(given[parts.whom])), *copies],
        mailbox=_mailbox(action),
        subject=show_unseen(str(given[parts.subject])) if parts.subject else "",
        text=show_unseen(str(given[parts.text])),
        more=more,
    )


def but_for_its_text(action: "ChatAction") -> str:
    """What makes two texts one and the same letter, written twice: all but the text. Empty for anything else."""
    if (parts := _parts(action)) is None:
        return ""
    return json.dumps({name: each for name, each in action.arguments.items() if name != parts.text}, sort_keys=True)


def without_words(action: "ChatAction") -> dict[str, JsonValue]:
    """The arguments of a letter that say for whom, about what and which mail; its text is empty."""
    parts, more = _parts(action), rest_of(action)
    text = parts.text if parts is not None else ""
    return {name: "" if name == text else each for name, each in action.arguments.items() if name not in more}


def with_text(action: "ChatAction", text: str) -> dict[str, JsonValue] | None:
    """The arguments of the same letter with another text; None when it is no letter."""
    return None if (parts := _parts(action)) is None else {**action.arguments, parts.text: text}


__all__ = [
    "ANSWER",
    "Letter",
    "answers_a_mail",
    "but_for_its_text",
    "letter_of",
    "only_on_a_card",
    "rest_of",
    "with_text",
    "without_words",
]
