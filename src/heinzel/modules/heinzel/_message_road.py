"""The way to the person's other workspaces, for the messages of their Heinzels (ADR 0217).

Here there is none: whoever connects workspaces gives this service another shape. It then takes what stands in
`MessageJournal.outbox` over, says how far each one has come (`reach`), and brings in what others wrote (`receive`).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Sequence
from datetime import datetime

from heinzel.modules.heinzel._message_models import Address


class MessageRoad:
    """Who lives in the other workspaces, and how a message gets there."""

    def there(self) -> Sequence[Address]:
        """Every living Heinzel of the other workspaces, as far as this one knows; it never waits for a network."""
        return ()

    def who_wrote(self, heinzel: str, *, hears_all: bool) -> Sequence[Address]:  # noqa: ARG002
        """Those whom `there` leaves out, for their names may repeat private data, but who wrote to this Heinzel.

        It can answer them. A turn that may not hear private data (`hears_all`) gets another name for them.
        """
        return ()

    def crew(self) -> Sequence[Address]:
        """Those of them whom “all” means too: they live where the person shares everything."""
        return ()

    def away(self) -> Sequence[tuple[str, datetime | None]]:
        """Those workspaces of the person that are not there now, each with when it was last heard."""
        return ()

    def nudge(self) -> None:
        """Something stands in the outbox. This returns at once; what can't go now goes later, once."""


__all__ = ["MessageRoad"]
