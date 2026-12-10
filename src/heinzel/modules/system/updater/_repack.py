"""A wheel made from a plugin's installed files, so the plugin can stay without its source ever being read again.

uv resolves a git requirement from its cache or the repository; a kept plugin may have neither. The wheel holds exactly
the installed files, each checked against the installation's own `RECORD`, and the record of where they came from
(`heinzel_source.json`, which `heinzel.kernel._install_source` reads back). The receipt names the wheel for as long as
the plugin is kept, and uv writes every install record itself.
"""

__lazy_modules__ = ["heinzel.modules.system.updater._announced"]

import base64
import hashlib
import io
import json
import os
import secrets
import zipfile
from collections.abc import Mapping
from pathlib import Path

from heinzel import HeinzelError
from heinzel.kernel._install_source import KEPT_SOURCE, source_record
from heinzel.modules.system.updater._announced import installed_distribution

_INSTALL_RECORDS = ("RECORD", "direct_url.json", "INSTALLER", "REQUESTED", "uv_cache.json", KEPT_SOURCE)
"""What an installer writes about an installation, and the source record written anew below."""


def _digest(data: bytes) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()


def _member(path: Path, site: Path, prefix: Path, entry_points: set[str], data: str) -> str | None:
    """Where an installed file goes in the wheel; None for what the installer makes itself.

    Raises:
        HeinzelError: If the file lies outside the tool folder.
    """
    if path.is_relative_to(site):
        relative = path.relative_to(site)
        if relative.parts[0].endswith(".dist-info") and relative.name in _INSTALL_RECORDS:
            return None
        return None if "__pycache__" in relative.parts or relative.suffix == ".pyc" else relative.as_posix()
    if not path.is_relative_to(prefix):
        msg = f"it installed a file outside hz's folder: {path.name}"
        raise HeinzelError(msg)
    if path.parent == prefix / "bin":
        return None if path.name in entry_points else f"{data}/scripts/{path.name}"
    return f"{data}/data/{path.relative_to(prefix).as_posix()}"


def repack(prefix: Path, name: str, folder: Path, requirement: Mapping[str, object] | None) -> Path:
    """Write the wheel of the installed plugin `name` beneath `folder`, atomically; its path names its contents.

    `requirement` is the receipt's `entry` and `pin` for it; none for a plugin installed from such a wheel, whose own
    record carries them.

    Raises:
        HeinzelError: If the plugin isn't installed, or a file is missing or differs from what was installed.
        OSError: If it can't be read or written.
    """
    distribution = installed_distribution(prefix, name)
    files = distribution.files if distribution is not None else None
    source = source_record(distribution) if distribution is not None else None
    record: str | None = None
    if distribution is not None and source:
        if requirement is None:
            record = distribution.read_text(KEPT_SOURCE)
        else:
            record = json.dumps({"direct_url": source, **requirement}, sort_keys=True)
    if distribution is None or not files or not record:
        msg = f"Can't keep {name}: its installed files or their source can't be read. Nothing was changed."
        raise HeinzelError(msg)
    site = Path(os.path.normpath(Path(str(distribution.locate_file(""))).resolve()))
    root = prefix.resolve()
    stem = f"{name.replace('-', '_')}-{distribution.version}"
    entry_points = {e.name for e in distribution.entry_points if e.group in {"console_scripts", "gui_scripts"}}
    members: dict[str, tuple[bytes, int]] = {}
    info = ""
    for file in files:
        path = Path(os.path.normpath(site / str(file)))
        if path.parent.parent == site and path.parent.name.endswith(".dist-info") and path.name == "RECORD":
            info = path.parent.name
        if (member := _member(path, site, root, entry_points, f"{stem}.data")) is None:
            continue
        data = path.read_bytes() if path.is_file() else None
        if data is None or (file.hash is not None and file.hash.mode == "sha256" and _digest(data) != file.hash.value):
            msg = f"Can't keep {name}: {path.name} is missing or was changed since it was installed. Nothing changed."
            raise HeinzelError(msg)
        members[member] = (data, path.stat().st_mode)
    members[f"{info}/{KEPT_SOURCE}"] = (record.encode(), 0o644)
    wheel_text = distribution.read_text("WHEEL") or ""
    tag = next(
        (line.split(":", 1)[1].strip() for line in wheel_text.splitlines() if line.startswith("Tag:")),
        "py3-none-any",
    )
    lines = [f"{member},sha256={_digest(data)},{len(data)}" for member, (data, _) in members.items()]
    members[f"{info}/RECORD"] = ("\n".join([*lines, f"{info}/RECORD,,"]).encode() + b"\n", 0o644)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for member, (data, mode) in members.items():
            entry = zipfile.ZipInfo(member)
            entry.external_attr = (mode & 0o177777) << 16
            archive.writestr(entry, data)
    content = buffer.getvalue()
    wheel = folder / name / hashlib.sha256(content).hexdigest()[:16] / f"{stem}-{tag}.whl"
    wheel.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = wheel.with_name(f".{secrets.token_hex(8)}")
    try:
        temporary.write_bytes(content)
        temporary.replace(wheel)
    finally:
        temporary.unlink(missing_ok=True)
    return wheel
