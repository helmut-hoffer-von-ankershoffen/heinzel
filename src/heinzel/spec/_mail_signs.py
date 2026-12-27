"""The short sign hz gives a mail; it says nothing about the mail, and no word can be put into it (ADR 0197).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import hashlib


def mail_sign(message: str) -> str:
    """The sign of a mail, from the id its mailbox gives it."""
    return hashlib.sha256(message.encode(errors="surrogatepass")).hexdigest()[:12]


__all__ = ["mail_sign"]
