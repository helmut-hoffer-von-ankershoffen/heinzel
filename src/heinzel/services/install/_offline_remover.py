"""Publisher-authenticated installed uv bytes copied before offline removal (ADR 0131)."""

import hashlib
import os
import platform
import secrets
import subprocess
from dataclasses import dataclass
from pathlib import Path

from heinzel.services import _resident
from heinzel.services.core._private_control import private_directory
from heinzel.services.install import _offline_uv as _policy
from heinzel.services.install._offline_uv import (
    ARTIFACTS,
    LICENSE_HASHES,
    MAX_BINARY,
    METADATA_HASH,
    VERSION,
)
from heinzel.services.install._tool_uninstall import owned_file, physical_directory
from heinzel.spec._errors import HeinzelError


def fsync_directory(path: Path) -> None:
    """Synchronize a physical owned directory after a durable record or cleanup change."""
    physical_directory(path)
    descriptor = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def selection() -> tuple[str, str]:
    """Select independently pinned native bytes; unsupported platforms fail before service effects.

    Raises:
        HeinzelError: If this platform has no compatible pinned remover.
    """
    return _policy.selection(ARTIFACTS, machine=platform.machine(), system=platform.system())


def _installed_bytes(prefix: Path) -> tuple[bytes, list[bytes]]:
    return _policy.installed_bytes(
        prefix,
        read_file=owned_file,
        select=selection,
        version=VERSION,
        metadata_hash=METADATA_HASH,
        license_hashes=LICENSE_HASHES,
        max_binary=MAX_BINARY,
    )


def verified_installed_path(prefix: Path) -> Path:
    """Authenticate current packaged uv metadata and opened bytes without executing or importing its package."""
    _installed_bytes(prefix)
    return prefix / "bin/uv"


@dataclass(frozen=True)
class VerifiedUV:
    """A publisher-verified binary copied to a private physical recovery directory."""

    path: Path
    digest: str
    identity: tuple[int, ...]

    def verify(self) -> None:
        """Reopen and recheck this exact private inode and its bytes before execution.

        Raises:
            HeinzelError: If the copy was replaced, redirected, changed or made writable by another user.
            OSError: If the private copy is unavailable.
        """
        captured = owned_file(self.path, limit=MAX_BINARY)
        if captured.identity != self.identity or hashlib.sha256(captured.content).hexdigest() != self.digest:
            msg = "The private offline remover changed; no further removal was attempted."
            raise HeinzelError(msg)


def stage(prefix: Path, directory: Path) -> VerifiedUV:
    """Verify installed dependency bytes and stage a protected remover before stopping any service.

    Raises:
        HeinzelError: If metadata, artifact, architecture or the private destination cannot be verified.
        OSError: If the installed dependency is absent or a physical copy cannot be saved.
    """
    binary, licenses = _installed_bytes(prefix)
    private_directory(directory)
    target = directory / f"uv-{secrets.token_hex(8)}"
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o500)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(binary)
        stream.flush()
        os.fsync(stream.fileno())
    notice = directory / "LICENSE.uv"
    descriptor = os.open(notice, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "wb") as stream:
        stream.write(b"\n\n".join(licenses))
        stream.flush()
        os.fsync(stream.fileno())
    fsync_directory(directory)
    captured = owned_file(target, limit=MAX_BINARY)
    prepared = VerifiedUV(target, hashlib.sha256(binary).hexdigest(), captured.identity)
    prepared.verify()
    try:
        result = subprocess.run(  # noqa: S603 - publisher-pinned bytes copied to a protected private inode
            [str(target), "--offline", "--no-config", "--no-python-downloads", "--version"],
            env={"PATH": "/usr/bin:/bin", "LANG": "C"},
            capture_output=True,
            text=True,
            check=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError) as error:
        msg = "The pinned offline remover cannot run on this installation; no service was stopped."
        raise HeinzelError(msg) from error
    if not result.stdout.startswith(f"uv {VERSION} ") and result.stdout.strip() != f"uv {VERSION}":
        msg = "The offline remover could not identify its pinned version; no service was stopped."
        raise HeinzelError(msg)
    prepared.verify()
    return prepared


# The kernel path stays this module's home for pickles of VerifiedUV and for patches (K2d).
_resident.publish(globals(), "heinzel.kernel.install._offline_uv")
