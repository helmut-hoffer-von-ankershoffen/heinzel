"""Persistent desktop ownership. macOS can assign a different device number at the next boot."""

import ctypes
import json
import os
import platform
import struct
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict

# Darwin sys/attr.h: bitmapcount, reserved, common, volume (ATTR_VOL_INFO | ATTR_VOL_UUID), dir, file, fork.
_VOLUME = struct.pack("=HHIIIII", 5, 0, 0, 0x80040000, 0, 0, 0)
_RESULT = struct.Struct("=I16s")
_NOFOLLOW = 1


def _volume_uuid(bundle: Path) -> str | None:
    """Read the containing volume UUID from the bundle itself, without following a symbolic link."""
    if platform.system() != "Darwin":
        return None
    read = ctypes.CDLL("/usr/lib/libSystem.B.dylib").getattrlist
    read.argtypes = (ctypes.c_char_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_ulong)
    read.restype = ctypes.c_int
    result = ctypes.create_string_buffer(_RESULT.size)
    if read(os.fsencode(bundle), _VOLUME, result, len(result), _NOFOLLOW):
        return None
    size, value = _RESULT.unpack(result.raw)
    return value.hex() if size == _RESULT.size and any(value) else None


class Receipt(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal[1] = 1
    release: str
    flavor: Literal["electron", "swift"] = "electron"  # "swift" is how a record names the native app
    device: int
    volume_uuid: str | None = None
    inode: int
    birth_time: int | None
    executable: str

    def binding(self) -> bytes:
        return json.dumps({"version": 1, "executable": self.executable}, ensure_ascii=False).encode()

    @classmethod
    def create(cls, bundle: Path, version: str, executable: Path, *, native: bool) -> Self:
        """Electron keeps the legacy wire format, which rejects additional keys."""
        info = bundle.lstat()
        return cls(
            release=version,
            flavor="swift" if native else "electron",
            device=info.st_dev,
            volume_uuid=_volume_uuid(bundle) if native else None,
            inode=info.st_ino,
            birth_time=getattr(info, "st_birthtime_ns", None),
            executable=str(executable),
        )

    def metadata(self) -> bytes:
        omit: set[str] = {"flavor"} if self.flavor == "electron" else set()
        if self.volume_uuid is None:
            omit.add("volume_uuid")
        return self.model_dump_json(exclude=omit).encode()

    def matches(self, bundle: Path, info: os.stat_result) -> bool:
        """Never fall back to a reused device number when a recorded UUID cannot be verified."""
        if info.st_ino != self.inode or getattr(info, "st_birthtime_ns", None) != self.birth_time:
            return False
        if self.volume_uuid is None:
            return info.st_dev == self.device
        return _volume_uuid(bundle) == self.volume_uuid
