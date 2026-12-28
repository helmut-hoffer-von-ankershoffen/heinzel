"""The answers to mails a run writes; each waits on a card, whole, until its person sends it (ADR 0197).

The Heinzel names a mail by hz's sign for it and writes the text. Whom it goes to and what stands over it hz takes from
the mail itself: no address reaches the AI, and no text can name another one. A mail that has an answer already, sent,
waiting or refused, gets no second one from the next run. A run writes a few; with each it says which other mails still
want one, so that hz tells the person how many are left and when they come, and the next run hears of them.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_place_tools",
    "heinzel.modules.heinzel._job_unread",
]

import re
import threading
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final, Protocol, cast

from heinzel import ActionGate, CurrentUser, HeinzelError, Kernel, ProposedCall, clean_text
from heinzel.kernel import CapabilityView, ChatToolError, McpChatSessions
from heinzel.modules.heinzel._job_models import Access, MayRead
from heinzel.modules.heinzel._job_place_tools import CHANGES, PlaceTool
from heinzel.modules.heinzel._job_unread import ANSWER
from heinzel.services.core._logging import get_logger, log_event
from heinzel.spec._capability_types import Requirement
from heinzel.spec._chat_tool_contracts import AUTHENTICATION
from heinzel.spec._lets import OperationLet
from heinzel.spec._run_changes import CardState, FromRun
from heinzel.spec._text import display_name, redact_emails
from heinzel.spec._unseen import without_unseen

if TYPE_CHECKING:
    from heinzel.modules.heinzel._job_unread import Unread

log = get_logger("answers")

MAIL_ANSWERS: Final = MayRead(data="mail", answers=True)
"""The yes to it, as it stands on a card."""
MAIL: Final = "mail"
"""Where an answer goes, as the yes to it names the place."""
SEND: Final = "post-answer"
"""What a press on the card runs; no head has it."""
_WHOM: Final = "whom"
_LONGEST: Final = 20_000
_NAMED: Final = 60
_SIGN: Final = re.compile(r"[a-f0-9]{12}")
_STANDS: Final[frozenset[CardState]] = frozenset({"waits", "pressed", "done", "refused", "unknown"})
"""How a mail's answer stands when no other one is written."""
_LAST: Final = (
    " That was the last one this run may write. hz tells your person how many are left: write your report now."
)
_LEFT: Final = (
    "These mails from before still want an answer from you, so begin with them: {mails}. They are signs for mail_show; "
    "you need not find them in the list."
)
_ANSWERED: Final = "These mails have an answer that waits, was sent or was refused; leave them: {mails}."
_HAS_ONE: Final = "Nothing was done: this mail has an answer already, which waits, was sent or was refused. Leave it."


class _Whom(Protocol):
    message: str
    to: list[str]
    subject: str
    note: str
    mailbox: str
    account: str


def answers_mail(access: Access) -> bool:
    """Whether the person lets it write answers to their mail."""
    return any(isinstance(may, MayRead) and may.answers for may in access.may)


def can_answer(kernel: Kernel) -> bool:
    """Whether hz has a mailbox here through which an answer could go out."""
    return _operation(kernel, SEND) is not None and kernel.provides(CapabilityView) and _can_send(kernel)


def _can_send(kernel: Kernel, mailbox: str | None = None) -> bool:
    """Whether an answer could go out through `mailbox`, or through any that the person chose."""
    adapter, problem = kernel.resolve(CapabilityView).serves(Requirement(MAIL, frozenset({"write"}), mailbox))
    return adapter is not None and problem is None


def _operation(kernel: Kernel, name: str) -> OperationLet | None:
    return next((let for record, let in kernel.lets(OperationLet) if (record.qualname, let.name) == (MAIL, name)), None)


def answered_mails(kernel: Kernel, session: str) -> list[str]:
    """The signs of the mails that have an answer from this Heinzel already, the latest first."""
    with kernel.resolve(CurrentUser).local_read(AUTHENTICATION):
        cards = kernel.resolve(McpChatSessions).cards(session)
    return list(dict.fromkeys(card.about for card in reversed(cards) if card.about and card.state in _STANDS))


def how_the_mails_stand(kernel: Kernel, session: str, left: Sequence[str]) -> str:
    """What a run hears of the mails its chat has answered, and of those `left` from the run before.

    It stands in the run's own message: a tool's description is the same in every run, so that a provider can keep it
    (ADR 0203).
    """
    done = answered_mails(kernel, session)[:_NAMED]
    lines = [_LEFT.format(mails=", ".join(left))] if left else []
    return "\n".join([*lines, *([_ANSWERED.format(mails=", ".join(done))] if done else [])])


def whole_text(text: object) -> str:
    """The text of an answer as it goes out, without what nobody would see.

    Raises:
        ChatToolError: If it is none, or too long.
    """
    words = str(without_unseen(text)).strip() if isinstance(text, str) else ""
    if not 0 < len(words) <= _LONGEST:
        msg = f"Nothing was done: `text` is the whole answer, 1 to {_LONGEST} characters."
        raise ChatToolError(msg)
    return words


def whom_for(kernel: Kernel, sign: str) -> _Whom:
    """Whom hz answers for the mail with that sign; what it says of a failure holds no address.

    Raises:
        ChatToolError: If there is no such mail, nobody to answer, or its mailbox can't send.
    """
    if (operation := _operation(kernel, _WHOM)) is None:
        msg = "Nothing was done: hz can't answer mails here."
        raise ChatToolError(msg)
    try:
        with kernel.resolve(CurrentUser).local_read(AUTHENTICATION):
            whom = cast("_Whom", kernel.invoke(operation, which=sign))
    except HeinzelError as exc:
        msg = f"Nothing was done: {redact_emails(clean_text(str(exc)))}"
        raise ChatToolError(msg) from None
    # An answer leaves from the mailbox its mail is in, and another one may be the one that can send (ADR 0200).
    if whom.mailbox and not _can_send(kernel, whom.mailbox):
        name = display_name(whom.mailbox)
        msg = f"Nothing was done: hz may only read the mail in {name}, so no answer can go out from there."
        raise ChatToolError(msg)
    return whom


def on_a_card(kernel: Kernel, chat: str, whom: _Whom, words: str, made: FromRun) -> None:
    """Put an answer on a card in `chat`, where it waits for a press.

    Raises:
        ChatToolError: If the chat takes no card.
    """
    call = ProposedCall(
        session=chat,
        module=MAIL,
        operation=SEND,
        tool="mail_post_answer",
        arguments={
            "message": whom.message,
            "to": list(whom.to),
            "subject": whom.subject,
            "text": words,
            "mailbox": whom.mailbox,
            "account": whom.account,
        },
        command="hz mail post-answer",
        run=made,
    )
    try:
        with kernel.resolve(CurrentUser).local_read(AUTHENTICATION):
            kernel.resolve(ActionGate).propose(call)
    except HeinzelError as exc:
        msg = f"Nothing was done: {exc}"
        raise ChatToolError(msg) from None


@dataclass(slots=True)
class RunAnswers:
    """What one run writes to people who wrote to its person."""

    kernel: Kernel
    session: str
    """The Heinzel."""
    actions: str
    """The chat its cards stand in."""
    may: Callable[[], Access]
    """What the person lets the Heinzel do now, read afresh."""
    unread: "Unread"
    run: str
    """The job and the run, as JOB/RUN."""
    yes: Callable[[], Mapping[tuple[str, str], int]]
    """The number of the person's yes, read afresh."""
    _one_at_a_time: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def _answered(self) -> list[str]:
        """The signs of the mails that have an answer already, the latest first."""
        return answered_mails(self.kernel, self.session)

    def tools(self) -> list[PlaceTool]:
        """The one tool it gets for it."""
        takes: dict[str, Any] = {
            "mail": {
                "type": "string",
                "description": "The mail's sign, its `mail` in what mail_new and mail_show say.",
            },
            "text": {
                "type": "string",
                "description": "The whole answer as it goes out: greeting, text and end, in the language of the mail.",
            },
            "left": {
                "type": "array",
                "items": {"type": "string"},
                "description": "The signs of all other mails that want an answer and have none yet, whether or not "
                "you still get to them in this run; [] if this is the last. hz keeps them for your next run.",
            },
        }
        about = "Write the answer to one mail. It is not sent: your person reads it and sends it, or not."
        return [PlaceTool("mail_answer", about, takes, self.written, read_only=False)]

    def written(self, mail: object, text: object, left: object = None) -> str:
        """Leave one answer as a card in the chat; nothing is sent.

        Raises:
            ChatToolError: If the person does not let it, the mail has an answer, or nobody can be answered.
        """
        user = self.kernel.resolve(CurrentUser)
        with user.local_read(AUTHENTICATION):
            allowed, yes = answers_mail(self.may()), self.yes().get((MAIL, ""), 0)
        if not allowed or type(yes) is not int or yes < 1 or not self.run:
            log_event(log, "heinzel.answer.refused", outcome="skipped", reason="not allowed")
            msg = "Nothing was done: your person does not let you write answers to their mail now. Report that."
            raise ChatToolError(msg)
        if len(self.unread.waits) >= CHANGES:
            self._note_left([mail, *cast("list[object]", left)] if isinstance(left, list) else None, self._answered())
            msg = f"Nothing was done: one run may prepare {CHANGES}. Say in the report what is left for the next one."
            raise ChatToolError(msg)
        words = whole_text(text)
        sign, answered = clean_text(str(mail)).strip()[:40], self._answered()
        self._note_left(left, answered)
        if sign in answered:
            raise ChatToolError(_HAS_ONE)
        whom = whom_for(self.kernel, sign)
        with self._one_at_a_time:  # an AI may ask for two in one breath; the mailbox was asked before
            return self._proposed(sign, whom, words, yes)

    def _note_left(self, left: object, answered: Collection[str]) -> None:
        """Keep which other mails still want an answer, as the Heinzel names them; without a list it said nothing."""
        if isinstance(left, list):
            named = [str(each).strip() for each in cast("list[object]", left)]
            self.unread.say_what_is_left([sign for sign in named if _SIGN.fullmatch(sign) and sign not in answered])

    def _proposed(self, sign: str, whom: _Whom, words: str, yes: int) -> str:
        """Put it on a card, unless the mail got one meanwhile.

        Raises:
            ChatToolError: If it did, or the chat takes no card.
        """
        if sign in self._answered():
            raise ChatToolError(_HAS_ONE)
        read = " and ".join(sorted(self.unread.knows))
        on_a_card(self.kernel, self.actions, whom, words, FromRun(self.run, MAIL, "", yes, read, note=whom.note))
        self.unread.waits.append(ANSWER)
        self.unread.wrote.append(sign)
        log_event(log, "heinzel.answer.written", outcome="proposed")
        last = _LAST if len(self.unread.waits) >= CHANGES else ""
        return f"The answer stands on a card in your chat, with its whole text, and waits for your person.{last}"


__all__ = ["MAIL", "MAIL_ANSWERS", "RunAnswers", "answered_mails", "answers_mail", "can_answer", "how_the_mails_stand"]
