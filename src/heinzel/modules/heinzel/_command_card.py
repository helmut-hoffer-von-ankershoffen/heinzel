"""A command that may use more than its turn: the person reads it on a card, and one press runs it (ADR 0224).

A turn that has read a stranger's words, or that nobody watches, runs commands without the network and in the shared
folder alone. If it asks for more, nothing runs. The command waits on a card among the other changes of this Heinzel
(ADR 0162), word for word, and the press runs exactly that in the background. What it prints counts as a stranger's.

A run of a job leaves no such card: what it may use, its person settled with the job.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import TYPE_CHECKING, Final

from heinzel import CurrentUser, HeinzelError
from heinzel.kernel import ActionGate, McpChatSessions
from heinzel.spec._session_contracts import ProposedCall

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._command_models import Asked

OPERATION: Final = "run-command"
_WISH: Final = "run a command on this Mac"
"""How such a card begins: the first words of the operation, as `_card` of the chat says them."""
_READS: Final = "mcp-stdio"
"""Who writes a card: the identity with which each turn does (`_direct_tools`)."""
_MOST: Final = 3
"""How many of them wait at once for one Heinzel."""


def leave(kernel: "Kernel", session: str, asked: "Asked") -> str:
    """Put this command on a card; what the Heinzel hears.

    Raises:
        HeinzelError: If this hz has no cards, or three of this Heinzel wait already.
    """
    if not kernel.provides(McpChatSessions) or not kernel.provides(ActionGate):
        msg = "There are no cards here"
        raise HeinzelError(msg)
    user = kernel.resolve(CurrentUser)
    with user.using(None), user.local_read(_READS):
        sessions = kernel.resolve(McpChatSessions)
        if sum(card.what.startswith(_WISH) and card.state == "waits" for card in sessions.cards(session)) >= _MOST:
            msg = f"{_MOST} commands of yours wait on cards already, so this one got none"
            raise HeinzelError(msg)
        kernel.resolve(ActionGate).propose(
            ProposedCall(
                session=sessions.heinzel_actions(session),
                module="heinzel",
                operation=OPERATION,
                tool="heinzel_run_command",
                arguments={
                    "session_id": session,
                    "name": asked.name,
                    "command": asked.command,
                    "folder": asked.folder,
                    "minutes": asked.minutes,
                    "network": asked.network,
                    "marked": asked.marked,
                },
                command=asked.name,
            )
        )
    return (
        "Not run yet: it may only run when your person says yes, so it stands on a card right below your answer, word "
        "for word. Say in a sentence what it is for. After the press it runs in the background, and hz wakes you in "
        "this chat with what came out"
    )


__all__ = ["OPERATION", "leave"]
