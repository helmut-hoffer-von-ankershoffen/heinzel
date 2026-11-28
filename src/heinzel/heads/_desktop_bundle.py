"""Whether an unpacked desktop bundle is one release's Apple silicon app: its Info.plist and its Mach-O header."""

import plistlib
import stat
import struct
from pathlib import Path
from typing import cast

MAX_PLIST_BYTES = 64 * 1024
MACH_HEADER = struct.Struct("<8I")
MACH_64 = 0xFEEDFACF
CPU_ARM64 = 0x0100000C
MACH_EXECUTE = 2


def check_bundle(bundle: Path, version: str, bundle_id: str, executable_name: str) -> None:
    """Refuse a bundle that is not `bundle_id` at `version` with an Apple silicon executable `executable_name`.

    Raises:
        ValueError: If the metadata or the executable is not the expected one.
        OSError: If a part of the bundle can't be read.
        xml.parsers.expat.ExpatError: If the Info.plist is not XML.
        struct.error: If the executable is shorter than a Mach-O header.
    """
    contents = bundle / "Contents"
    metadata = contents / "Info.plist"
    executable = contents / "MacOS" / executable_name
    info = metadata.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_PLIST_BYTES:
        msg = f"{metadata} is not a small regular file"
        raise ValueError(msg)
    identity = plistlib.loads(metadata.read_bytes())
    if not isinstance(identity, dict):
        msg = f"{metadata} is not a dictionary"
        raise ValueError(msg)  # noqa: TRY004 - one error kind for every mismatch, as callers expect
    values = cast("dict[str, object]", identity)
    if (
        values.get("CFBundleIdentifier"),
        values.get("CFBundleExecutable"),
        values.get("CFBundleShortVersionString"),
    ) != (bundle_id, executable_name, version):
        msg = f"{metadata} names another app or release"
        raise ValueError(msg)
    mode = executable.lstat().st_mode
    if not stat.S_ISREG(mode) or not mode & stat.S_IXUSR:
        msg = f"{executable} is not an executable file"
        raise ValueError(msg)
    with executable.open("rb") as file:
        magic, cpu, _, kind, *_ = MACH_HEADER.unpack(file.read(MACH_HEADER.size))
    if (magic, cpu, kind) != (MACH_64, CPU_ARM64, MACH_EXECUTE):
        msg = f"{executable} is not an Apple silicon executable"
        raise ValueError(msg)
