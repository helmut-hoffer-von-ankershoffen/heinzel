"""The login keychain of this Mac's account, opened by its path, for a second hz with a keychain name of its own.

Such an hz may have a home folder of its own, and macOS looks for the keychain below the home: there is none, and it
would offer to make one. So the file of the account is named to macOS here. Nothing is created, unlocked or made the
default, no window opens, and only entries under the own name are touched.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import ctypes
import pwd
import re
from contextlib import suppress
from functools import cached_property
from os import getuid
from pathlib import Path
from typing import Any, Final

from heinzel import HeinzelError
from heinzel.services.core._own_keychain import KeychainClosedError

_UNLOCKED: Final = 1
OWN_NAME: Final = re.compile(r"heinzel-[a-z0-9](?:[a-z0-9-]{0,38}[a-z0-9])?")
"""A second hz on this computer, such as one for trying out, starts with `HZ_KEYCHAIN_NAME=heinzel-<word>`. Its entries
are then `heinzel-<word>/<service>`, and it neither reads nor changes those of the person's own hz. It is no setting: a
file of a project must not choose whose keys are read."""


def login_keychain() -> Path:
    """The file, from the account's own record: `HOME` and other variables have no say."""
    return Path(pwd.getpwuid(getuid()).pw_dir) / "Library/Keychains/login.keychain-db"


class LoginKeychain:
    """The entries `<own name>/...` in that file."""

    name = "macOS login keychain"

    def __init__(self, prefix: str) -> None:
        """`prefix`: what every entry begins with, such as `heinzel-try-out/`; no other is read or changed.

        Raises:
            HeinzelError: If it is not the name of a second hz: an empty one would open every entry there is.
        """
        if not (prefix.endswith("/") and OWN_NAME.fullmatch(prefix.removesuffix("/"))):
            msg = "Entries in the login keychain begin with the name of a second hz, like heinzel-try-out/"
            raise HeinzelError(msg)
        self._prefix = prefix

    def get_password(self, service: str, username: str) -> str | None:
        """The stored value, or None."""
        api, query = self._query(service, username, writes=False)
        found = ctypes.c_void_p()
        asked = api.create_query(**query, kSecMatchLimit=api.k_("kSecMatchLimitOne"), kSecReturnData=True)
        with suppress(api.NotFound):
            api.Error.raise_for_status(api.SecItemCopyMatching(asked, ctypes.byref(found)))
            return str(api.cfstr_to_str(found))
        return None

    def set_password(self, service: str, username: str, password: str) -> None:
        """Store a value, in the place of the one that is there; until it is stored, the old one stays.

        Raises:
            KeychainClosedError: If it can't be read back.
        """
        api, query = self._query(service, username, writes=False)
        value = self._data(password)
        new = api.create_query(kSecValueData=value)
        change = self._update()(api.create_query(**query), new)
        self._release(new, value)
        try:
            api.Error.raise_for_status(change)
        except api.NotFound:  # the first one of this name
            api, query = self._query(service, username, writes=True)
            api.Error.raise_for_status(api.SecItemAdd(api.create_query(**query, kSecValueData=password), None))
        if self.get_password(service, username) != password:
            msg = "It could not be read back from the keychain; the new one may be stored already, so try it"
            raise KeychainClosedError(msg)

    def delete_password(self, service: str, username: str) -> None:
        """Remove a value.

        Raises:
            PasswordDeleteError: If there is none.
        """
        from keyring.errors import PasswordDeleteError  # noqa: PLC0415 - keyring loads its backends on import

        api, query = self._query(service, username, writes=False)
        try:
            api.Error.raise_for_status(api.SecItemDelete(api.create_query(**query)))
        except api.NotFound:
            msg = "not found"
            raise PasswordDeleteError(msg) from None

    @cached_property
    def _api(self) -> Any:  # noqa: ANN401 - keyring's own thin layer over macOS, which has no types
        from keyring.backends.macOS import api  # noqa: PLC0415 - only on a Mac, and only when a key is used

        return api

    def _update(self) -> Any:  # noqa: ANN401 - a function of macOS
        """`SecItemUpdate`, which keyring's layer leaves out."""
        update = self._api._sec.SecItemUpdate  # noqa: SLF001 - the loaded framework
        update.restype, update.argtypes = ctypes.c_int32, (ctypes.c_void_p, ctypes.c_void_p)
        return update

    def _data(self, text: str) -> ctypes.c_void_p:
        """The bytes of `text`: a change takes nothing else, where a new entry also takes words."""
        make, raw = self._api._found.CFDataCreate, text.encode()  # noqa: SLF001 - the loaded framework
        make.restype, make.argtypes = ctypes.c_void_p, (ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long)
        return ctypes.c_void_p(make(None, raw, len(raw)))

    def _release(self, *made: Any) -> None:  # noqa: ANN401 - objects of macOS
        """Let go of what holds a key: hz runs for days, and none has any business staying in it."""
        free = self._api._found.CFRelease  # noqa: SLF001 - the loaded framework
        free.restype, free.argtypes = None, (ctypes.c_void_p,)
        for each in made:
            free(each)

    def _query(self, service: str, username: str, *, writes: bool) -> tuple[Any, dict[str, Any]]:
        """Keyring's layer over macOS, and what names one entry in this file alone.

        Raises:
            HeinzelError: If the entry is not one of this hz.
        """
        if not service.startswith(self._prefix):
            msg = f"This hz uses only keychain entries that begin with {self._prefix}"
            raise HeinzelError(msg)
        api, there = self._api, self._opened()
        where = {"kSecUseKeychain": there} if writes else {"kSecMatchSearchList": self._alone(there)}
        kind = api.k_("kSecClassGenericPassword")
        return api, {"kSecClass": kind, "kSecAttrService": service, "kSecAttrAccount": username, **where}

    def _opened(self) -> ctypes.c_void_p:
        """The keychain of the file, as long as it is unlocked; no window may ask for anything.

        Raises:
            KeychainClosedError: If the file is missing or locked.
        """
        file, sec = login_keychain(), self._api._sec  # noqa: SLF001 - the loaded framework
        if file.is_symlink() or not file.is_file():
            msg = "The login keychain of this Mac's account is not where macOS keeps it"
            raise KeychainClosedError(msg)
        self._api.Error.raise_for_status(sec.SecKeychainSetUserInteractionAllowed(ctypes.c_ubyte(0)))
        opened, status = ctypes.c_void_p(), ctypes.c_uint32()
        self._api.Error.raise_for_status(sec.SecKeychainOpen(str(file).encode(), ctypes.byref(opened)))
        self._api.Error.raise_for_status(sec.SecKeychainGetStatus(opened, ctypes.byref(status)))
        if not status.value & _UNLOCKED:
            msg = "The login keychain is locked; unlock it and try again"
            raise KeychainClosedError(msg)
        return opened

    def _alone(self, keychain: ctypes.c_void_p) -> ctypes.c_void_p:
        """A search list with this one keychain, so macOS looks into no other."""
        found = self._api._found  # noqa: SLF001 - the loaded framework
        make = found.CFArrayCreate
        make.restype = ctypes.c_void_p
        make.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_long, ctypes.c_void_p]
        one = (ctypes.c_void_p * 1)(keychain)
        return ctypes.c_void_p(
            make(None, one, 1, ctypes.addressof(ctypes.c_byte.in_dll(found, "kCFTypeArrayCallBacks")))
        )


__all__ = ["LoginKeychain", "login_keychain"]
