"""What a mailbox may offer beside the published `Mail` contract (ADR 0028).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import Protocol

from heinzel.spec._mail import MailContent


class SeveralMails(Protocol):
    """An optional read alongside the mail provider contract."""

    def read_several(self, messages: list[str], seconds: float) -> list[MailContent]:
        """The messages with these ids, each as `Mail.read` gives it, in that order. Mode: read.

        One that can't be read is left out, and so is what has not begun within `seconds`: hz sees from the ids which
        are missing. Without it hz reads one after another.
        """
        ...


__all__ = ["SeveralMails"]
