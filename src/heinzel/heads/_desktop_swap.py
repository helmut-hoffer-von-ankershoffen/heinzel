"""The installer's one-step swap of two folders, and a name that macOS remembers wrongly after it."""

import ctypes
import os
from pathlib import Path

RENAME_SWAP = 0x00000002
RENAME_EXCL = 0x00000004


def rename(source: Path, target: Path, *, swap: bool = False) -> None:
    """Rename exclusively, or atomically exchange an owned target with the staging item.

    Raises:
        OSError: If the filesystem rejects the requested operation.
    """
    renamex = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True).renamex_np
    renamex.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
    renamex.restype = ctypes.c_int
    if renamex(os.fsencode(source), os.fsencode(target), RENAME_SWAP if swap else RENAME_EXCL):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), str(target))


def name_anew(private: Path) -> bool:
    """End a stale look at an app's place that shows the folder now at `private`; whether to look again.

    After about one swap in 50,000 on a busy Mac, macOS 27.2 goes on showing the folder from before under the app's
    name, to every process. Seconds of waiting, a sync and changes beside it did not end that; removing the old folder
    did. That moving it does too is likely but was never seen, so the folder in hz's hidden one is moved aside and back,
    if the list of the hidden folder confirms that it is there. What the names show then is for the caller to judge: if
    they are still wrong, hz stops as with every state it does not know, and the old app stays where it is.
    """
    aside = private.with_name(f"{private.name}.aside")
    if os.path.lexists(private):
        with os.scandir(private.parent) as entries:
            there = {entry.name: entry.inode() for entry in entries}
        if there.get(private.name) != private.lstat().st_ino:
            return False
        private.rename(aside)
    elif not os.path.lexists(aside):  # an hz that was ended between the two moves left it there
        return False
    aside.rename(private)
    return True
