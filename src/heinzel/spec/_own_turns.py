"""What only the turns of a person's own Heinzel are offered, and no other program (ADR 0194).

hz's MCP server gives its tools to every program the person connected, and asks nobody. An operation that hands over
the words of their mails names `OWN_TURN` among its `heads` instead of an MCP head: their Heinzel gets it under their
yes, a terminal and the app get it because they are the person, and MCP does not have it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Callable, Iterable
from typing import Any, Final

OWN_TURN: Final = "heinzel-turn"
"""The entry in an operation's `heads`."""


def of_own_turns(exposed: Callable[[Any, str], Iterable[Any]], kernel: object, rights: object) -> list[Any]:
    """The operations that name it, for a turn that has `rights` to the person's data; none for any other turn."""
    if rights is None:
        return []
    return [item for item in exposed(kernel, OWN_TURN) if OWN_TURN in (item.operation.heads or ())]
