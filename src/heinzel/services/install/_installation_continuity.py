"""Local, non-executing continuity evidence for an owned uv tool (ADR 0108)."""

import contextlib
import fcntl
import hashlib
import os
import re
import secrets
import stat
import sys
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path
from typing import Protocol

from heinzel.services.install import _continuity_records
from heinzel.services.install._bytecode import CACHE, is_bytecode, same_entries
from heinzel.services.install._continuity_records import DIRECTORY as _DIRECTORY
from heinzel.services.install._continuity_records import FLAGS as _FLAGS
from heinzel.services.install._continuity_records import PENDING as _PENDING
from heinzel.services.install._continuity_records import RECORD as _RECORD
from heinzel.services.install._continuity_records import private_record
from heinzel.services.install._interpreter_refusal import external_parents
from heinzel.services.install._interpreter_refusal import unverified as _unverified
from heinzel.services.install._unsettled import UnsettledError
from heinzel.spec._errors import HeinzelError

kept_records, put_back_records = _continuity_records.kept_records, _continuity_records.put_back_records  # moved there
drop_pending = _continuity_records.drop_pending


class _ChangedError(UnsettledError):
    """The installation changed while it was read: a later read may see it settled."""


class _Digest(Protocol):
    def update(self, data: bytes, /) -> None: ...


class Each:  # one walk's bytes into several digests that differ only in what they were given before it
    def __init__(self, *digests: _Digest) -> None:
        self.digests = digests

    def update(self, data: bytes, /) -> None:
        for digest in self.digests:
            digest.update(data)


_MAX_FILES = 100_000
_MAX_BYTES = 2_000_000_000
_SETTLE_NS = 2_000_000_000
_REUSE_NS = 60_000_000_000
_SNAPSHOTS = 3
"""Complete reads of one fingerprint; two consecutive ones must agree."""
_ATTEMPTS = 5
"""Reads in all, counting those that noticed a change under them and start the pair again."""
_RETRY_SECONDS = 0.05
GONE = "Installation changed during inspection (entry gone)."
_LEFT_RECORD = re.compile(r"\.heinzel-continuity-[0-9a-f]{32}")
_RECORD_BYTES = 65
"""A fingerprint in hex and its newline."""
_settled: dict[Path, tuple[object, str, str, int]] = {}
_seen: set[Path] = set()


def _identity(info: os.stat_result) -> tuple[int, ...]:
    return (
        info.st_dev,
        info.st_ino,
        info.st_mode,
        info.st_uid,
        info.st_gid,
        info.st_size,
        info.st_mtime_ns,
        info.st_ctime_ns,
    )


def _owned(info: os.stat_result, *, external: bool = False) -> None:
    owners = {os.getuid(), 0} if external else {os.getuid()}
    if info.st_uid not in owners or (not stat.S_ISLNK(info.st_mode) and info.st_mode & 0o022):
        msg = "Installation contains a file with unsafe ownership or permissions."
        raise HeinzelError(msg)


def _regular(fd: int, digest: _Digest, budget: list[int]) -> None:
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_BYTES - budget[1]:
        msg = "Unsafe or oversized installation file."
        raise HeinzelError(msg)
    budget[1] += info.st_size
    digest.update(info.st_size.to_bytes(8, "big"))
    remaining = info.st_size
    while remaining:
        chunk = os.read(fd, min(remaining, 1024 * 1024))
        if not chunk:
            msg = "Installation changed during inspection (file short read)."
            raise _ChangedError(msg)
        digest.update(chunk)
        remaining -= len(chunk)
    if _identity(info) != _identity(os.fstat(fd)):
        msg = "Installation changed during inspection (file metadata)."
        raise _ChangedError(msg)


def _place(info: os.stat_result) -> tuple[int, ...]:
    """A folder's identity: device, inode, mode, owner and group. Its size and times change with any entry in it."""
    return _identity(info)[:5]


def _ignored(relative: str, name: str) -> bool:
    """Entries a fingerprint never reads: bytecode, and the continuity files at the top (`relative` is "")."""
    return is_bytecode(relative, name) or (not relative and name in {_RECORD, _PENDING})


def _benign(directory: int, relative: str, names: list[str], before: tuple[int, ...], after: tuple[int, ...]) -> bool:
    """Whether a directory changed only by entries a fingerprint ignores, such as Python writing bytecode."""
    return before[:5] == after[:5] and same_entries(directory, names, partial(_ignored, relative))


class Observation:
    def __init__(self, prefix: Path, *, strict_identity: bool = False, receipt: bytes | None = None) -> None:
        self.prefix = prefix
        self.strict_identity = strict_identity
        self.receipt = receipt
        self.hash = hashlib.sha256()
        self.hash.update(b"heinzel-installation-continuity-v1\0" + os.fsencode(prefix) + b"\0")
        self.digest: _Digest = self.hash
        self.budget = [0, 0]

    def visit(self, directory: int, relative: str) -> None:
        before = _identity(os.fstat(directory))
        with os.scandir(directory) as scan:
            names = sorted(entry.name for entry in scan)
        for name in names:
            path = f"{relative}/{name}" if relative else name
            if not relative and name in {_RECORD, _PENDING}:
                continue
            self.budget[0] += 1
            if self.budget[0] > _MAX_FILES:
                msg = "Installation has too many files to inspect."
                raise HeinzelError(msg)
            compiled = is_bytecode(relative, name)
            try:
                info = os.stat(name, dir_fd=directory, follow_symlinks=False)
            except FileNotFoundError as exc:
                if compiled:  # Python has moved it to its place
                    continue
                raise _ChangedError(GONE) from exc
            _owned(info)
            if compiled and stat.S_ISREG(info.st_mode):
                continue
            encoded = os.fsencode(path)
            if name != CACHE or not stat.S_ISDIR(info.st_mode):
                self.digest.update(len(encoded).to_bytes(8, "big") + encoded + info.st_mode.to_bytes(4, "big"))
                if self.strict_identity:
                    held = _place(info) if stat.S_ISDIR(info.st_mode) else _identity(info)
                    self.digest.update(repr(held).encode("ascii"))
            self.entry(directory, name, path, info)
        after = _identity(os.fstat(directory))
        if before != after and not _benign(directory, relative, names, before, after):
            msg = "Installation changed during inspection (directory metadata)."
            raise _ChangedError(msg)

    def entry(self, directory: int, name: str, path: str, info: os.stat_result) -> None:
        if stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode):
            is_directory = stat.S_ISDIR(info.st_mode)
            try:
                fd = os.open(name, _DIRECTORY if is_directory else _FLAGS, dir_fd=directory)
            except FileNotFoundError as exc:
                if is_directory and name == CACHE:  # never counted, so nothing is missing
                    return
                raise _ChangedError(GONE) from exc
            try:
                same = _place if is_directory else _identity  # what is in a folder is compared by `visit`
                if same(info) != same(os.fstat(fd)):
                    msg = "Installation changed during inspection (entry identity)."
                    raise _ChangedError(msg)
                if is_directory:
                    self.visit(fd, path)
                elif path == "uv-receipt.toml" and self.receipt is not None:
                    _regular(fd, hashlib.sha256(), self.budget)
                    self.digest.update(len(self.receipt).to_bytes(8, "big"))
                    self.digest.update(self.receipt)
                else:
                    self.content(fd)
            finally:
                os.close(fd)
        elif stat.S_ISLNK(info.st_mode):
            self.link(directory, name, Path(path), info)
        else:
            msg = "Installation contains an unsafe file."
            raise HeinzelError(msg)

    def content(self, fd: int) -> None:
        _regular(fd, self.digest, self.budget)

    def link(self, directory: int, name: str, path: Path, info: os.stat_result) -> None:
        link = os.readlink(name, dir_fd=directory)
        self.digest.update(os.fsencode(link) + b"\0")
        target = (self.prefix / path.parent / link).resolve(strict=True)
        if target.is_relative_to(self.prefix) and (
            target in {self.prefix / _RECORD, self.prefix / _PENDING}
            or (target.suffix in {".pyc", ".pyo"} and target.is_file())
        ):
            msg = "Installation link points to excluded continuity or bytecode content."
            raise HeinzelError(msg)
        if not target.is_relative_to(self.prefix):
            if path.parent != Path("bin") or not re.fullmatch(r"python(?:3(?:\.\d+)?)?", name):
                msg = "Installation contains an unsafe external link."
                raise HeinzelError(msg)
            external_parents(target)
            fd = os.open(target, _FLAGS)
            try:
                info_target = os.fstat(fd)
                _owned(info_target, external=True)
                self.digest.update(os.fsencode(str(target)) + b"\0")
                self.digest.update(f"{info_target.st_uid}:{info_target.st_mode}\0".encode("ascii"))
                if self.strict_identity:
                    self.digest.update(repr(_identity(info_target)).encode("ascii"))
                self.content(fd)
            finally:
                os.close(fd)
        if _identity(info) != _identity(os.stat(name, dir_fd=directory, follow_symlinks=False)):
            msg = "Installation changed during inspection (link metadata)."
            raise _ChangedError(msg)


class _Metadata(Observation):
    """A snapshot's walk and refusals, with each file's filesystem identity in place of its bytes."""

    newest = 0

    def identity(self, info: os.stat_result) -> None:
        self.digest.update(repr(_identity(info)).encode("ascii"))
        self.newest = max(self.newest, info.st_mtime_ns, info.st_ctime_ns)

    def entry(self, directory: int, name: str, path: str, info: os.stat_result) -> None:
        if stat.S_ISREG(info.st_mode):
            self.identity(info)
        else:
            super().entry(directory, name, path, info)

    def content(self, fd: int) -> None:
        self.identity(os.fstat(fd))


def _metadata(prefix: Path) -> tuple[str, int] | None:
    """What a snapshot would visit, by identity, and its newest timestamp; None if it can't be observed now."""
    observation = _Metadata(prefix)
    try:
        root = os.open(prefix, _DIRECTORY)
        try:
            info = os.fstat(root)
            observation.digest.update(f"{info.st_dev}:{info.st_ino}\0".encode("ascii"))
            observation.visit(root, "")
        finally:
            os.close(root)
    except (HeinzelError, OSError, ValueError):
        return None
    return observation.hash.hexdigest(), observation.newest


def _settle(prefix: Path, target: object, before: tuple[str, int] | None, value: str) -> None:
    """Keep a fingerprint for reuse if no file changed while it was read and none is too new to tell a change by."""
    _settled.pop(prefix, None)
    if before is None:  # the first look at this tool; the next one brackets its read with two walks
        _seen.add(prefix)
        return
    after = _metadata(prefix)
    if after is None or after != before or after[1] > time.time_ns() - _SETTLE_NS:
        return
    _settled[prefix] = (target, after[0], value, time.monotonic_ns())


def _reusable(prefix: Path, target: object, metadata: tuple[str, int] | None) -> str | None:
    settled = _settled.get(prefix)
    if (
        settled is None
        or metadata is None
        or settled[:2] != (target, metadata[0])
        or time.monotonic_ns() - settled[3] > _REUSE_NS
    ):
        return None
    return settled[2]


def _snapshot(
    prefix: Path, *, strict_identity: bool = False, receipt: bytes | None = None, folder_identity: bool = True
) -> str:
    observation = Observation(prefix, strict_identity=strict_identity, receipt=receipt)
    root = os.open(prefix, _DIRECTORY)
    try:
        info = os.fstat(root)
        if folder_identity:
            observation.digest.update(f"{info.st_dev}:{info.st_ino}\0".encode("ascii"))
        if strict_identity:
            observation.digest.update(repr(_place(info)).encode("ascii"))
        observation.visit(root, "")
    finally:
        os.close(root)
    return observation.hash.hexdigest()


def _snapshot_both(prefix: Path) -> tuple[str, str]:
    """`_snapshot(prefix)` and `_snapshot(prefix, folder_identity=False)` from one walk: the same bytes, read once."""
    observation = Observation(prefix)
    content = observation.hash.copy()
    root = os.open(prefix, _DIRECTORY)
    try:
        info = os.fstat(root)
        observation.hash.update(f"{info.st_dev}:{info.st_ino}\0".encode("ascii"))
        observation.digest = Each(observation.hash, content)
        observation.visit(root, "")
    finally:
        os.close(root)
    return observation.hash.hexdigest(), content.hexdigest()


def _require_authority(authority: Callable[[], object], target: object) -> None:
    if authority() != target:
        msg = "Installation changed during inspection (authority mismatch)."
        raise HeinzelError(msg)


def _stable(  # noqa: PLR0913 - one walk, its three observation modes
    prefix: Path,
    authority: Callable[[], object],
    target: object,
    *,
    strict_identity: bool = False,
    receipt: bytes | None = None,
    folder_identity: bool = True,
) -> str:
    if not folder_identity:
        return agreed(authority, target, lambda: _snapshot(prefix, folder_identity=False))
    if receipt is not None:
        return agreed(authority, target, lambda: _snapshot(prefix, strict_identity=strict_identity, receipt=receipt))
    return agreed(
        authority, target, lambda: _snapshot(prefix, strict_identity=True) if strict_identity else _snapshot(prefix)
    )


def agreed[T](authority: Callable[[], object], target: object, read: Callable[[], T]) -> T:
    previous: T | None = None
    changed: _ChangedError | None = None
    completed = 0
    for attempt in range(_ATTEMPTS):
        _require_authority(authority, target)
        try:
            current = read()
        except _ChangedError as exc:  # something wrote while it was read; a later pair of reads must still agree
            changed, previous = exc, None
            time.sleep(_RETRY_SECONDS * (attempt + 1))
            continue
        _require_authority(authority, target)
        if previous == current:
            return current
        previous = current
        completed += 1
        if completed == _SNAPSHOTS:
            break
    if changed is not None and previous is None:
        raise changed
    msg = "Installation changed during inspection (snapshot mismatch)."
    raise _ChangedError(msg)


def physical_prefix(prefix: Path, *, private: bool) -> None:
    if prefix.resolve(strict=True) != prefix:
        msg = "The installation prefix must be a physical path."
        raise HeinzelError(msg)
    info = prefix.stat()
    if private and (info.st_uid != os.getuid() or info.st_mode & 0o022):
        msg = "The installation prefix is not privately owned."
        raise HeinzelError(msg)


def fingerprint(
    prefix: Path, authority: Callable[[], object], *, strict_identity: bool = False, receipt: bytes | None = None
) -> str:
    """Observe two consecutive matching snapshots under the same tool authority.

    Up to five snapshots allow a later stable observation after a transient change, also one a read noticed itself
    (a file or directory that changed under it); a directory that changed only by bytecode or the continuity files
    counts as unchanged, since none of them is read.
    This does not establish an atomic snapshot or uninterrupted history.

    A plain fingerprint repeated within a minute in this process is reused while every file keeps its size, timestamps
    and inode: one update asks for dozens, each reading the whole tool twice. The walk and its refusals still run.

    Raises:
        HeinzelError: If the installation cannot be inspected safely.
    """
    try:
        target = authority()
        physical_prefix(prefix, private=True)
        if strict_identity or receipt is not None:
            return _stable(prefix, authority, target, strict_identity=strict_identity, receipt=receipt)
        metadata = _metadata(prefix) if prefix in _seen else None
        if (known := _reusable(prefix, target, metadata)) is not None:
            _require_authority(authority, target)
            return known
        value = _stable(prefix, authority, target)
    except (OSError, ValueError) as exc:
        msg = "Cannot inspect the owned installation safely."
        raise HeinzelError(msg) from exc
    else:
        _settle(prefix, target, metadata, value)
        return value


def fingerprints(prefix: Path, authority: Callable[[], object]) -> tuple[str, str]:
    """`fingerprint` and `content_fingerprint`, each exactly its own value, from one walk per read instead of two.

    The walk and its refusals are the same; only the first counts the tool folder's identity. Two consecutive reads
    must agree on both. Right after a put-back nothing can be reused, so this halves what recovery reads.

    Raises:
        HeinzelError: If the installation cannot be inspected safely.
    """
    try:
        target = authority()
        physical_prefix(prefix, private=True)
        metadata = _metadata(prefix) if prefix in _seen else None
        value = agreed(authority, target, lambda: _snapshot_both(prefix))
    except (OSError, ValueError) as exc:
        msg = "Cannot inspect the owned installation safely."
        raise HeinzelError(msg) from exc
    else:
        _settle(prefix, target, metadata, value[0])
        return value


def content_fingerprint(prefix: Path, authority: Callable[[], object]) -> str:
    """Like `fingerprint`, but blind to which directory holds the tool: the same files in a recreated folder match.

    uv recreates the tool folder when the interpreter changes, so a folder put back from its copy has the old files
    in a new directory. Only that is ignored; every entry, mode, link and byte still counts.

    Raises:
        HeinzelError: If the installation cannot be inspected safely.
    """
    try:
        target = authority()
        physical_prefix(prefix, private=False)
        return _stable(prefix, authority, target, folder_identity=False)
    except (OSError, ValueError) as exc:
        msg = "Cannot inspect the owned installation safely."
        raise HeinzelError(msg) from exc


def _pending_exists(directory: int) -> bool:
    try:
        os.stat(_PENDING, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return False
    return True


def replace_receipt(
    prefix: Path, authority: Callable[[], object], expected: str, transform: Callable[[], bytes], *, fresh: bool = False
) -> str:
    """Replace a projected receipt under the continuity lock; uncertainty keeps the pending marker, `fresh` ends one.

    Raises:
        HeinzelError: If authority or generation cannot be established.
        OSError: If a private write or synchronization fails.
    """
    _validate_expected(expected)
    directory, name = os.open(prefix, _DIRECTORY), f".heinzel-receipt-{secrets.token_hex(16)}"
    marker = -1
    committed = False
    try:
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _verified_generation(prefix, authority, expected, directory, supersede=fresh)
        target = authority()
        replacement = transform()
        projected = fingerprint(prefix, authority, receipt=replacement)
        _require_generation(fingerprint(prefix, authority), expected)
        info = os.stat("uv-receipt.toml", dir_fd=directory, follow_symlinks=False)
        marker = os.open(_PENDING, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
        os.fsync(marker)
        marker_info = os.fstat(marker)
        os.fsync(directory)
        _require_generation(fingerprint(prefix, authority), expected)
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
        try:
            os.fchmod(fd, stat.S_IMODE(info.st_mode))
            if os.write(fd, replacement) != len(replacement):
                msg = "Could not write the complete uv receipt."
                raise HeinzelError(msg)
            os.fsync(fd)
            if _identity(os.stat("uv-receipt.toml", dir_fd=directory, follow_symlinks=False)) != _identity(info):
                msg = "The uv receipt changed during replacement."
                raise HeinzelError(msg)
            os.replace(name, "uv-receipt.toml", src_dir_fd=directory, dst_dir_fd=directory)
            os.fsync(directory)
            if authority() != target or fingerprint(prefix, authority) != projected:
                msg = "The replacement could not be verified; inspect the installation."
                raise HeinzelError(msg)
            if _identity(os.fstat(directory)) != _identity(prefix.stat()):
                msg = "The installation directory changed during replacement."
                raise HeinzelError(msg)
            _verify_marker(directory, marker_info)
            os.unlink(_PENDING, dir_fd=directory)
            committed = True
            return projected
        finally:
            _close_fd(fd, committed=committed)
    finally:
        if not committed:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(name, dir_fd=directory)
        if marker >= 0:
            _close_fd(marker, committed=committed)
        _close_fd(directory, committed=committed)


def matches(prefix: Path, authority: Callable[[], object], *, pending: bool = False) -> bool:
    """Read existing private evidence; checking never creates or changes it."""
    try:
        directory = os.open(prefix, _DIRECTORY)
        try:
            if not pending and _pending_exists(directory):
                return False
            if (found := private_record(directory)) is None:
                return False
            stored, info = found
            current = fingerprint(prefix, authority)
            return (
                _identity(os.stat(_RECORD, dir_fd=directory, follow_symlinks=False)) == _identity(info)
                and _identity(os.fstat(directory)) == _identity(prefix.stat())
                and (pending or not _pending_exists(directory))
                and stored == current + "\n"
            )
        finally:
            os.close(directory)
    except (OSError, HeinzelError):
        return False


def record(prefix: Path, authority: Callable[[], object], *, expected: str) -> None:
    """Seed only after the caller has independently verified an authorized mutation.

    Raises:
        HeinzelError: If the installation changes during inspection.
        OSError: If the private write, synchronization or writer lock fails.
    """
    _validate_expected(expected)
    directory = os.open(prefix, _DIRECTORY)
    name = f".heinzel-continuity-{secrets.token_hex(16)}"
    marker = -1
    committed = False
    try:
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        value = _verified_generation(prefix, authority, expected, directory)
        original_authority = authority()
        marker = os.open(_PENDING, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
        os.fsync(marker)
        marker_info = os.fstat(marker)
        os.fsync(directory)
        if fingerprint(prefix, authority) != value:
            msg = "Installation changed before recording continuity."
            raise HeinzelError(msg)
        if _identity(os.fstat(directory)) != _identity(prefix.stat()):
            msg = "Installation directory changed before recording continuity."
            raise HeinzelError(msg)
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=directory)
        try:
            data = (value + "\n").encode("ascii")
            if os.write(fd, data) != len(data):
                msg = "Could not write the complete continuity record."
                raise HeinzelError(msg)
            os.fsync(fd)
            created = os.fstat(fd)
            os.replace(name, _RECORD, src_dir_fd=directory, dst_dir_fd=directory)
            try:
                os.fsync(directory)
                _confirm_record(prefix, authority, original_authority, value)
            except (OSError, HeinzelError):
                _invalidate_record(directory, created)
                raise
            _verify_marker(directory, marker_info)
            os.unlink(_PENDING, dir_fd=directory)
            committed = True
        finally:
            _close_fd(fd, committed=committed)
    finally:
        if not committed:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(name, dir_fd=directory)
        if marker >= 0:
            _close_fd(marker, committed=committed)
        _close_fd(directory, committed=committed)


def _verified_generation(
    prefix: Path, authority: Callable[[], object], expected: str, directory: int, *, supersede: bool = True
) -> str:
    """The fingerprint `expected` names, read again; an earlier writer's leftover marker goes when this supersedes it.

    Raises:
        HeinzelError: If the installation isn't that generation, or the marker is unsafe.
        OSError: If the marker can't be removed durably.
    """
    value = fingerprint(prefix, authority)
    _require_generation(value, expected)
    if supersede:
        _remove_stale_marker(directory)
    return value


def _remove_stale_marker(directory: int) -> None:
    """Remove a pending marker an earlier writer left; the caller holds the writer lock, so none is running.

    Every writer creates the marker only under that lock and removes it once it committed; one that failed keeps it,
    so uncertainty stays visible until a verified generation is recorded or found to match the record.

    Raises:
        HeinzelError: If the marker isn't a private regular file of this user.
        OSError: If it can't be removed durably.
    """
    try:
        info = os.stat(_PENDING, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_nlink != 1:
        msg = "Continuity pending marker is unsafe; inspect the installation."
        raise HeinzelError(msg)
    os.unlink(_PENDING, dir_fd=directory)
    os.fsync(directory)


def clear_stale_pending(
    prefix: Path, authority: Callable[[], object], *, restarted: Callable[[], bool] = lambda: False
) -> bool:
    """Remove a pending marker left by an unfinished transaction when the installation matches its record again.

    That is the case after a put-back restored the verified generation, or when the transaction failed before it
    changed anything. `restarted` says it of a tool whose record is from before the computer started again: a record
    killed half way. What that record had only half written goes first. Under the writer lock, so no transaction is
    running. True if a marker was removed.

    Raises:
        HeinzelError: If the marker is unsafe.
        OSError: If it can't be removed durably.
    """
    directory = os.open(prefix, _DIRECTORY)
    try:
        try:
            fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False  # a writer runs now and finishes its own marker
        if not _pending_exists(directory):
            return False
        _remove_left_records(directory)
        if not matches(prefix, authority, pending=True) and not restarted():
            return False
        _remove_stale_marker(directory)
        return True
    finally:
        os.close(directory)


def _remove_left_records(directory: int) -> None:
    """Remove records a killed writer had not put in place; the caller holds the writer lock.

    Only `record`'s own names, and only private regular files of this user with no more than a record's bytes.

    Raises:
        OSError: If the folder can't be read or one can't be removed.
    """
    with os.scandir(directory) as scan:
        names = [entry.name for entry in scan if _LEFT_RECORD.fullmatch(entry.name)]
    for name in names:
        info = os.stat(name, dir_fd=directory, follow_symlinks=False)
        private = info.st_uid == os.getuid() and not info.st_mode & 0o077 and info.st_nlink == 1
        if stat.S_ISREG(info.st_mode) and private and info.st_size <= _RECORD_BYTES:
            os.unlink(name, dir_fd=directory)


def _validate_expected(expected: object) -> None:
    if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        msg = "The expected installation fingerprint is invalid."
        raise HeinzelError(msg)


def _require_generation(value: str, expected: str) -> None:
    if value != expected:
        msg = "The installation no longer matches the verified generation."
        raise HeinzelError(msg)


def _close_fd(fd: int, *, committed: bool) -> None:
    if committed:
        with contextlib.suppress(OSError):
            os.close(fd)
    else:
        os.close(fd)


def _verify_marker(directory: int, expected: os.stat_result) -> None:
    current = os.stat(_PENDING, dir_fd=directory, follow_symlinks=False)
    if (
        _identity(current) != _identity(expected)
        or not stat.S_ISREG(current.st_mode)
        or current.st_uid != os.getuid()
        or current.st_mode & 0o077
        or current.st_nlink != 1
    ):
        msg = "Continuity pending marker changed; inspect the installation."
        raise HeinzelError(msg)


def _invalidate_record(directory: int, created: os.stat_result) -> None:
    """Remove this transaction's unconfirmed record if it has not been replaced."""
    try:
        current = os.stat(_RECORD, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return
    if (current.st_dev, current.st_ino) == (created.st_dev, created.st_ino):
        os.unlink(_RECORD, dir_fd=directory)
        os.fsync(directory)


def _confirm_record(prefix: Path, authority: Callable[[], object], expected: object, value: str) -> None:
    msg = "Continuity record could not be confirmed after writing; inspect the installation."
    try:
        confirmed = (
            authority() == expected
            and fingerprint(prefix, authority) == value
            and matches(prefix, authority, pending=True)
        )
    except (OSError, HeinzelError) as exc:
        raise HeinzelError(msg) from exc
    if not confirmed:
        raise HeinzelError(msg)


def external_python(path: Path) -> tuple[str, str, tuple[int, ...]]:
    """Capture a physical, safely owned external interpreter without executing it.

    Raises:
        HeinzelError: If the interpreter cannot be verified.
    """
    try:
        if not path.is_absolute() or path.resolve(strict=True) != path:
            raise HeinzelError(_unverified(path, "is not a plain absolute path (a link, or relative)"))
        external_parents(path)
        fd = os.open(path, _FLAGS)
        try:
            info = os.fstat(fd)
            if info.st_uid not in {os.getuid(), 0}:
                raise HeinzelError(_unverified(path, "belongs to another user (as a Homebrew Python can)"))
            _owned(info, external=True)
            if not info.st_mode & 0o111:
                raise HeinzelError(_unverified(path, "is not executable"))
            digest = hashlib.sha256()
            _regular(fd, digest, [0, 0])
            return str(path), digest.hexdigest(), _identity(info)
        finally:
            os.close(fd)
    except OSError as exc:
        raise HeinzelError(_unverified(path, f"can't be read ({exc.strerror or exc})")) from exc


def tool_python(prefix: Path) -> tuple[str, str, tuple[int, ...]]:
    """Capture the selected tool's external Python link and its bytes.

    Raises:
        HeinzelError: If the link or target cannot be verified.
    """
    link = prefix / "bin/python"
    try:
        prefix = prefix.resolve(strict=True)
        link = prefix / "bin/python"
        before = link.lstat()
        if not stat.S_ISLNK(before.st_mode):
            raise HeinzelError(_unverified(link, "is no link to a Python outside the tool"))
        target = link.resolve(strict=True)
        if target.is_relative_to(prefix):
            raise HeinzelError(_unverified(target, "is inside the tool folder, not outside it"))
        result = external_python(target)
        if _identity(link.lstat()) != _identity(before):
            raise HeinzelError(_unverified(link, "changed while it was read"))
    except OSError as exc:
        raise HeinzelError(_unverified(link, f"can't be read ({exc.strerror or exc})")) from exc
    else:
        return result


regular, identity, FLAGS, DIRECTORY = _regular, _identity, _FLAGS, _DIRECTORY  # for `_startup_adoption`
metadata, physical, seen, settled = _metadata, physical_prefix, _seen, _settled  # for `_polled`
# Both import paths retain the historical serialization identity.
_published = "heinzel.kernel.install._installation_continuity"
_contract = {name for name, value in tuple(globals().items()) if getattr(value, "__module__", None) == __name__} | {
    "_seen",
    "_settled",
}
for _symbol in tuple(globals().values()):
    if getattr(_symbol, "__module__", None) == __name__:
        _symbol.__module__ = _published

# Like the spec contracts, adopt only a complete resident generation. Keep the
# module itself: copied functions would still use its globals, splitting patches
# and rebinding of caches between the two namespaces. A fresh facade is partial
# while importing us and must not be mistaken for a resident implementation.
_resident = sys.modules.get(_published)
if (
    _resident is not None
    and not getattr(getattr(_resident, "__spec__", None), "_initializing", False)
    and _contract <= vars(_resident).keys()
):
    sys.modules[__name__] = _resident
