"""Tell an unchanged tool from a changed one after a restart of the computer (ADR 0108)."""

import os
import sys
from collections.abc import Callable
from pathlib import Path

from heinzel.services.install import _installation_continuity as continuity
from heinzel.services.install._continuity_records import DIRECTORY, RECORD, private_record
from heinzel.spec._errors import HeinzelError

DISKS = range(0x1000000, 0x1000000 + 48)
"""The device numbers of macOS's disks: major 1, and a minor counted from zero as disks and volumes turn up."""


def restarted(
    prefix: Path, authority: Callable[[], object], *, expected: str, platform: str = sys.platform
) -> bool | None:
    """Whether the tool's record is of the tool with the fingerprint `expected`, before the computer started again.

    macOS numbers its disks anew at every start, and a fingerprint counts the folder's device. So the record of an
    unchanged tool can stop matching at a restart. This tells that case from every other: the record must be one hz
    trusts (`private_record`) and come out of the same path, inode, entries, modes, links and bytes with another disk
    number macOS gives (`DISKS`). A second reading, of the plain fingerprint, must agree with the first.
    Anywhere else than on macOS nothing is said to match. None says nothing about the tool: hz does not trust the
    record, or something wrote meanwhile, so a later look may answer.

    Raises:
        HeinzelError: If the installation cannot be inspected safely.
    """
    if platform != "darwin":
        return False
    try:
        continuity.physical_prefix(prefix, private=True)
        directory = os.open(prefix, DIRECTORY)
        try:
            found = private_record(directory)
            if found is None:
                return None
            current, others = _on_every_disk(prefix)
            if current != expected:
                return None
            if found[0] not in {f"{other}\n" for other in others}:
                return False
            again = os.stat(RECORD, dir_fd=directory, follow_symlinks=False)
            unmoved = continuity.identity(again) == continuity.identity(found[1])
            return True if unmoved and continuity.fingerprint(prefix, authority) == expected else None
        finally:
            os.close(directory)
    except (OSError, ValueError) as exc:
        msg = "Cannot inspect the owned installation safely."
        raise HeinzelError(msg) from exc


def _on_every_disk(prefix: Path) -> tuple[str, frozenset[str]]:
    """The tool's fingerprint, and what it would be on every other disk number macOS gives, all from one walk."""
    observation = continuity.Observation(prefix)
    root = os.open(prefix, DIRECTORY)
    try:
        info = os.fstat(root)
        current, others = observation.hash.copy(), [observation.hash.copy() for disk in DISKS if disk != info.st_dev]
        current.update(f"{info.st_dev}:{info.st_ino}\0".encode("ascii"))
        for digest, disk in zip(others, (disk for disk in DISKS if disk != info.st_dev), strict=True):
            digest.update(f"{disk}:{info.st_ino}\0".encode("ascii"))
        observation.digest = continuity.Each(current, *others)
        observation.visit(root, "")
    finally:
        os.close(root)
    return current.hexdigest(), frozenset(digest.hexdigest() for digest in others)
