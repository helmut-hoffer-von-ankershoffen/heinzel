"""A wheel made from a plugin's installed files, so an update keeps the plugin without reading its source.

uv resolves a git requirement from its cache or the repository; a kept plugin may have neither. The wheel holds exactly
the installed files, each checked against the installation's own `RECORD`, and after the install the plugin's record
of where it came from is put back as it was.
"""

__lazy_modules__ = ["heinzel.modules.system.updater._announced"]

import base64
import hashlib
import os
import zipfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from heinzel import HeinzelError
from heinzel.modules.system.updater._announced import installed_distribution

if TYPE_CHECKING:
    import importlib.metadata

SOURCE_RECORDS = ("RECORD", "direct_url.json", "INSTALLER", "REQUESTED", "uv_cache.json")
"""What an installer writes about an installation, not part of the package: left out, and put back afterwards."""


@dataclass(frozen=True)
class Repacked:
    """One plugin's wheel and the install records to put back."""

    name: str
    version: str
    wheel: Path
    records: dict[str, bytes]


def _digest(data: bytes) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()


def _member(path: Path, site: Path, prefix: Path, entry_points: set[str], data: str) -> str | None:
    """Where an installed file goes in the wheel; None for what the installer makes itself.

    Raises:
        HeinzelError: If the file lies outside the tool folder.
    """
    if path.is_relative_to(site):
        relative = path.relative_to(site)
        if relative.parts[0].endswith(".dist-info") and relative.name in SOURCE_RECORDS:
            return None
        return None if "__pycache__" in relative.parts or relative.suffix == ".pyc" else relative.as_posix()
    if not path.is_relative_to(prefix):
        msg = f"it installed a file outside hz's folder: {path.name}"
        raise HeinzelError(msg)
    if path.parent == prefix / "bin":
        return None if path.name in entry_points else f"{data}/scripts/{path.name}"
    return f"{data}/data/{path.relative_to(prefix).as_posix()}"


def repack(prefix: Path, name: str, folder: Path) -> Repacked:
    """Write the wheel of the installed plugin `name` into `folder`.

    Raises:
        HeinzelError: If the plugin isn't installed, or a file is missing or differs from what was installed.
        OSError: If it can't be read or written.
    """
    distribution = installed_distribution(prefix, name)
    files = distribution.files if distribution is not None else None
    if distribution is None or not files:
        msg = f"Can't keep {name}: its installed files can't be listed. Nothing was changed."
        raise HeinzelError(msg)
    site = Path(os.path.normpath(Path(str(distribution.locate_file(""))).resolve()))
    root = prefix.resolve()
    version = distribution.version
    stem = f"{name.replace('-', '_')}-{version}"
    entry_points = {e.name for e in distribution.entry_points if e.group in {"console_scripts", "gui_scripts"}}
    members: dict[str, tuple[bytes, int]] = {}
    records: dict[str, bytes] = {}
    info = ""
    for file in files:
        path = Path(os.path.normpath(site / str(file)))
        if path.parent.parent == site and path.parent.name.endswith(".dist-info") and path.name in SOURCE_RECORDS:
            info = path.parent.name
            if path.is_file():
                records[path.name] = path.read_bytes()
            continue
        if (member := _member(path, site, root, entry_points, f"{stem}.data")) is None:
            continue
        data = path.read_bytes() if path.is_file() else None
        if data is None or (file.hash is not None and file.hash.mode == "sha256" and _digest(data) != file.hash.value):
            msg = f"Can't keep {name}: {path.name} is missing or was changed since it was installed. Nothing changed."
            raise HeinzelError(msg)
        members[member] = (data, path.stat().st_mode)
    tag = next(
        (
            line.split(":", 1)[1].strip()
            for line in (distribution.read_text("WHEEL") or "").splitlines()
            if line.startswith("Tag:")
        ),
        "py3-none-any",
    )
    lines = [f"{member},sha256={_digest(data)},{len(data)}" for member, (data, _) in members.items()]
    members[f"{info}/RECORD"] = ("\n".join([*lines, f"{info}/RECORD,,"]).encode() + b"\n", 0o644)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    wheel = folder / f"{stem}-{tag}.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        for member, (data, mode) in members.items():
            entry = zipfile.ZipInfo(member)
            entry.external_attr = (mode & 0o177777) << 16
            archive.writestr(entry, data)
    return Repacked(name, version, wheel, records)


def restore_all(prefix: Path, kept: Mapping[str, Repacked]) -> None:
    """`restore_records` for each kept plugin.

    Raises:
        HeinzelError: If the install didn't leave a kept version.
        OSError: If a record can't be written.
    """
    for wheel in kept.values():
        restore_records(prefix, wheel)


def restore_records(prefix: Path, kept: Repacked) -> None:
    """Put back the plugin's install records, each as a new file (uv may link files with its cache).

    Raises:
        HeinzelError: If the install didn't leave the kept version.
        OSError: If a record can't be written.
    """
    distribution: importlib.metadata.Distribution | None = installed_distribution(prefix, kept.name)
    if distribution is None or distribution.version != kept.version:
        msg = f"The update didn't keep {kept.name} {kept.version}; look at the installation."
        raise HeinzelError(msg)
    record = next(f for f in distribution.files or [] if f.name == "RECORD" and f.parent.name.endswith(".dist-info"))
    info = Path(str(distribution.locate_file(record))).parent
    for name, data in kept.records.items():
        temporary = info / f".{name}.kept"
        temporary.write_bytes(data)
        temporary.replace(info / name)
