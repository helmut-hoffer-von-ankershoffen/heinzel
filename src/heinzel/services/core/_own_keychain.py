"""A second hz on one computer: what its keychain entries are called, and what tells a program that it belongs to it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import os
from pathlib import Path

from heinzel.spec._errors import HeinzelError

KEYCHAIN_NAME = "HZ_KEYCHAIN_NAME"
"""What the keychain entries of a second hz on this computer begin with (`system.credential`)."""


class KeychainClosedError(HeinzelError):
    """The keychain can't be used now; the message is hz's own and holds nothing of a key."""


def own_keychain() -> dict[str, str]:
    """That name for a program that inherits nothing of hz's; without it, it would use the usual entries."""
    name = os.environ.get("HZ_KEYCHAIN_NAME")
    return {} if name is None else {KEYCHAIN_NAME: name}


_FOLDERS = ("HZ_CONFIG_HOME", "HZ_CONFIG", "HZ_STATE_DIR", "HZ_DATA_DIR", "HZ_CACHE_DIR", "HZ_LOG_DIR")
_BACKEND = "HZ_SYSTEM_CREDENTIAL__BACKEND"


def same_hz() -> dict[str, str]:
    """What makes a program that inherits nothing of hz's the same hz: its folders, and where its keys lie.

    No key and nothing about the person is in it, for it may stand on a command line others can see.
    """
    given = {name: os.environ[name] for name in (*_FOLDERS, _BACKEND) if name in os.environ}
    for name in _FOLDERS:
        if given.get(name):  # an empty one means none; the program may start in another folder
            given[name] = str(Path(given[name]).expanduser().absolute())
    return given | own_keychain()
