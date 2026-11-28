"""Published compatibility path for local web runtime contracts."""

import sys as _sys

from heinzel.services.core import _local_web as _implementation
from heinzel.services.core._local_web import (
    Callable,
    LocalWebRuntime,
    OwnedWebFacts,
    PersistentWeb,
    RLock,
    dataclass,
    field,
)

__all__ = ["Callable", "LocalWebRuntime", "OwnedWebFacts", "PersistentWeb", "RLock", "dataclass", "field"]

# Keep both paths on the same globals, including historical star lookups.
_implementation.__name__ = __name__
_sys.modules[__name__] = _implementation
