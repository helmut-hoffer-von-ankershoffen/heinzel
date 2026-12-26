"""Where notices are kept: one JSON file in the state directory, bounded, pruned on every write, private.

`hz ui serve` and the daemon's tick are separate processes that both write here (one records and marks shown, the other
too), so every change holds an exclusive lock and replaces the file at once; a crash never leaves half a file.
Notices name contracts and what failed, so the directory is 0700 and the files 0600.
"""

import contextlib
import fcntl
import hashlib
import json
import logging
import os
import secrets
import stat
from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NoReturn, cast

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, TypeAdapter, ValidationError

from heinzel import CapabilityState, HeinzelError, Notice, ResolveWhen
from heinzel.kernel._logging import get_logger, log_event
from heinzel.services.core._durable_state import StateUnreadableError, keep_damaged, read_text, refused_once, set_aside

_EVENTS = get_logger("system.notify")
MAX_NOTICES = 200
"""The most notices kept; the oldest go first."""
MAX_EXPIRING_KEYS = 1024
"""Bound concurrent deadline-scoped receipts; refuse new ones if the limit is reached."""
MAX_HEALTH_BYTES = 4 * 1024 * 1024
"""Health verification only; larger stores are unavailable to this check, not declared corrupt."""
MAX_AGE = timedelta(days=30)
"""Notices older than this are pruned."""
PRIVATE_DIR = 0o700
PRIVATE_FILE = 0o600
_NOTICES = TypeAdapter(list[Notice])
_NOTICE = TypeAdapter(Notice)
_CONDITION_OPERATION = "system.notify:condition_v1"


def _stored_notice(notice: Notice) -> Notice:
    """Keep new check conditions inside a condition understood by older strict stores."""
    condition = notice.resolve_when
    if condition is None or (condition.checks_up is None and condition.plugins_installed is None):
        return notice
    payload = condition.model_dump_json(exclude_none=True)
    envelope = ResolveWhen(capability=CapabilityState(operation=_CONDITION_OPERATION, field="payload", equals=payload))
    return notice.model_copy(update={"resolve_when": envelope})


def _loaded_notice(notice: Notice) -> Notice:
    condition = notice.resolve_when
    if (
        condition is None
        or (capability := condition.capability) is None
        or capability.operation != _CONDITION_OPERATION
        or capability.field != "payload"
    ):
        return notice
    if (
        condition.installed_version_at_least is not None
        or condition.plugins_installed is not None
        or condition.checks_up is not None
    ):
        return notice
    if not isinstance(capability.equals, str):
        return notice
    try:
        decoded = ResolveWhen.model_validate_json(capability.equals)
    except (ValidationError, ValueError):
        return notice
    if decoded.checks_up is None and decoded.plugins_installed is None:
        return notice
    return notice.model_copy(update={"resolve_when": decoded})


INTEGRITY_UNAVAILABLE = "Durable notification history cannot be verified; preserve the store and its replay evidence."


def _empty_notices() -> list[Notice]:
    return []


class _State(BaseModel):
    model_config = ConfigDict(extra="forbid")
    notices: list[Notice] = Field(default_factory=_empty_notices)
    durable_keys: set[str] = Field(default_factory=set)
    expiring_keys: dict[str, AwareDatetime] = Field(default_factory=dict)
    expiring_watermark: AwareDatetime | None = None
    foreign: list[Any] = Field(default_factory=list, exclude=True)
    """Notices of a kind this build does not know, kept as they are and written back, never used."""
    extras: dict[str, Any] = Field(default_factory=dict, exclude=True)
    """Fields beside the list that a newer hz added, written back as they are."""


CLOCK_SKEW = timedelta(minutes=15)
"""How far ahead of the clock the mark of expired notices may be: a correction of the clock by a few minutes must
not replay a reminder (a test pins six), a clock that was an hour or a day ahead must not silence them."""


KEY_GRACE = timedelta(days=1)
"""How long the key of an expired reminder is kept: longer than any clock that was ahead for a moment."""


def _advance_expiry(state: _State, now: datetime) -> datetime:
    instant = now.astimezone(UTC)
    mark = state.expiring_watermark
    if mark is not None and mark - instant > CLOCK_SKEW:
        # The clock was ahead once (set by hand, or before the network time came): every reminder up to that time
        # would count as expired. Back to now; the keys, kept for a day beyond their expiry, prevent a second reminder.
        log_event(_EVENTS, "notify.store.clock_back", level=logging.WARNING, ahead=str(mark - instant))
        mark = instant
    watermark = max(instant, mark or instant)
    state.expiring_watermark = watermark
    # A key outlives its reminder by KEY_GRACE: a clock that was ahead and is right again does not tell it twice.
    state.expiring_keys = {key: expiry for key, expiry in state.expiring_keys.items() if expiry > watermark - KEY_GRACE}
    for index, notice in enumerate(state.notices):
        if notice.expires is not None and notice.expires <= watermark and notice.delivered_by is None:
            state.notices[index] = notice.model_copy(update={"popup": False, "held": "expired"})
    return watermark


def _judged(rows: list[Any], foreign: list[Any]) -> list[Notice]:
    """The notices this build knows; an entry of another kind goes to `foreign`, whole."""
    known: list[Notice] = []
    for row in rows:
        try:
            known.append(_NOTICE.validate_python(row))
        except ValidationError:
            foreign.append(row)
    return known


class FormatError(OSError):
    """The notification list was written in a newer format: it is left as it is and changes are refused."""


def _decode_state(text: str | bytes, *, strict: bool, expiring: bool = False) -> _State:
    """Validate serialized state; durable records must explicitly retain both fields.

    Raises:
        ValueError: If the state or durable evidence cannot be verified.
        FormatError: If a newer hz wrote it (a higher `version`).
    """
    value: object = json.loads(text)
    foreign: list[Any] = []
    if isinstance(value, list):
        if strict:
            msg = "a plain notification list holds no replay keys"
            raise ValueError(msg)
        known = _judged(cast("list[object]", value), foreign)
        return _State(notices=[_loaded_notice(notice) for notice in known], foreign=foreign)
    extras: dict[str, Any] = {}
    if isinstance(value, dict):
        table = cast("dict[str, Any]", value)
        version = table.get("version")
        if isinstance(version, int) and not isinstance(version, bool) and version > 1:
            msg = "the notification list is in a newer format"
            raise FormatError(msg)
        extras = {key: item for key, item in table.items() if key not in _State.model_fields}
        value = own = {key: item for key, item in table.items() if key in _State.model_fields}
        if isinstance(own.get("notices"), list):
            own["notices"] = _judged(own["notices"], foreign)
    state = _State.model_validate(value)
    if strict and not {"notices", "durable_keys"} <= state.model_fields_set:
        msg = "durable notification state lacks explicit notices or replay keys"
        raise ValueError(msg)
    if expiring and (
        not {"expiring_keys", "expiring_watermark"} <= state.model_fields_set
        or state.expiring_watermark is None
        or len(state.expiring_keys) > MAX_EXPIRING_KEYS
    ):
        msg = "expiring notification state lacks replay evidence"
        raise ValueError(msg)
    state.notices = [_loaded_notice(notice) for notice in state.notices]
    state.foreign, state.extras = foreign, extras
    return state


def _safe_health_parent(info: os.stat_result) -> bool:
    sticky_root = info.st_uid == 0 and bool(info.st_mode & stat.S_ISVTX)
    return stat.S_ISDIR(info.st_mode) and info.st_uid in {0, os.getuid()} and (not info.st_mode & 0o022 or sticky_root)


def _health_directory(path: Path) -> int | None:
    """Open a physical private store through safe directory descriptors; never create it.

    Raises:
        OSError: If an existing path is linked, unsafe or inaccessible.
    """
    if not path.is_absolute() or ".." in path.parts:
        raise OSError
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_NONBLOCK
    directory = os.open(path.anchor, flags)
    try:
        for part in path.parts[1:]:
            if not _safe_health_parent(os.fstat(directory)):
                raise OSError
            try:
                child = os.open(part, flags, dir_fd=directory)
            except FileNotFoundError:
                return None
            os.close(directory)
            directory = child
        info = os.fstat(directory)
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise OSError
        return os.dup(directory)
    finally:
        os.close(directory)


def _health_file(directory: int, name: str) -> int:
    """Open and verify one private regular file without following links or blocking on special files.

    Raises:
        OSError: If the file is missing, linked, unsafe or inaccessible.
    """
    descriptor = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    try:
        info = os.fstat(descriptor)
    except BaseException:
        os.close(descriptor)
        raise
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077 or info.st_nlink != 1:
        os.close(descriptor)
        raise OSError
    return descriptor


def _has_health_marker(directory: int, name: str) -> bool:
    try:
        descriptor = _health_file(directory, name)
    except FileNotFoundError:
        return False
    os.close(descriptor)
    return True


def _health_contents(directory: int) -> bytes | None:
    """Read only the already verified descriptor; an oversized store remains unverified.

    Raises:
        OSError: If the file is missing, linked, unsafe or inaccessible.
    """
    descriptor = _health_file(directory, "notices.json")
    with os.fdopen(descriptor, "rb") as source:
        if os.fstat(source.fileno()).st_size > MAX_HEALTH_BYTES:
            return None
        data = source.read(MAX_HEALTH_BYTES + 1)
    return data if len(data) <= MAX_HEALTH_BYTES else None


class UnreadableError(OSError):
    """The notice list can't be read now: it is left as it is, and a new notice waits in memory for the next change."""


class Store:
    """The notices on this machine, oldest first, and when a head last said it shows them."""

    def __init__(self, directory: Path) -> None:
        """Keep notices in `directory` (created 0700 on the first write)."""
        self.directory = directory
        self.path = directory / "notices.json"
        self._viewer = directory / "viewer.json"
        self._lock = directory / "notices.lock"
        self.native_path = directory / "native.json"
        self._looked = directory / "looked.json"
        self._found = directory / "found.json"
        self._durable = directory / "durable-notices"
        self._expiring = directory / "expiring-notices"

    def _read_state(self, *, strict: bool = False, for_change: bool = True, refuse: bool = False) -> _State:
        expiring = self._expiring.exists()
        strict = strict or expiring
        if expiring and not self._durable.exists():
            msg = "Expiring notification history lost its durable marker"
            raise OSError(msg)
        try:
            text = read_text(self.path, "The notice list")
        except StateUnreadableError as refused:  # not read: nothing is judged, set aside or written over
            if for_change or refuse:
                raise UnreadableError(str(refused)) from refused
            return _State()
        try:
            if text is None:
                raise FileNotFoundError
            return _decode_state(text, strict=strict, expiring=expiring)
        except FormatError as newer:  # written by a newer hz: left alone, nothing set aside, changes refused
            if for_change or refuse:
                raise UnreadableError(str(newer)) from newer
            return _State()
        except (OSError, ValueError) as exc:
            return self._damaged_state(strict, exc, for_change=for_change, text=text)

    def _damaged_state(
        self, strict: bool, exc: Exception, *, for_change: bool = False, text: str | None = None
    ) -> _State:
        """What a store that can't be decoded counts as; a change never stops for damage, a read of a durable one does.

        A file that is read but does not fit (half a file, no replay keys) is set aside whole as
        `notices.json.damaged-DATE` and a change starts a new one: notices go on, and only the replay keys of the
        lost file are gone, so a durable notice may be told once more. A file that can't be read now refuses the change.

        Raises:
            OSError: If the file is unreadable now or closed to you (a change), or a durable store is damaged (a read).
        """
        # Content that was read completely and can't be parsed is damage; a failed read never gets here.
        if for_change and not isinstance(exc, FileNotFoundError) and set_aside(self.path, "The notice list") is None:
            keep_damaged(self.path, "The notice list")
        if for_change and (not strict or isinstance(exc, ValueError | FileNotFoundError)):
            recovered = _State()
            if text is not None and isinstance(
                exc, ValueError
            ):  # the notices that still fit are kept, their keys are not
                with contextlib.suppress(ValueError, FormatError):
                    recovered = _decode_state(text, strict=False)
            if self._expiring.exists():
                recovered.expiring_watermark = datetime.now(UTC)
            return recovered
        if strict:
            msg = (
                "The durable notification store is unavailable or lost replay keys; restore it before recording notices"
            )
            raise OSError(msg) from exc
        if not isinstance(exc, FileNotFoundError):
            log_event(
                _EVENTS,
                "notify.store.read_failed",
                level=logging.WARNING,
                path=str(self.path),
                error=str(exc),
            )
        return _State()

    def integrity_problem(self) -> str | None:
        """Verify bounded durable evidence without writes, locks, linked paths or notice disclosure."""
        try:
            directory = _health_directory(self.directory)
            if directory is None:
                return None
            try:
                durable = _has_health_marker(directory, "durable-notices")
                expiring = _has_health_marker(directory, "expiring-notices")
                if expiring and not durable:
                    return INTEGRITY_UNAVAILABLE
                try:
                    data = _health_contents(directory)
                except FileNotFoundError:
                    return INTEGRITY_UNAVAILABLE if durable or expiring else None
                if data is None:
                    return (
                        "Durable notification history exceeds the health-check read limit; verification is unavailable."
                    )
                _decode_state(data, strict=durable or expiring, expiring=expiring)
            finally:
                os.close(directory)
        except (OSError, ValueError, RecursionError):
            return INTEGRITY_UNAVAILABLE
        return None

    def read(self) -> list[Notice]:
        """Every notice kept, oldest first; a missing or damaged file is no notices (and is logged)."""
        return self._read_state(for_change=False).notices

    def read_listed(self) -> list[Notice]:
        """Every notice kept, oldest first, like `read`; a list that can't be read now is no empty list.

        Raises:
            HeinzelError: If the file is closed to you, can't be read now or comes from a newer hz.
        """
        try:
            return self._read_state(for_change=False, refuse=True).notices
        except UnreadableError as refused:  # the page keeps what it showed and says so
            raise HeinzelError(str(refused)) from refused

    def _write_state(self, now: datetime, state: _State, *, durable: bool = False) -> None:
        state.notices = [notice for notice in state.notices if now - notice.at <= MAX_AGE][-MAX_NOTICES:]
        stored = state.model_copy(update={"notices": [_stored_notice(notice) for notice in state.notices]})
        payload = (
            stored.model_dump_json(
                indent=1,
                exclude=None
                if self._expiring.exists() or state.expiring_watermark is not None
                else {"expiring_keys", "expiring_watermark"},
            )
            if durable or self._durable.exists() or state.durable_keys
            else _NOTICES.dump_json(stored.notices, indent=1).decode()
        )
        if state.foreign or state.extras:  # what a newer hz wrote and this build doesn't know goes back as it was
            saved: object = json.loads(payload)
            if isinstance(saved, list):
                saved = [*cast("list[object]", saved), *state.foreign]
            else:
                table = cast("dict[str, Any]", saved)
                saved = {**table, "notices": [*table.get("notices", []), *state.foreign], **state.extras}
            payload = json.dumps(saved, indent=1)
        _write_private(self.path, payload + "\n")

    def change[T](self, now: datetime, change: Callable[[list[Notice]], T]) -> T:
        """Apply a display-state change under the lock, preserving durable keys.

        Raises:
            OSError: If the store cannot be safely read or written.
        """
        with self._locked():
            state = self._read_state(strict=self._durable.exists())
            result = change(state.notices)
            self._write_state(now, state)
        return result

    def withdraw(self, now: datetime, key: str) -> bool:
        """Suppress the notices with `key` that nothing showed yet; False, and nothing is written, if there is none.

        Raises:
            OSError: If the store cannot be safely read or written.
        """
        with self._locked():
            state = self._read_state(strict=self._durable.exists())
            pending = [
                index
                for index, notice in enumerate(state.notices)
                if notice.key == key and notice.delivered_by is None and (notice.popup or notice.held != "withdrawn")
            ]
            for index in pending:
                state.notices[index] = state.notices[index].model_copy(update={"popup": False, "held": "withdrawn"})
            # Reading sets a damaged list aside: what was still good in it is written back.
            rescued = not self.path.exists() and (state.notices or self._durable.exists())
            if pending or rescued:
                self._write_state(now, state)
        return bool(pending)

    def change_once(
        self, now: datetime, key: str, change: Callable[[list[Notice]], None], *, expires: datetime | None = None
    ) -> bool:
        """Commit the notice and its owner-scoped key together, or recognize a previous commit.

        Returns:
            False while the list can't be read: the notice is not told and nothing is kept in memory, so the sender
            keeps it as "not sent" and sends it again; it never goes out late by chance.

        Raises:
            OSError: If the store cannot be safely read or written.
        """
        with self._locked():
            try:
                state = self._read_state(strict=self._durable.exists())
            except UnreadableError as refused:  # the unread file is never written over
                refused_once(StateUnreadableError(str(refused)), self.path)
                return False
            if not self._durable.exists():
                # Persist the key-bearing shape first, so a crash cannot leave a marker beside a plain list.
                self._write_state(now, state, durable=True)
                _write_private(self._durable, "1\n")
            if expires is not None and not self._expiring.exists():
                state.expiring_watermark = now.astimezone(UTC)
                self._write_state(now, state, durable=True)
                _write_private(self._expiring, "1\n")
            self._record_once(state, now, hashlib.sha256(key.encode()).hexdigest(), change, expires)
            self._write_state(now, state)
        return True

    def _record_once(
        self,
        state: _State,
        now: datetime,
        digest: str,
        change: Callable[[list[Notice]], None],
        expires: datetime | None,
    ) -> None:
        """Put one notice and its key into `state`, unless it is told already.

        Raises:
            OSError: If too many expiring receipts are outstanding.
        """
        if expires is not None:
            watermark = _advance_expiry(state, now)
            if expires <= watermark:
                return
        if digest in state.durable_keys or digest in state.expiring_keys:
            return
        if expires is not None and len(state.expiring_keys) >= MAX_EXPIRING_KEYS:
            msg = "Too many outstanding expiring notification receipts"
            raise OSError(msg)
        change(state.notices)
        if expires is None:
            state.durable_keys.add(digest)
        else:
            state.expiring_keys[digest] = expires

    def forget_once(self, now: datetime, key: str) -> bool:
        """Remove a replay key after its authoritative outbox has recorded completion.

        The notice itself stays in the bounded display history. A failed forget only leaves a harmless stale key;
        a later outbox sweep can retry it.

        Raises:
            OSError: If a versioned durable store is damaged or its replay keys are unavailable.
        """
        return self.forget_completed(now, {key})

    def forget_completed(self, now: datetime, keys: set[str]) -> bool:
        """Remove completed replay keys in one durable write; leave all notices intact."""
        if not keys:
            return True
        digests = {hashlib.sha256(key.encode()).hexdigest() for key in keys}
        with self._locked():
            state = self._read_state(strict=self._durable.exists())
            if state.durable_keys.isdisjoint(digests) and state.expiring_keys.keys().isdisjoint(digests):
                return True
            state.durable_keys.difference_update(digests)
            for digest in digests:
                state.expiring_keys.pop(digest, None)
            self._write_state(now, state)
        return True

    def has_once(self, key: str) -> bool:
        """Check the durable replay set and retained notices under the notification lock.

        Raises:
            OSError: If the marker exists without state or the private store is damaged.
        """
        digest = hashlib.sha256(key.encode()).hexdigest()
        with self._locked():
            if not self.path.exists():
                if self._durable.exists():
                    msg = "The durable notification receipt marker has no notification state"
                    raise OSError(msg)
                return False
            state = self._read_state(strict=True, for_change=False)
            return (
                digest in state.durable_keys
                or digest in state.expiring_keys
                or any(notice.key == key for notice in state.notices)
            )

    def watched(self, now: datetime) -> None:
        """Remember that a head shows notices now."""
        try:
            _write_private(self._viewer, json.dumps({"at": now.isoformat()}) + "\n")
        except OSError:
            log_event(
                _EVENTS,
                "notify.store.write_failed",
                level=logging.WARNING,
                exc_info=True,
                marker="viewer",
                path=str(self._viewer),
            )

    def watched_at(self) -> datetime | None:
        """When a head last said it shows notices; None if never or unreadable."""
        try:
            value = json.loads(self._viewer.read_text(encoding="utf-8")).get("at")
            return datetime.fromisoformat(value) if isinstance(value, str) else None
        except (OSError, ValueError, AttributeError):
            return None

    def looked(self, now: datetime) -> None:
        """Remember when the daemon last looked for doctor's findings."""
        try:
            _write_private(self._looked, json.dumps({"at": now.isoformat()}) + "\n")
        except OSError:
            log_event(
                _EVENTS,
                "notify.store.write_failed",
                level=logging.WARNING,
                exc_info=True,
                marker="looked",
                path=str(self._looked),
            )

    def looked_at(self) -> datetime | None:
        """When the daemon last looked for doctor's findings; None if never or unreadable."""
        try:
            value = json.loads(self._looked.read_text(encoding="utf-8")).get("at")
            return datetime.fromisoformat(value) if isinstance(value, str) else None
        except (OSError, ValueError, AttributeError):
            return None

    def stood(self, now: datetime, problems: Sequence[str], least: timedelta) -> set[str]:
        """Those of `problems`, all that doctor finds now, that a look at least `least` ago found too.

        Each look may be a process of its own, so what they found is kept in a file. While it can't be written
        everything counts: better a notice too early than none.
        """
        before = self._found_before()
        since = {name: at if (at := before.get(name)) is not None and at <= now else now for name in problems}
        try:
            _write_private(self._found, json.dumps({name: at.isoformat() for name, at in since.items()}) + "\n")
        except OSError:
            log_event(
                _EVENTS,
                "notify.store.write_failed",
                level=logging.WARNING,
                exc_info=True,
                marker="found",
                path=str(self._found),
            )
            return set(problems)
        return {name for name, at in since.items() if now - at >= least}

    def first_seen(self) -> bool:
        """Whether the last look found something for the first time."""
        looked = self.looked_at()
        return looked is not None and any(at >= looked for at in self._found_before().values())

    def _found_before(self) -> dict[str, datetime]:
        try:
            kept = json.loads(self._found.read_text(encoding="utf-8"))
            return {str(name): datetime.fromisoformat(at) for name, at in kept.items()}
        except (OSError, ValueError, AttributeError, TypeError):
            return {}

    def native_result(self, now: datetime, problem: str | None) -> None:
        """Remember how the last native pop-up went: None when it was shown, else why not."""
        try:
            _write_private(self.native_path, json.dumps({"at": now.isoformat(), "problem": problem}) + "\n")
        except OSError:
            log_event(
                _EVENTS,
                "notify.store.write_failed",
                level=logging.WARNING,
                exc_info=True,
                marker="native",
                path=str(self.native_path),
            )

    def native_problem(self) -> str | None:
        """Why the last native pop-up failed; None if it was shown or none was tried."""
        try:
            problem = json.loads(self.native_path.read_text(encoding="utf-8")).get("problem")
        except (OSError, ValueError, AttributeError):
            return None
        return problem if isinstance(problem, str) else None

    def native_refused_at(self) -> datetime | None:
        """When the last native pop-up was refused; None if it was shown, none was tried or the time is unreadable.

        A notifier that only took too long, as on a very busy computer, refused nothing.
        """
        if (problem := self.native_problem()) is None or "timed out" in problem:
            return None
        with contextlib.suppress(OSError, ValueError, AttributeError, TypeError):
            at = datetime.fromisoformat(json.loads(self.native_path.read_text(encoding="utf-8")).get("at"))
            return at if at.tzinfo is not None else None
        return None

    @contextmanager
    def _locked(self) -> Generator[None]:
        _private_dir(self.directory)
        descriptor = os.open(self._lock, os.O_WRONLY | os.O_CREAT | os.O_APPEND, PRIVATE_FILE)
        with os.fdopen(descriptor, "a") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)  # a write takes milliseconds; waiting is right
            try:
                yield
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)


def _private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True, mode=PRIVATE_DIR)
    path.chmod(PRIVATE_DIR)


def _write_private(path: Path, text: str) -> None:
    """Write `text` to a 0600 temporary file, flush it to disk and rename it over `path`."""
    _private_dir(path.parent)
    partial = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}")  # threads of one process too
    descriptor = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, PRIVATE_FILE)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(text)
        handle.flush()
        os.fsync(handle.fileno())
    partial.replace(path)
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def integrity_fix(_problem: str) -> str:
    """What to do about a store whose integrity check failed: never delete its marker or rebuild replay keys.

    The fix is the same for every problem; the argument stays because a running 0.9.66 process passes it.
    """
    return (
        "Preserve the store for recovery review; "
        "use a coherent trusted backup if replay evidence is damaged. "
        "Do not delete its marker or rebuild replay keys."
    )


def recover(*_arguments: object, **_options: object) -> NoReturn:
    """The removed recovery of a notice list from before durable notices (ADR 0180); it only refuses.

    A running 0.9.66 process imports this name with `Store` when it finishes its in-place update, so the name stays
    until updates no longer start from such a release (`tests/unit/cross_version_imports_test.py`).

    Raises:
        HeinzelError: Always.
    """
    msg = "This recovery was removed. Update hz, then run `hz system notify resolve` for notices that no longer apply."
    raise HeinzelError(msg)
