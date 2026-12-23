"""What the web head uses of the client context and no release before it had: the devices together with their tokens.

The heads import these names from here, not from the package: a published hz that has replaced its files still holds the
old package in memory, which lacks them (`tests/unit/cross_version_imports_test.py`).
"""

__lazy_modules__ = [
    "heinzel.modules.system.client._access",
    "heinzel.modules.system.client._devices",
]

from heinzel.modules.system.client._access import DeviceAccess, Removal
from heinzel.modules.system.client._devices import SHARED_SIGN_IN

__all__ = ["SHARED_SIGN_IN", "DeviceAccess", "Removal"]
