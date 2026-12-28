"""In its chat a Heinzel writes the answer to a mail; it waits there on a card until its person sends it (ADR 0197).

“Say yes”, says the person about a mail it showed them, and the whole answer stands on a card. It is the card a job's
answer gets: hz takes from the mail whom it goes to, and only a press in the app sends it. The person is there and asks
for this one, so it needs no yes of its own beside reading the mail, and a mail that was answered can get another one;
the card says so then. While an answer to the mail waits, it is that one which is written anew.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._job_answers", "heinzel.modules.heinzel._job_place_tools"]

import threading
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final

from heinzel import CurrentUser, Kernel, clean_text
from heinzel.kernel import ChatToolError, McpChatSessions
from heinzel.modules.heinzel._job_answers import MAIL, can_answer, on_a_card, whole_text, whom_for
from heinzel.modules.heinzel._job_place_tools import PlaceTool
from heinzel.spec._chat_tool_contracts import AUTHENTICATION
from heinzel.spec._run_changes import FromRun
from heinzel.spec._text import REDACTED_EMAIL

if TYPE_CHECKING:
    from heinzel.modules.heinzel._waiting_texts import WaitingTexts
    from heinzel.spec._private_data import DataRights

_ABOUT: Final = (
    "Write the answer to one mail, when your person asks for it. It is not sent: it stands whole on a card in this "
    "chat, and only their press sends it. When it is plain what to say, such as a yes to a question, write it at once "
    "and don't ask for the words. hz knows whom it goes to. Say in one short sentence that it waits for their press."
)
_TAKES: Final[dict[str, Any]] = {
    "mail": {"type": "string", "description": "The mail's sign, its `mail` in what mail_new and mail_show say."},
    "text": {
        "type": "string",
        "description": "The whole answer as it goes out: greeting, text and your person's name, in the language of "
        "the mail.",
    },
}


@dataclass(slots=True)
class ChatAnswers:
    """The answers of a turn its person watches."""

    kernel: Kernel
    session: str
    """The Heinzel."""
    actions: str
    """The chat its cards stand in."""
    rights: "DataRights"
    texts: "WaitingTexts"
    _one_at_a_time: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    def tools(self) -> list[PlaceTool]:
        """The one tool; none where hz has no mailbox an answer could leave from."""
        with self.kernel.resolve(CurrentUser).local_read(AUTHENTICATION):
            able = can_answer(self.kernel)
        return [PlaceTool("mail_answer", _ABOUT, _TAKES, self.written, read_only=False)] if able else []

    def written(self, mail: object, text: object) -> str:
        """Leave the answer as a card in the chat; nothing is sent.

        Raises:
            ChatToolError: If the person lets it read no mail, an answer to it waits already, or nobody can be answered.
        """
        if refused := self.rights.refusal(MAIL):
            raise ChatToolError(refused)
        words, sign = whole_text(text), clean_text(str(mail)).strip()[:40]
        if REDACTED_EMAIL in words:
            msg = f"Nothing was done: {REDACTED_EMAIL} stands for an address hz keeps from you; write it without one."
            raise ChatToolError(msg)
        self.rights.note_read(MAIL)  # before it, for a failure may quote the mail
        whom = whom_for(self.kernel, sign)
        with self._one_at_a_time:  # an AI may ask for two in one breath; the mailbox was asked before
            if card := self._waits(sign):
                msg = (
                    f"Nothing was done: an answer to this mail waits on card {card} already. If your person wants it "
                    "different, write that one anew with text_rewrite."
                )
                raise ChatToolError(msg)
            self.texts.shown = True  # the turn holds the text now: no copy of what it heard and said is kept
            on_a_card(self.kernel, self.actions, whom, words, FromRun("", MAIL, note=whom.note))
        return "The answer stands whole on a card in this chat. It is not sent: only your person's press sends it."

    def _waits(self, sign: str) -> str:
        """The card of an answer to that mail that waits; empty without one."""
        with self.kernel.resolve(CurrentUser).local_read(AUTHENTICATION):
            waiting = self.kernel.resolve(McpChatSessions).texts(self.session)
        return next((each.card for each in waiting if each.about == sign), "")


__all__ = ["ChatAnswers"]
