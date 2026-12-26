"""What a Heinzel's hands in the calendar and in the files share: the turn they act in, the card, the way in (ADR 0239).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar, cast

from heinzel import ActionGate, CurrentUser, HeinzelError, Kernel, ProposedCall
from heinzel.kernel import McpChatSessions
from heinzel.modules.heinzel._calendar_operations import inner
from heinzel.services.core._capabilities import CapabilityView
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import get_logger, log_event
from heinzel.spec._capability_types import Requirement
from heinzel.spec._chat_tool_contracts import AUTHENTICATION
from heinzel.spec._lets import OperationLet

if TYPE_CHECKING:
    from heinzel import StoredFile
    from heinzel.modules.heinzel._data_rights import TurnDataRights
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.spec._private_data import DataKind

log = get_logger("hands")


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
    run: bool = False


@dataclass
class HandsKit:
    """One kind of thing a Heinzel works with, in one turn."""

    waits: ClassVar[str] = ""
    """What the model hears when a card waits."""

    kernel: Kernel
    turn: HandTurn
    lines: list[str] = field(default_factory=list[str])
    """What hz says above the answer."""

    def _watched(self) -> bool:
        return self.turn.rights is not None and self.turn.rights.attended and not self.turn.run

    def _card(self, operation: str, arguments: dict[str, Any]) -> str:
        from pydantic_core import to_jsonable_python  # noqa: PLC0415 - only a card needs it

        sessions = self.kernel.resolve(McpChatSessions)
        # An empty new place takes the old one away: that is said, and nothing else that is empty.
        said_on_it = {name: said for name, said in arguments.items() if said or (said == "" and name[:4] == "new_")}
        with self.kernel.resolve(CurrentUser).local_read(AUTHENTICATION):
            call = ProposedCall(
                session=sessions.heinzel_actions(self.turn.session),
                module="heinzel",
                operation=operation,
                tool=f"heinzel_{operation.replace('-', '_')}",
                arguments=to_jsonable_python(said_on_it),
                command=f"hz heinzel {operation}",
            )
            self.kernel.resolve(ActionGate).propose(call)
        log_event(log, "heinzel.hands.card", did=operation, outcome="proposed")
        return self.waits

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
        if not which.startswith("http"):
            try:
                return cast("StoredFile", self._read("heinzel", "files-named", **asked, own=True))
            except HeinzelError:
                pass  # none of its own, or several: the search decides
        self._may_read("documents")
        return cast("StoredFile", self._read("heinzel", "files-named", **asked))

    def _read(self, module: str, name: str, **arguments: Any) -> object:  # noqa: ANN401 - forwards
        operation = next(
            let for record, let in self.kernel.lets(OperationLet) if (record.qualname, let.name) == (module, name)
        )
        with self.kernel.resolve(CurrentUser).local_read(AUTHENTICATION):
            return _said_plainly(lambda: self.kernel.invoke(operation, **arguments))

    def _write(self, name: str, arguments: dict[str, Any]) -> object:
        with self.kernel.resolve(CurrentUser).local(AUTHENTICATION):
            return _said_plainly(lambda: self.kernel.invoke(inner(self.kernel, name), **arguments))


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


__all__ = ["HandTurn", "HandsKit", "has", "log"]
