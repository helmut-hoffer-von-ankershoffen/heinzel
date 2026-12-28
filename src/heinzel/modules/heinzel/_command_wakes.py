"""Wakes a Heinzel when one of its commands has ended in the background (ADR 0224).

One seam: hz's own way of waking a Heinzel counts how often it does so in a day. Where that is not there yet, the end
waits in the list of its commands until the Heinzel looks.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from importlib import import_module
from importlib.util import find_spec
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from heinzel import Kernel

_WAKES: Final = "heinzel.modules.heinzel._message_wakes"


def wake(kernel: "Kernel", session: str, text: str, *, outside: bool, mark: str) -> bool:
    """Tell this Heinzel `text` in a turn of its own, once for each `mark`; whether it is awake now.

    `outside`: a stranger's words may be in it. The turn has ended when this returns.
    """
    if find_spec(_WAKES) is None:
        return False
    wakes = kernel.resolve(import_module(_WAKES).MessageWakes)
    return bool(wakes.ended(session, text, outside=outside, mark=mark, wait=True))


__all__ = ["wake"]
