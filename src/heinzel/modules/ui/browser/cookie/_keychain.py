"""Chrome's password from the macOS login Keychain, through the Security framework (ADR 0173).

`SecItemCopyMatching` asks for the generic password "Chrome Safe Storage" (account "Chrome"). hz is not on that
item's access list, so macOS asks the person first, in its own dialog, naming the app that asks; Deny ends the import
with nothing read. The password is returned as a `bytearray` the caller wipes; it is never stored, logged or cached,
and asked for again on every import. No other process (`security`) and no shell is involved.

macOS grants the program that asks, which is the Python interpreter hz runs in. "Always Allow" would let every script
that interpreter runs read the password again without a prompt, so every consent asks the person to choose "Allow".
This is asked only after the person allowed the import in the desktop app's own dialog (ADR 0173).

With the flag `app_cookie_import` (read from the person's own files) this module asks nothing: the signed Mac app
reads the key, and `chrome_password` refuses before it touches the Security framework. When that flag ships, this
file and `_crypto.py` are deleted (ADR 0189). Until the person takes Python off the Keychain item's access list,
any script the same interpreter runs can still ask macOS itself; no code of hz can take that back.
"""

__lazy_modules__ = ["heinzel.modules.ui.browser.cookie._app_import"]

import ctypes
from typing import Final

from heinzel.kernel import HeinzelError
from heinzel.modules.ui.browser.cookie._app_import import NO_KEY, app_decrypts

SERVICE: Final = "Chrome Safe Storage"
ACCOUNT: Final = "Chrome"
_UTF8: Final = 0x08000100
_NOT_FOUND: Final = -25300
_CANCELLED: Final = -128
_DENIED: Final = (-25293, -25308, -60005, -25315)
_SECURITY: Final = "/System/Library/Frameworks/Security.framework/Security"
_FOUNDATION: Final = "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"


class KeychainRefusedError(HeinzelError):
    """The person said no to macOS's question, or Chrome's password is not in this Mac's Keychain."""


def chrome_password(service_name: str = SERVICE, account_name: str = ACCOUNT) -> bytearray:
    """Ask macOS for Chrome's Safe Storage password; macOS shows its own prompt to the person.

    The names are parameters for the tests alone, which ask for an item that does not exist (no prompt, no secret).

    Raises:
        KeychainRefusedError: If the person denied or cancelled, or Chrome never stored a password here.
        OSError: If this system has no Keychain (any system but macOS).
    """
    if app_decrypts():
        raise KeychainRefusedError(NO_KEY)
    security = ctypes.CDLL(_SECURITY)
    foundation = ctypes.CDLL(_FOUNDATION)
    pointer = ctypes.c_void_p
    foundation.CFStringCreateWithCString.restype = pointer
    foundation.CFStringCreateWithCString.argtypes = [pointer, ctypes.c_char_p, ctypes.c_uint32]
    foundation.CFDictionaryCreate.restype = pointer
    foundation.CFDictionaryCreate.argtypes = [pointer, pointer, pointer, ctypes.c_long, pointer, pointer]
    foundation.CFDataGetLength.restype = ctypes.c_long
    foundation.CFDataGetLength.argtypes = [pointer]
    foundation.CFDataGetBytePtr.restype = pointer
    foundation.CFDataGetBytePtr.argtypes = [pointer]
    foundation.CFRelease.argtypes = [pointer]
    security.SecItemCopyMatching.restype = ctypes.c_int32
    security.SecItemCopyMatching.argtypes = [pointer, ctypes.POINTER(pointer)]

    def constant(library: ctypes.CDLL, name: str) -> int | None:
        return pointer.in_dll(library, name).value

    service = foundation.CFStringCreateWithCString(None, service_name.encode(), _UTF8)
    account = foundation.CFStringCreateWithCString(None, account_name.encode(), _UTF8)
    try:
        if not service or not account:
            msg = "CoreFoundation could not make the Keychain query."
            raise OSError(msg)
        pairs = [
            (constant(security, "kSecClass"), constant(security, "kSecClassGenericPassword")),
            (constant(security, "kSecAttrService"), service),
            (constant(security, "kSecAttrAccount"), account),
            (constant(security, "kSecReturnData"), constant(foundation, "kCFBooleanTrue")),
            (constant(security, "kSecMatchLimit"), constant(security, "kSecMatchLimitOne")),
        ]
        keys = (pointer * len(pairs))(*(key for key, _ in pairs))
        values = (pointer * len(pairs))(*(value for _, value in pairs))
        query = foundation.CFDictionaryCreate(
            None,
            keys,
            values,
            len(pairs),
            ctypes.addressof(pointer.in_dll(foundation, "kCFTypeDictionaryKeyCallBacks")),
            ctypes.addressof(pointer.in_dll(foundation, "kCFTypeDictionaryValueCallBacks")),
        )
        if not query:
            msg = "CoreFoundation could not make the Keychain query."
            raise OSError(msg)
        try:
            found = pointer()
            status = security.SecItemCopyMatching(query, ctypes.byref(found))
        finally:
            foundation.CFRelease(query)
    finally:
        for made in (service, account):
            if made:
                foundation.CFRelease(made)
    if status != 0 or not found.value:
        raise KeychainRefusedError(_refusal(status))
    try:
        length = foundation.CFDataGetLength(found)
        data = foundation.CFDataGetBytePtr(found)
        password = bytearray(ctypes.string_at(data, length))  # the CFData is released, never written to
    finally:
        foundation.CFRelease(found)
    return password


def _refusal(status: int) -> str:
    if status == _NOT_FOUND:
        return "Chrome keeps no Safe Storage password in this Mac's Keychain; open Chrome once, then try again."
    if status == _CANCELLED or status in _DENIED:
        return "macOS did not allow reading Chrome's Safe Storage password, so nothing was imported."
    return f"macOS could not read Chrome's Safe Storage password (status {status}), so nothing was imported."
