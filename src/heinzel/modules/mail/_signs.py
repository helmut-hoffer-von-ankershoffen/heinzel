"""The short sign hz gives a mail, which says nothing about it, and what is behind it.

A Heinzel names a mail by its sign, and hz looks it up here among the mails of the last days: so no word a Heinzel has
read can leave hz in the name of a mail (ADR 0197).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import threading
from collections import OrderedDict
from typing import Final

from heinzel.spec._mail_signs import mail_sign

_KEPT: Final = 500
_known: "OrderedDict[str, str]" = OrderedDict()
"""The ids behind the signs of the mails this process listed last, so that opening one lists no mailbox again."""
_lock = threading.Lock()


def sign_of(message: str) -> str:
    """The short sign of a mail."""
    sign = mail_sign(message)
    with _lock:
        _known[sign] = message
        _known.move_to_end(sign)
        while len(_known) > _KEPT:
            _known.popitem(last=False)
    return sign


def known_as(sign: str) -> str | None:
    """The id behind a sign this process has given; None for any other."""
    with _lock:
        return _known.get(sign)


__all__ = ["known_as", "sign_of"]
