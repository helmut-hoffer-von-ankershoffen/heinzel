"""What a Heinzel asks its person before it does it, as the line “Asks you before” of its card says it (ADR 0197).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_place_models",
]

from typing import Final

from heinzel.modules.heinzel._job_models import Access, MayRead
from heinzel.modules.heinzel._job_place_models import MayTools

_NAMED: Final = 2
"""So many changes at one place are named one by one."""


def asks_before(access: Access) -> list[str]:
    """Each thing that waits for a press; empty when it prepares nothing."""
    said = list[str]()
    for may in access.may:
        if isinstance(may, MayRead) and may.answers:
            said.append("Sending an answer to a mail")
        elif isinstance(may, MayTools) and may.changes and may.prepares:
            few = len(may.prepares) <= _NAMED
            said += [f"{each[:1].upper()}{each[1:]} at {may.name}" for each in may.prepares] if few else []
            said += [] if few else [f"Any change at {may.name}"]
    return said


__all__ = ["asks_before"]
