"""Published compatibility path for the shared progress service."""

import sys

from heinzel.services.core import _progress as _implementation
from heinzel.services.core._progress import (
    Advance,
    Emit,
    Progress,
    _drop,
)

__all__ = ["Advance", "Emit", "Progress", "_drop"]

# Both import paths share globals, including hooks read by existing instances.
_implementation.__name__ = __name__
sys.modules[__name__] = _implementation
