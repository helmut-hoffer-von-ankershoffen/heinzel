"""Verified recovery of an installation mutation whose owning process provably ended.

`mutation-pending.json` fences every supervised start while an update changes the installed tool. When the process
that wrote it dies (a reboot, a crash, a kill), nothing completes the transaction, and the fence used to stay forever:
the web launcher exited 75 at every start and update, install and restart all refused.

A marker is recovered only while the caller holds the daemon lifecycle lock (so no live mutation scope exists) and
only with all of this evidence:

- the marker is an exact, owner-private record this code wrote: the `{"token", "pid", "boot"}` form, which every
  release that can still update writes (0.9.66 or later, ADR 0180), since 0.9.99 with the owner's process group and
  birth (`_left_at_work`);
- its owner provably ended: it was written in an earlier boot (a different recorded boot identity, or, when no
  identity was recorded, a modification time before the current boot), or in this boot by a recorded process id that
  no longer exists or now belongs to a process that started after the marker was written (a reused id); or its
  scope provably ended: in this boot, the caller holds the lifecycle lock every mutation
  scope holds for its whole life (an exclusive `flock`, so the owner's own process can't hold it twice either), and
  the marker is older than `SCOPE_RELEASED_AFTER`. That is a scope that raised and left its marker in a process that
  still runs (the web server whose automatic update failed), which otherwise fences every later update for as long as
  the server lives;
- nothing that an owner which is gone had started is still at work, for `WORK_LEFT_FOR` at most: uv lives on when hz
  alone is killed;
- no other installation gate or rollback copy remains, and any new handover request belongs to the verified mutation;
- the installed tool matches its durable startup checkpoint, which updates write only for a verified generation; or
  the mutation was a keep, skip or undo of a plugin on an installation that had no matching checkpoint to begin with,
  and its copy of the tool folder has been put back or retired.

The marker is not deleted: it is moved, with its exact bytes, to an archive beside it, after a receipt names the
evidence. Only a matching startup checkpoint can also retire an older request whose completed handover proves it
belongs to a different tool generation. The old request moves first, under both locks and with the same receipt.

A tool that matches no checkpoint (rebuilt outside hz) cannot vouch for itself. Then only the standard installer may
retire the marker: its owner provably ended and no rollback copy or other pending change remains. The marker fences
everything until the reinstalled tool is verified and recorded; then it is archived the same way, together with any
handover request, which names a tool that no longer exists.
No profile, ownership, authentication, notification or session data is read or changed.
"""

__lazy_modules__ = [
    "heinzel.modules.system.daemon._left_at_work",
    "heinzel.modules.system.daemon._mutation_scope",
    "heinzel.modules.system.daemon._recovery_files",
]

import ctypes
import hashlib
import json
import logging
import os
import re
import secrets
import struct
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, cast

from heinzel import HeinzelError
from heinzel.kernel import Installation, installation_mutation_paths
from heinzel.kernel._install_source import unrecorded_change
from heinzel.modules.system.daemon._left_at_work import Process, born, left_by, members
from heinzel.modules.system.daemon._mutation_scope import MutationHandover
from heinzel.modules.system.daemon._recovery_files import RecoveryFile, path_absent, recovery_file, rename_exclusive
from heinzel.services.core._remembered import remembered

if TYPE_CHECKING:
    from pydantic import JsonValue

from heinzel.kernel._logging import log_event

logger = logging.getLogger(__name__)

MUTATION = "mutation-pending.json"
_STARTUP_PENDING = ".heinzel-startup-pending"
_TOKEN = re.compile(r"[a-f0-9]{64}")
_BOOT = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
_MAX_PID, _MAX_BIRTH = 2**31 - 1, 2**63 - 1
_OWNED = frozenset({"process_group", "born"})
_PROC_STAT = Path("/proc/stat")
_LINUX_BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
_TIMEVAL = struct.Struct("=qi")  # struct timeval on 64-bit Darwin: time_t seconds, suseconds_t microseconds
_LIMIT = 4096
SCOPE_RELEASED_AFTER = timedelta(minutes=30)
"""A marker in this boot whose live owner no longer holds the lifecycle lock is abandoned only after this long, so a
change that just failed has finished whatever it does after its scope (a rollback leaves its own gates) first."""
WORK_LEFT_FOR = timedelta(minutes=15)
"""How long a change goes on without its hz because of what that hz had started, from the beginning of the youngest of
it: as long as hz itself lets uv run (`COMMAND_TIMEOUT`). What works longer hangs, and no job starts meanwhile."""
OVERDUE = "owner-exited-work-overdue"
"""The evidence for that, in the receipt and in the log, once: the marker is archived."""
_SCOPE_RELEASED_AFTER_NS = SCOPE_RELEASED_AFTER // timedelta(microseconds=1) * 1000


@dataclass(frozen=True, slots=True)
class MutationOwner:
    """Who wrote a pending mutation marker, as far as its exact recorded form says."""

    token: str
    pid: int
    boot: str | None
    group: int | None = None
    """Its process group, which uv is in as well; None in a marker of an older hz, like the next."""
    born: int | None = None
    """When it was born (`_left_at_work.born`): no process that gets its id later has that."""


def mutation_record(
    token: str, pid: int, boot: str | None, group: int | None = None, birth: int | None = None
) -> dict[str, str | int]:
    """The marker a mutation scope writes: its token, the process, group and boot that own it, and when it was born."""
    record: dict[str, str | int] = {"token": token, "pid": pid}
    if boot is not None and _BOOT.fullmatch(boot):
        record["boot"] = boot
    if group is not None and birth is not None:
        record |= {"process_group": group, "born": birth}
    return record


def own_record(token: str, boot: str | None) -> dict[str, str | int]:
    """The marker of a change that this process makes."""
    return mutation_record(token, os.getpid(), boot, os.getpgrp(), born(os.getpid()))


def _counted(value: object, most: int = _MAX_PID) -> int | None:
    return value if type(value) is int and 0 < value <= most else None


def parse_marker(content: bytes) -> MutationOwner | None:
    """Accept only the exact indented form written by `DaemonService._write_state`, else None."""
    try:
        parsed: object = json.loads(content)
    except ValueError:
        return None
    if not isinstance(parsed, dict) or content != (json.dumps(parsed, indent=2) + "\n").encode():
        return None
    value = cast("dict[str, object]", parsed)
    token, pid, boot = value.get("token"), _counted(value.get("pid")), value.get("boot")
    if not isinstance(token, str) or _TOKEN.fullmatch(token) is None or pid is None:
        return None
    if boot is not None and not (isinstance(boot, str) and _BOOT.fullmatch(boot) is not None):
        return None
    group, birth = _counted(value.get("process_group")), _counted(value.get("born"), _MAX_BIRTH)
    known = {"token", "pid", "boot"} if group is None or birth is None else {*_OWNED, "token", "pid", "boot"}
    return None if set(value) - known else MutationOwner(token, pid, boot, group, birth)


def marker_token_matches(content: bytes, token: str) -> bool:
    """Whether `content` is the exact marker form holding `token`."""
    owner = parse_marker(content)
    return owner is not None and secrets.compare_digest(owner.token, token)


def _darwin_sysctl(name: bytes) -> bytes | None:
    library = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    size = ctypes.c_size_t(0)
    if library.sysctlbyname(name, None, ctypes.byref(size), None, ctypes.c_size_t(0)) or not 0 < size.value <= _LIMIT:
        return None
    buffer = ctypes.create_string_buffer(size.value)
    if library.sysctlbyname(name, buffer, ctypes.byref(size), None, ctypes.c_size_t(0)):
        return None
    return buffer.raw[: size.value]


def _read(path: Path) -> str:
    with path.open("rb") as source:
        return source.read(_LIMIT * 16).decode("ascii")


def host_boot(platform: str = sys.platform) -> tuple[str | None, int | None]:
    """The current boot's identity and wall-clock start in nanoseconds, read natively; None for what is unknown.

    Darwin: `kern.bootsessionuuid` and `kern.boottime` through sysctlbyname(3). Linux: the kernel's random boot_id and
    the `btime` line of /proc/stat. No process is started and no service manager is asked.
    """
    identity: str | None = None
    started: int | None = None
    try:
        if platform == "darwin":
            raw = _darwin_sysctl(b"kern.bootsessionuuid")
            identity = raw.rstrip(b"\0").decode("ascii").lower() if raw else None
            timeval = _darwin_sysctl(b"kern.boottime")
            if timeval is not None and len(timeval) >= _TIMEVAL.size:
                seconds, micros = _TIMEVAL.unpack_from(timeval)
                started = seconds * 1_000_000_000 + micros * 1_000 if seconds > 0 else None
        elif platform == "linux":
            identity = _read(_LINUX_BOOT_ID).strip().lower()
            found = re.search(r"(?m)^btime (\d+)$", _read(_PROC_STAT))
            started = int(found[1]) * 1_000_000_000 if found else None
    except (OSError, ValueError, struct.error):
        return None, None
    return (identity if identity and _BOOT.fullmatch(identity) else None), started


def process_exists(pid: int) -> bool:
    """Whether any process has `pid`; a process of another user counts, so only a missing one is proof."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def process_started_ns(pid: int) -> int | None:
    """When the process `pid` started, wall clock in nanoseconds; None when there is none or it can't be read."""
    import psutil  # noqa: PLC0415 - only a marker whose recorded process still exists needs it

    try:
        return round(psutil.Process(pid).create_time() * 1_000_000_000)
    except (psutil.Error, OSError, ValueError):
        return None


PID_REUSE_MARGIN_NS = 3_600_000_000_000
"""A process with the marker's id that started this much later than the marker was written can't have written it.

An hour, not a second: both are wall-clock times, and a clock set back between the owner's start and its write must
never make a live owner look like a stranger."""


@dataclass(frozen=True, slots=True)
class Evidence:
    """What the current host says about a marker's owner."""

    current_boot: str | None
    boot_started_ns: int | None
    exists: Callable[[int], bool] = process_exists
    started_ns: Callable[[int], int | None] = lambda pid: process_started_ns(pid)  # noqa: PLW0108 - read at call time
    """When a process that has the recorded id started: a later start than the marker proves the id was reused."""
    born: Callable[[int], int | None] = lambda pid: born(pid)  # noqa: PLW0108 - as above
    members: Callable[[int], list[Process] | None] = lambda group: members(group)  # noqa: PLW0108 - as above
    """The processes of the owner's group: what it started may be among them when it is gone."""
    lifecycle_held_at_ns: int | None = None
    """Set only by a caller that holds the lifecycle lock: the wall clock then, in nanoseconds. No live mutation scope
    exists while it is held, so an older marker of a still-running owner is one its scope left behind."""


def _process_gone(owner: MutationOwner, marker: RecoveryFile, evidence: Evidence) -> str | None:
    """Why the recorded process in this boot is not the owner any more: it exited, or its id now names a later one."""
    if owner.born is not None and (birth := evidence.born(owner.pid)) is not None:
        return None if birth == owner.born else "owner-pid-reused"
    if owner.pid == os.getpid():
        return None
    if not evidence.exists(owner.pid):
        return "owner-exited"
    started = evidence.started_ns(owner.pid)
    if started is not None and started - marker.modified_ns >= PID_REUSE_MARGIN_NS:
        return "owner-pid-reused"
    return None


def _at_work_since(owner: MutationOwner, marker: RecoveryFile, evidence: Evidence) -> float | None:
    """Since when the youngest process works that the owner had started, by the clock; None when none is left.

    uv may be on its third try, long after the change began. While nobody can say what is left, that beginning counts.
    """
    if owner.born is None or owner.group is None:
        return None  # an older hz wrote the marker: nobody can say, and it counted as ended
    left = left_by(owner.born, owner.group, evidence.members)
    return marker.modified_ns / 1e9 if left is None else max((process.since for process in left), default=None)


def _overdue(since: float, evidence: Evidence) -> bool:
    """Whether what is left works longer than it may; so does what a wrong clock let begin later than now."""
    now = (evidence.lifecycle_held_at_ns or time.time_ns()) / 1e9
    began = remembered(since, now)
    return began is None or now - began >= WORK_LEFT_FOR.total_seconds()


def owner_ended(owner: MutationOwner, marker: RecoveryFile, evidence: Evidence) -> str | None:
    """Why the owner can no longer run, or None when that isn't proven."""
    by_identity = (
        None
        if owner.boot is None or evidence.current_boot is None
        else owner.boot.lower() != evidence.current_boot.lower()
    )
    by_time = None if evidence.boot_started_ns is None else marker.modified_ns < evidence.boot_started_ns
    if by_identity is not None and by_time is not None and by_identity != by_time:
        return None  # contradictory clocks or identities prove nothing
    earlier = by_identity if by_identity is not None else by_time
    if earlier:
        return "previous-boot"
    if earlier is not False:
        return None
    gone = _process_gone(owner, marker, evidence)
    if gone is not None:
        since = _at_work_since(owner, marker, evidence)
        if since is None:
            return gone
        return OVERDUE if _overdue(since, evidence) else None
    held_at = evidence.lifecycle_held_at_ns
    released = held_at is not None and held_at - marker.modified_ns >= _SCOPE_RELEASED_AFTER_NS
    return "scope-released" if released else None


def _other_gates_absent(state: Path, installation: Installation, ignored: tuple[Path, ...] = ()) -> bool:
    daemon = state / "daemon"
    paths = (
        *installation_mutation_paths(installation.prefix, state),
        daemon / "handover-pending.json",
        state / "auto-update/before-update.partial",
        state / "auto-update/after-update",
    )
    return all(path_absent(path) for path in paths if path not in {daemon / MUTATION, *ignored})


def _handover_request(daemon: Path) -> RecoveryFile | None:
    request = daemon / "handover-request.json"
    return None if path_absent(request) else recovery_file(request)


def _verified_generation(installation: Installation, state: Path, since_ns: int) -> str | None:
    before = installation.startup_fingerprint()
    vouched = installation.startup_state_matches() or unrecorded_change(state, since_ns)
    if not vouched or installation.startup_fingerprint() != before:
        return None
    return before


@dataclass(frozen=True, slots=True)
class Orphan:
    """A pending marker whose owner provably ended, and the handover request beside it, if any."""

    marker: RecoveryFile
    owner: MutationOwner
    evidence: Evidence
    reason: str
    handover: RecoveryFile | None


def _orphan(daemon: Path, observe: Callable[[], Evidence]) -> Orphan | None:
    marker = recovery_file(daemon / MUTATION)
    owner = parse_marker(marker.content)
    if owner is None:
        return None
    evidence = observe()
    reason = owner_ended(owner, marker, evidence)
    return None if reason is None else Orphan(marker, owner, evidence, reason, _handover_request(daemon))


def ended_half_way(state: Path, observe: Callable[[], Evidence]) -> bool:
    """Whether a change left its marker and provably runs no more, whatever else it left."""
    try:
        return _orphan(state / "daemon", observe) is not None
    except (OSError, HeinzelError):
        return False


def work_left(state: Path, observe: Callable[[], Evidence]) -> bool:
    """Whether the process of a change is gone and what it started still changes the tool: nobody else may then."""
    try:
        marker = recovery_file(state / "daemon" / MUTATION)
    except (OSError, HeinzelError):
        return False
    owner = parse_marker(marker.content)
    if owner is None or owner.boot is None:
        return False
    evidence = observe()
    if evidence.current_boot is None or evidence.current_boot.lower() != owner.boot.lower():
        return False
    since = _at_work_since(owner, marker, evidence) if _process_gone(owner, marker, evidence) is not None else None
    return since is not None and not _overdue(since, evidence)


def held_until(state: Path, observe: Callable[[], Evidence], now: datetime) -> datetime | None:
    """Until when a marker holds every change at the latest although nothing is broken; None when that isn't known.

    For a caller that saw the lifecycle lock free. Its process still runs, as the web server does whose update just
    failed, and `SCOPE_RELEASED_AFTER` later the marker counts as left behind. Or its process is gone and uv still
    works, for `WORK_LEFT_FOR` at most.
    """
    try:
        marker = recovery_file(state / "daemon" / MUTATION)
        owner = parse_marker(marker.content)
        if owner is None or owner.boot is None:
            return None
        evidence = observe()
        if evidence.current_boot != owner.boot.lower() or owner_ended(owner, marker, evidence) is not None:
            return None
        since = _at_work_since(owner, marker, evidence) if _process_gone(owner, marker, evidence) is not None else None
    except (OSError, HeinzelError):
        return None
    began, lasts = (marker.modified_ns / 1e9, SCOPE_RELEASED_AFTER) if since is None else (since, WORK_LEFT_FOR)
    until = datetime.fromtimestamp(began, UTC) + lasts
    return until if now < until <= now + lasts else None


def find_orphan(
    state: Path, installation: Installation, observe: Callable[[], Evidence], copy: tuple[Path, ...] = ()
) -> Orphan | None:
    """The marker a standard reinstall may retire: its owner ended and no rollback copy or other change is pending.

    The tool itself is not judged: the reinstall replaces and verifies it. A leftover startup marker lives inside the
    tool folder and is that reinstall's to deal with, as is the `copy` the same dead change left (`left_copy`), where
    the caller says that it retires it as well.
    """
    ignored = (installation.prefix / _STARTUP_PENDING, *copy)
    try:
        found = _orphan(state / "daemon", observe)
        if found is None or not _other_gates_absent(state, installation, ignored):
            return None
    except (OSError, HeinzelError):
        return None
    return found


def needs_reinstall(state: Path, installation: Installation, orphan: Orphan) -> bool:
    """Whether the installed tool cannot vouch for itself, so only a reinstall can retire `orphan`."""
    try:
        return _verified_generation(installation, state, orphan.marker.modified_ns) is None
    except (OSError, HeinzelError):
        return True


def _assess(state: Path, installation: Installation, observe: Callable[[], Evidence]) -> tuple[Orphan, str] | None:
    daemon = state / "daemon"
    try:
        found = _orphan(daemon, observe)
        if found is None or not _other_gates_absent(state, installation):
            return None
        generation = _verified_generation(installation, state, found.marker.modified_ns)
        if generation is None or recovery_file(daemon / MUTATION) != found.marker:
            return None
        handover = found.handover
        if (
            handover is not None
            and handover.modified_ns >= found.marker.modified_ns
            and not MutationHandover(found.owner.token, generation).matches(handover.content)
        ):
            return None
    except (OSError, HeinzelError):
        return None
    return found, generation


def _archive_paths(daemon: Path, marker: RecoveryFile) -> tuple[Path, Path, Path]:
    digest = hashlib.sha256(marker.content + json.dumps(list(marker.identity)).encode()).hexdigest()
    stem = f"abandoned-mutation-{digest}"
    return daemon / f"{stem}.json", daemon / f"{stem}.receipt.json", daemon / f"{stem}.handover-request.json"


def _facts(
    found: Orphan, installation: Installation, generation: str, clock: Callable[[], datetime], archive: Path
) -> "dict[str, JsonValue]":
    return {
        "action": "archive-abandoned-mutation",
        "recovered_at": clock().astimezone(UTC).isoformat(),
        "evidence": found.reason,
        "marker": found.marker.facts(),
        "marker_form": "owner",
        "recorded_pid": found.owner.pid,
        "recorded_boot": found.owner.boot,
        "recorded_group": found.owner.group,
        "current_boot": found.evidence.current_boot,
        "boot_started_ns": found.evidence.boot_started_ns,
        "recovering_pid": os.getpid(),
        "prefix": str(installation.prefix),
        "verified_generation": generation,
        "archive": str(archive),
    }


def _write_receipt(receipt: Path, facts: "dict[str, JsonValue]", status: str) -> None:
    from heinzel.modules.system.daemon._runtime import write_private  # noqa: PLC0415 - shared private writer

    write_private(receipt, json.dumps(facts | {"status": status}, indent=2, sort_keys=True) + "\n")


def _resume_receipt(
    receipt: Path, request_archive: Path, facts: "dict[str, JsonValue]", *, live_request: bool
) -> "dict[str, JsonValue]":
    """Keep the original evidence when the request moved but the marker move was interrupted.

    Raises:
        HeinzelError: If the private receipt does not account for the archived request and current marker.
    """
    msg = "The handover archive does not match the recovery receipt; the mutation marker was kept."
    if live_request or path_absent(receipt):
        if not path_absent(request_archive):
            raise HeinzelError(msg)
        return facts
    try:
        previous: object = json.loads(recovery_file(receipt).content)
    except (ValueError, RecursionError) as exc:
        raise HeinzelError(msg) from exc
    if not isinstance(previous, dict):
        raise HeinzelError(msg)
    recorded = cast("dict[str, JsonValue]", previous)
    retired = recorded.get("retired_handover_request")
    if retired is None and path_absent(request_archive):
        return facts
    archived = recovery_file(request_archive)
    stable_keys = ("marker", "archive", "verified_generation", "action", "prefix")
    if (
        recorded.get("status") != "archiving"
        or any(recorded.get(key) != facts[key] for key in stable_keys)
        or not isinstance(retired, dict)
        or retired.get("archive") != str(request_archive)
        or retired.get("path") != str(request_archive.parent / "handover-request.json")
        or retired.get("sha256") != hashlib.sha256(archived.content).hexdigest()
        or not isinstance(identity := retired.get("identity"), list)
        or identity[:-1] != list(archived.identity[:-1])  # rename can change ctime
    ):
        raise HeinzelError(msg)
    return recorded


def recover_abandoned_mutation(
    state: Path,
    installation: Installation | None,
    observe: Callable[[], Evidence],
    clock: Callable[[], datetime],
    *,
    completed_before: Callable[[int], str | None] | None = None,
) -> Path | None:
    """Archive a pending mutation marker whose owner provably ended; None when it stays (or there is none).

    The caller must hold the daemon lifecycle lock and the tick lock. Host evidence is observed only for a well-formed
    marker. Returns the receipt.

    Raises:
        OSError: If the receipt or the exclusive archive move can't be written durably.
        HeinzelError: If the marker changed immediately before the move, which then doesn't happen.
    """
    daemon = state / "daemon"
    path = daemon / MUTATION
    if installation is None or path_absent(path):
        return None
    assessed = _assess(state, installation, observe)
    if assessed is None:
        return None
    found, generation = assessed
    archive, receipt, request_archive = _archive_paths(daemon, found.marker)
    if not path_absent(archive):
        return None
    facts = _facts(found, installation, generation, clock, archive)
    facts = _resume_receipt(receipt, request_archive, facts, live_request=found.handover is not None)
    retired = None
    if found.handover is not None:
        if found.handover.modified_ns >= found.marker.modified_ns:
            facts["bound_handover_request"] = found.handover.facts()
        elif (
            completed_before is not None
            and installation.startup_state_matches()
            and (previous := completed_before(found.marker.modified_ns)) is not None
            and previous != generation
        ):
            retired = previous
            facts["retired_handover_request"] = found.handover.facts() | {
                "archive": str(request_archive),
                "fingerprint": previous,
            }
    # The receipt exists before the move, so no archived marker is ever without one; it says whether the move landed.
    _write_receipt(receipt, facts, "archiving")
    if (
        _handover_request(daemon) != found.handover
        or not _other_gates_absent(state, installation)
        or _verified_generation(installation, state, found.marker.modified_ns) != generation
    ):
        msg = "The installation or handover request changed before recovering the mutation."
        raise HeinzelError(msg)
    if retired is not None:
        if (
            completed_before is None
            or completed_before(found.marker.modified_ns) != retired
            or not installation.startup_state_matches()
            or installation.startup_fingerprint() != generation
            or not _other_gates_absent(state, installation)
            or recovery_file(path) != found.marker
        ):
            msg = "The completed handover or installation changed during recovery."
            raise HeinzelError(msg)
        # Move the completed request first. An interruption leaves the mutation gate in place.
        rename_exclusive(daemon / "handover-request.json", request_archive, expected_source=found.handover)
    rename_exclusive(path, archive, expected_source=found.marker)
    _write_receipt(receipt, facts, "archived")
    log_event(logger, "daemon.mutation.archived", level=logging.WARNING, reason=found.reason, receipt=receipt.name)
    return receipt


RECOVER, RETIRE = "recover", "retire"
"""How a dead owner's marker is archived once its tool is recorded: alone (an older handover request stays, as at
every recovery), or together with the newer request its own change wrote (as the standard reinstall does)."""
_HEX = re.compile(r"[a-f0-9]{64}")


def _own_request(content: bytes) -> bool:
    """Whether `content` is the exact form of a request a mutation scope writes: bound to its change."""
    try:
        parsed: object = json.loads(content)
    except ValueError:
        return False
    if not isinstance(parsed, dict) or content != (json.dumps(parsed, indent=2) + "\n").encode():
        return False
    value = cast("dict[str, object]", parsed)
    request_id, binding = value.get("request_id"), value.get("mutation_binding")
    return (
        isinstance(request_id, str)
        and _HEX.fullmatch(request_id) is not None
        and isinstance(binding, str)
        and _HEX.fullmatch(binding) is not None
    )


def archive_plan(state: Path, orphan: Orphan) -> str:
    """How `orphan` will be archived once its tool is recorded: `RECOVER` or `RETIRE`, decided before anything is.

    No request, or one older than the marker, leaves the usual recovery. A newer one can only be the dead change's
    own: while a marker exists, every other writer of a request refuses (`request_handover`, the re-arm of a tick),
    and the scope that owns the marker binds its request to itself. It is archived with the marker. Any other newer
    request is not explained, so nothing is recorded.

    Raises:
        HeinzelError: If the marker could not be archived after a proof; then nothing may be recorded.
    """
    archive, _, request_archive = _archive_paths(state / "daemon", orphan.marker)
    if not path_absent(archive) or not path_absent(request_archive):
        msg = "An archive of this exact marker already exists, so it can't be archived again."
        raise HeinzelError(msg)
    request = orphan.handover
    if request is None or request.modified_ns < orphan.marker.modified_ns:
        return RECOVER
    if _own_request(request.content):
        return RETIRE
    msg = (
        "handover-request.json is newer than the marker and is not the request the ended change wrote, so nothing "
        "proves who it belongs to."
    )
    raise HeinzelError(msg)


def retire_orphan(  # noqa: PLR0913 - the change's evidence and who retires it
    state: Path,
    installation: Installation,
    orphan: Orphan,
    observe: Callable[[], Evidence],
    clock: Callable[[], datetime],
    *,
    by: str = "standard-install",
    copy: tuple[Path, ...] = (),
) -> Path:
    """Archive `orphan` after a standard reinstall (or the doctor's proof, `by`) recorded the tool; returns the receipt.

    The caller must hold the daemon lifecycle lock and the tick lock. An older handover request is moved first, so an
    interruption leaves the marker in place and the next reinstall finishes the job.

    Raises:
        OSError: If the receipt or an exclusive archive move can't be written durably.
        HeinzelError: If the tool is not the recorded one, or the marker, request or another gate changed.
    """
    daemon = state / "daemon"
    current = find_orphan(state, installation, observe, copy)
    generation = installation.startup_fingerprint()
    archive, receipt, request_archive = _archive_paths(daemon, orphan.marker)
    if (
        current is None
        or (current.marker, current.handover) != (orphan.marker, orphan.handover)
        or not installation.startup_state_matches()
        or installation.startup_fingerprint() != generation
        or not path_absent(archive)
    ):
        msg = "The installation or the pending marker changed during the reinstall; the marker was kept."
        raise HeinzelError(msg)
    facts = _facts(current, installation, generation, clock, archive) | {"recovered_by": by}
    if current.handover is not None:
        facts["retired_handover_request"] = current.handover.facts() | {"archive": str(request_archive)}
    _write_receipt(receipt, facts, "archiving")
    if current.handover is not None:
        rename_exclusive(daemon / "handover-request.json", request_archive, expected_source=current.handover)
    rename_exclusive(daemon / MUTATION, archive, expected_source=current.marker)
    _write_receipt(receipt, facts, "archived")
    log_event(logger, "daemon.mutation.archived", level=logging.WARNING, reason=current.reason, receipt=receipt.name)
    return receipt
