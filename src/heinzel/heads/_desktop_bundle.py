"""Whether an unpacked desktop bundle is one release's Apple silicon app, and whether this Mac's macOS runs it."""

import platform
import plistlib
import stat
import struct
from pathlib import Path
from typing import cast

from heinzel.heads import _desktop_messages as say
from heinzel.kernel._desktop_app import EXECUTABLES, NATIVE_ID, DesktopApp

MAX_PLIST_BYTES = 64 * 1024
MACH_HEADER = struct.Struct("<8I")
MACH_64 = 0xFEEDFACF
CPU_ARM64 = 0x0100000C
MACH_EXECUTE = 2


def _numbers(version: str) -> list[int] | None:
    try:
        numbers = [int(part) for part in version.split(".")]
    except ValueError:
        return None
    while numbers and numbers[-1] == 0:  # 15 and 15.0 are the same macOS
        numbers.pop()
    return numbers


def newer_macos(bundle: Path) -> tuple[str, str] | None:
    """The oldest macOS the app at `bundle` runs on and the older one here; None when the app runs here.

    The native app needs a newer macOS than the Electron app it replaces, and macOS itself says so only when the app
    is opened: too late, once the app that did run is gone.
    """
    values = plistlib.loads((bundle / "Contents/Info.plist").read_bytes())
    wanted, here = values.get("LSMinimumSystemVersion"), platform.mac_ver()[0]
    if not isinstance(wanted, str):
        return None
    oldest, present = _numbers(wanted), _numbers(here)
    return (wanted, here) if oldest and present and present < oldest else None


def needs_macos(reason: str) -> say.Problem:
    """What a person reads then. Here, not in `_desktop_messages`: a server of an older hz holds that in memory."""
    return say.Problem(
        f"{reason} Nothing was changed.",
        "Update macOS, then run hz app install. Until then, run hz ui open to use Heinzel in your browser.",
    )


def identity_problem(found: DesktopApp) -> str | None:
    """Why `found` does not name itself as the native app or as the Electron app it follows; None when it does."""
    if found.symlink:
        return say.REASON_SYMLINK
    wanted = next((name for variant, name in EXECUTABLES.items() if variant == found.variant), None)
    if wanted is None:
        return say.reason_bundle_id(found.bundle_id, NATIVE_ID)
    if found.executable != wanted:
        return say.reason_executable(found.executable, wanted)
    return None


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
