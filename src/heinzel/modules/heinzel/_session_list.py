"""The list of a person's Heinzels, with what waits on cards; a deletion that a crash cut off is ended first (ADR 0148).

It is apart from the counting of cards (`_waiting_cards`), which an hz in the middle of its update loads for a widget
without the deletion. A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._heinzel_delete",
    "heinzel.modules.heinzel._senses",
    "heinzel.modules.heinzel._session_models",
    "heinzel.modules.heinzel._waiting_cards",
]

from heinzel import Kernel, Module
from heinzel.modules.heinzel._heinzel_delete import HeinzelDeletion, deletion
from heinzel.modules.heinzel._senses import look_around
from heinzel.modules.heinzel._session_models import SessionList
from heinzel.modules.heinzel._waiting_cards import with_cards


def register_session_list(module: Module) -> None:
    """Declare the list of a person's Heinzels, and the deletion it needs to end one that was cut off."""
    module.service(HeinzelDeletion, deletion)

    @module.operation(private=True, audience="everyday")
    def sessions(service: HeinzelDeletion, kernel: Kernel) -> SessionList:
        """List your durable personal Heinzels, including new conversations without an approved contract."""
        look_around(kernel, service.crud)  # how they are depends on it a little, and the next look has it
        return with_cards(service.listing(), kernel)


__all__ = ["register_session_list"]
