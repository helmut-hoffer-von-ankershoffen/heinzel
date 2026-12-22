"""Which release wheel of hz a person chose by hand, so that automatic updates leave it alone.

Beta and Dev install hz from the release's own wheel, and so may a person, with `hz system update --source`. uv's
receipt looks the same for both. Only the second is a pin: hz writes down the wheel it was told to install. A release
wheel without that note is hz's own and keeps updating itself on every channel, also after going back to Stable.

The note names the wheel, so it means nothing once anything else is installed; nothing has to clear it.
"""

from contextlib import suppress
from pathlib import Path

from heinzel.services.core._private_control import private_write
from heinzel.services.install._receipt_pins import CorePin

NOTE = "chosen-wheel"


def remember(state: Path, pin: CorePin | None) -> None:
    """Note that a person chose the release wheel hz is installed from now; any other source needs no note.

    Raises:
        HeinzelError: If the state folder is unsafe.
        OSError: If the note can't be written.
    """
    if pin is not None and pin.is_edge and pin.ref:
        private_write(state / "auto-update" / NOTE, pin.ref)


def follows(state: Path | None, pin: CorePin | None) -> bool:
    """Whether hz is installed from a release's own wheel that hz itself chose: no pin, on any channel."""
    if pin is None or not pin.is_edge:
        return False
    chosen = None
    if state is not None:
        with suppress(OSError, ValueError):  # no note, or one nobody can read: the wheel is hz's own
            chosen = (state / "auto-update" / NOTE).read_text(encoding="utf-8")
    return chosen != pin.ref
