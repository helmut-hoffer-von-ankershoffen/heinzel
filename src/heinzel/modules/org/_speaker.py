"""Who speaks the countdown."""

from heinzel import CalendarHeinzel, HeinzelError, Kernel
from heinzel.services.core._attention import Speaker, speaker_of


def speaker(kernel: Kernel) -> Speaker | None:
    """The Heinzel that keeps the owner's calendar; the generic one, None, when none can be found."""
    if not kernel.provides(CalendarHeinzel):
        return None
    try:
        return speaker_of(kernel.resolve(CalendarHeinzel).speaker())
    except HeinzelError:
        return None
