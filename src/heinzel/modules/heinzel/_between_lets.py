"""Whether chats of this workspace may be opened from another one.

A file of its own, which no published hz has loaded (ADR 0180): `_between_store` of an older hz, still
in memory after an update, lacks it.
"""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from heinzel.modules.heinzel._between_store import ChatsStand, Connection


def lets_chats(connection: "Connection", chats: "ChatsStand") -> bool:
    """Whether chats here may be opened from there: its person pressed so, and the two share everything."""
    return connection.joined and connection.shares == "everything" and chats.lets
