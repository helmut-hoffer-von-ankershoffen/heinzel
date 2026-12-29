"""What a Heinzel's hands in the calendar and in the files share: the turn they act in, the card, the way in (ADR 0248).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._calendar_hands",
    "heinzel.modules.heinzel._calendar_operations",
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._hands_words",
]

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar, Final, cast

from heinzel import ActionGate, CurrentUser, HeinzelError, Kernel, ProposedCall
from heinzel.kernel import McpChatSessions
from heinzel.modules.heinzel._calendar_hands import words_in
from heinzel.modules.heinzel._calendar_operations import inner
from heinzel.modules.heinzel._data_journal import READ
from heinzel.modules.heinzel._hands_together import TOGETHER, HandStep, OnTheCard, steps_said
from heinzel.modules.heinzel._hands_words import is_order
from heinzel.services.core._capabilities import CapabilityView
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import get_logger, log_event
from heinzel.services.session._data_heard import note_stranger
from heinzel.spec._capability_types import Requirement
from heinzel.spec._chat_tool_contracts import AUTHENTICATION
from heinzel.spec._lets import OperationLet

if TYPE_CHECKING:
    from heinzel import StoredFile
    from heinzel.modules.heinzel._data_rights import TurnDataRights
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.spec._private_data import DataKind

log = get_logger("hands")

TOLD: Final = "hz says it to your person right above your answer, with an Undo: don't say it again."
"""What the model hears when something was done. The line itself may quote a title from outside, so it is not here."""


@dataclass(slots=True)
class HandTurn:
    """The turn the hands belong to."""

    session: str
    turn: str
    crud: "SessionCrud"
    rights: "TurnDataRights | None"
    message: str
    """What the person has just written themselves; empty when they wrote nothing."""
    fresh: Callable[[], bool]
    """Whether this answer has read nothing that somebody else may have written."""
    clean: bool
    """Whether nothing of the kind is in what the turn heard before."""
    language: Callable[[], str]
    strangers: bool = False
    """Whether words from outside are in what the turn heard before; `clean` also counts the person's own data."""
    run: bool = False
    card: OnTheCard = field(default_factory=OnTheCard)
    """What stands on the one card of this answer."""


@dataclass
class HandsKit:
    """One kind of thing a Heinzel works with, in one turn."""

    waits: ClassVar[str] = ""
    """What the model hears when a card waits."""

    kernel: Kernel
    turn: HandTurn
    lines: list[str] = field(default_factory=list[str])
    """What hz says above the answer."""
    quotes: bool = False
    """Whether one of these lines holds words that neither the person nor this Heinzel wrote in this turn."""

    def quote(self, titles: Sequence[str], *sent: str) -> None:
        """Note what a line above the answer names; `sent` are the Heinzel's own words of this call."""
        self.quotes = self.quotes or not words_in(" ".join(titles)) <= words_in(" ".join([self.turn.message, *sent]))

    def ends(self) -> None:
        """At the end of the turn: later ones read hz's line in this answer, and a title in it may give orders."""
        if self.quotes:
            note_stranger(self.turn.rights, "line")

    def _is_private(self) -> None:
        """Note that the answer may repeat what is the person's; it holds no word somebody else wrote."""
        cast("TurnDataRights", self.turn.rights).note_read("heard")

    def _watched(self) -> bool:
        return self.turn.rights is not None and self.turn.rights.attended and not self.turn.run

    def _heard_strangers(self) -> bool:
        """Whether this talk holds what somebody else may have written: they write in invitations and in files, too."""
        if self.turn.strangers:
            return True
        events = self.turn.crud.repository.control_read(self.turn.session).events
        return any(each.kind == READ and each.data.get("kind") != "heard" for each in events)

    def _is_order(self) -> bool:
        """Whether the person's message may be a wish; a mere question holds the same words as one."""
        return is_order(self.turn.message)

    def _card(self, operation: str, arguments: dict[str, Any]) -> str:
        """Put it on this answer's card, with what stands there already."""
        from pydantic_core import to_jsonable_python  # noqa: PLC0415 - only a card needs it

        sessions, there = self.kernel.resolve(McpChatSessions), self.turn.card
        # An empty new place takes the old one away: that is said, and nothing else that is empty.
        said_on_it = {name: said for name, said in arguments.items() if said or (said == "" and name[:4] == "new_")}
        step = HandStep.model_validate({"operation": operation, "arguments": to_jsonable_python(said_on_it)})
        now = there.with_step(step)
        name: str = step.operation
        values = step.arguments
        if len(now.steps) > 1:
            name = TOGETHER
            values = {
                "session_id": self.turn.session,
                "steps": steps_said(now.steps),
                "expected_steps": to_jsonable_python(now.steps),
                "expected_request_id": self.turn.turn,
            }
        with self.kernel.resolve(CurrentUser).local_read(AUTHENTICATION):
            chat = there.chat or sessions.heinzel_actions(self.turn.session)  # a card is replaced where it stands
            call = ProposedCall(
                session=chat,
                module="heinzel",
                operation=name,
                tool=f"heinzel_{name.replace('-', '_')}",
                arguments=values,
                command=f"hz heinzel {name}",
                instead=there.card,
            )
            card = self.kernel.resolve(ActionGate).propose(call)
        there.files, there.entries, there.card, there.chat = now.files, now.entries, card, chat
        there.asked = True
        log_event(log, "heinzel.hands.card", did=operation, outcome="proposed")
        return self.waits

    def _again(self, told: str) -> str:
        """What a call that comes twice hears: `told`, as the first time."""
        self.turn.card.asked = told == self.waits
        return f"This was done already, by the same call just now. {told}"

    def _may_read(self, kind: "DataKind") -> None:
        """Ask for the person's yes to read what is of that kind.

        Raises:
            HeinzelError: If there is none; hz has asked by then.
        """
        rights = self.turn.rights
        if rights is None:
            msg = "Nothing was done: this chat can't use what is your person's."
            raise HeinzelError(msg)
        if (refused := rights.refusal(kind)) is not None:
            raise HeinzelError(refused)

    def file_named(self, which: str, folder: str = "") -> "StoredFile":
        """The one file somebody means; the person is asked only when hz has to look beyond what this Heinzel made."""
        asked = {"session_id": self.turn.session, "which": which, "folder": folder}
        if not which.startswith(("http", "id:")):  # those name any file, so the person is asked first
            try:
                return cast("StoredFile", self._read("heinzel", "files-named", **asked, own=True))
            except HeinzelError:
                pass  # none of its own, or several: the search decides
        self._may_read("documents")
        self._is_private()
        return cast("StoredFile", self._heard(lambda: self._read("heinzel", "files-named", **asked)))

    def _heard[T](self, run: Callable[[], T]) -> T:
        """What `run` gives. A refusal may quote what a connector says, so the turn counts it as a stranger's words.

        Raises:
            HeinzelError: If it was refused.
        """
        try:
            return run()
        except HeinzelError:
            note_stranger(self.turn.rights, "connector")
            raise

    def _in_message(self, *said: str) -> bool:
        """Whether every word of it stands in what the person has just written themselves."""
        return words_in(" ".join(said)) <= words_in(self.turn.message)

    def _read(self, module: str, name: str, **arguments: Any) -> object:  # noqa: ANN401 - forwards
        operation = next(
            let for record, let in self.kernel.lets(OperationLet) if (record.qualname, let.name) == (module, name)
        )
        with self.kernel.resolve(CurrentUser).local_read(AUTHENTICATION):
            return _said_plainly(lambda: self.kernel.invoke(operation, **arguments))

    def _write(self, name: str, arguments: dict[str, Any]) -> object:
        with self.kernel.resolve(CurrentUser).local(AUTHENTICATION):
            return self._heard(lambda: _said_plainly(lambda: self.kernel.invoke(inner(self.kernel, name), **arguments)))


def _said_plainly[T](run: Callable[[], T]) -> T:
    """What `run` gives; a bug's words never reach the model.

    Raises:
        HeinzelError: If it failed.
    """
    try:
        return run()
    except HeinzelError:
        raise
    except Exception as exc:  # noqa: BLE001 - what a bug says may quote the calendar
        log_event(log, "heinzel.hands.broke", outcome="error", error=broke(exc))
        msg = f"Something in this app broke ({type(exc).__name__}). Say that you don't know whether it was done."
        raise HeinzelError(msg) from None


def has(kernel: Kernel | None, capability: str, modes: str) -> bool:
    """Whether something is connected that can do that."""
    if kernel is None or not kernel.provides(CapabilityView) or not kernel.provides(ActionGate):
        return False
    adapter, problem = kernel.resolve(CapabilityView).serves(Requirement.parse(f"{capability}:{modes}"))
    return adapter is not None and problem is None


__all__ = ["TOLD", "HandTurn", "HandsKit", "has", "log"]
