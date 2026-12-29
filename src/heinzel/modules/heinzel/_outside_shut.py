"""Which waiting tasks come from an outside agent that the person's settings do not let in now (ADR 0247).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._outside_switch"]

from typing import TYPE_CHECKING

from heinzel.modules.heinzel._outside_switch import lets_in

if TYPE_CHECKING:
    from collections.abc import Iterable

    from heinzel.modules.heinzel._outside_journal import Known


def shut_out(tasks: "Iterable[Known]") -> set[str]:
    """Those of the `tasks`, by their ids, whose agent the person's settings do not let in now."""
    by_token = {task.key: task.by.by_token for task in tasks}
    ways = {token: lets_in(token=token) for token in set(by_token.values())}
    return {key for key, token in by_token.items() if not ways[token]}


__all__ = ["shut_out"]
