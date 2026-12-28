"""Pictures of a card on a device: a file in Files, drawn anew and small, without any note from it (ADR 0249).

A device never hears the name of the file, and nothing is ever fetched from another place for it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._shared_space",
    "heinzel.modules.heinzel._thing_fence",
    "heinzel.modules.heinzel._thing_folder",
]

import hashlib
import os
import stat
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._shared_space import FILES, shared_folder
from heinzel.modules.heinzel._thing_fence import Opens, picture
from heinzel.modules.heinzel._thing_folder import GivenFolder

if TYPE_CHECKING:
    from heinzel.kernel import Kernel

_KINDS: Final[dict[bytes, "Opens"]] = {b"\xff\xd8\xff": "jpeg", b"\x89PNG": "png", b"RIFF": "webp"}
"""By its first bytes, never by its name."""
_NAMES: Final = frozenset({".jpg", ".jpeg", ".png", ".webp"})
_SIDES: Final = (1200, 900, 600, 300)
MOST: Final = 400_000
"""The most bytes of one picture on a device."""


class Pictures:
    """The pictures in Files, for the cards of one workspace."""

    def __init__(self, kernel: "Kernel") -> None:
        """Keep where Files is."""
        self._folder = shared_folder(kernel.settings) / FILES

    def stamp(self, path: str) -> str:
        """Another word whenever the picture is another one; empty when there is none of this name."""
        parts = PurePosixPath(path).parts
        if not parts or ".." in parts or path.startswith("/") or PurePosixPath(path).suffix.lower() not in _NAMES:
            return ""
        try:
            found = os.lstat(self._folder.joinpath(*parts))
        except (OSError, ValueError):
            return ""
        said = f"{found.st_mtime_ns}:{found.st_size}:{found.st_ino}"
        return hashlib.sha256(said.encode()).hexdigest()[:16] if stat.S_ISREG(found.st_mode) else ""

    def drawn(self, path: str) -> bytes:
        """The picture as a new JPEG, as large as a widget needs it.

        Raises:
            HeinzelError: If it isn't there, or can't be opened.
        """
        raw = GivenFolder(str(self._folder)).read(path)
        kind: Opens | None = next((kind for begins, kind in _KINDS.items() if raw.startswith(begins)), None)
        if kind is None:
            msg = "This file is no picture hz can open"
            raise HeinzelError(msg)
        for side in _SIDES:
            if len(made := picture(raw, kind, side).jpeg) <= MOST:
                return made
        msg = "This picture stays too large"
        raise HeinzelError(msg)


__all__ = ["MOST", "Pictures"]
