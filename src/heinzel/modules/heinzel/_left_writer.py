"""The record of a Heinzel that has left takes nothing more (ADR 0225).

It goes on below what it left when it comes back, so whatever is written there meanwhile would shut its way home, and
would be missing where it lives. Every writer of a Heinzel's record asks here, so no single one of them has to. Only
the last entry is looked at: behind the mark of a move stands nothing.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._move_marks",
]

import os
from pathlib import Path
from typing import TYPE_CHECKING, Final, override

from pydantic import ValidationError

from heinzel import SessionEvent, SessionWriter
from heinzel.modules.heinzel._move_marks import leaves_by, not_elsewhere

if TYPE_CHECKING:
    from pydantic import JsonValue

_MARK: Final = 4096
"""More bytes than the mark of a move ever has; a longer last entry is another one."""


def _last_of(record: Path) -> list[SessionEvent]:
    """The last whole entry of a record if it may be the mark of a move; else nothing."""
    try:
        descriptor = os.open(record, os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return []  # it is only being made
    try:
        size = os.fstat(descriptor).st_size
        end = os.pread(descriptor, _MARK, max(size - _MARK, 0))
    finally:
        os.close(descriptor)
    lines = end[: end.rfind(b"\n") + 1].splitlines()
    if not lines or b'"heinzel.retired"' not in lines[-1]:
        return []
    try:
        return [SessionEvent.model_validate_json(lines[-1])]
    except ValidationError:
        return []


class LeftWriter(SessionWriter):
    """A writer that adds nothing for a Heinzel which is on its way to another workspace or lives there."""

    def __init__(self, writer: SessionWriter, control: Path) -> None:
        """`writer`: the one that holds the lock; `control`: the record that says whether it has left."""
        super().__init__(writer.store, writer.root, writer.folder, writer.session)
        self._control = control

    def _stays_as_it_is(self) -> None:
        not_elsewhere(_last_of(self._control))

    @override
    def append(
        self,
        kind: str,
        *,
        data: "dict[str, JsonValue] | None" = None,
        turn: str | None = None,
        key: str | None = None,
    ) -> SessionEvent:
        """As `SessionWriter.append`; what stands there already may be said again.

        Raises:
            HeinzelError: If it has left.
        """
        if leaves_by(_last_of(self._control)) is not None and not (
            key is not None
            and any((each.kind, each.key) == (kind, key) for each in self.store.read(self.session).events)
        ):
            self._stays_as_it_is()
        return super().append(kind, data=data, turn=turn, key=key)

    @override
    def append_body(self, turn: str, value: "JsonValue") -> str:
        """As `SessionWriter.append_body`.

        Raises:
            HeinzelError: If it has left.
        """
        self._stays_as_it_is()
        return super().append_body(turn, value)

    @override
    def replace_checkpoint(self, name: str, value: "dict[str, JsonValue]") -> None:
        """As `SessionWriter.replace_checkpoint`.

        Raises:
            HeinzelError: If it has left.
        """
        self._stays_as_it_is()
        super().replace_checkpoint(name, value)


__all__ = ["LeftWriter"]
