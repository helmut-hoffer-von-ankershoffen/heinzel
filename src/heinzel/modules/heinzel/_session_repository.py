"""Private per-principal session namespaces and the durable creation reservation catalog."""

__lazy_modules__ = [
    "heinzel.modules.heinzel._left_writer",
    "heinzel.modules.heinzel._news_parts",
]

import hashlib
import os
import secrets
import stat
from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import UTC, datetime
from functools import partial
from typing import Literal

from pydantic import JsonValue, TypeAdapter

from heinzel import (
    CurrentUser,
    HeinzelError,
    SessionEvent,
    SessionHead,
    SessionProjector,
    SessionRead,
    SessionStore,
    SessionWriter,
)
from heinzel.kernel import Authentication
from heinzel.modules.heinzel._left_writer import LeftWriter
from heinzel.modules.heinzel._news_parts import QUIET_STORES, tell_gone, tell_record
from heinzel.modules.heinzel._session_models import Digest, RequestId, SessionId

_SESSION = TypeAdapter(SessionId)
_PRIVATE_DIRECTORY_MODE = 0o700
_REQUEST = TypeAdapter(RequestId)
_DIGEST = TypeAdapter(Digest)
_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"

_DELETING = "creation.deleting"
_DELETED = "creation.deleted"
"""Catalog records of a deletion (ADR 0148); every catalog reader skips them."""
# Per-Heinzel folders, removed in this order; the main journal goes last so a partial deletion is never a live turn.
# `channel-processing` is only left from releases that had channel delivery.
SESSION_NAMESPACES = ("channel-processing", "control", "main")


def _identifier(now: datetime) -> str:
    # ULID is a 48-bit UTC millisecond timestamp followed by 80 cryptographically random bits.
    value = (int(now.timestamp() * 1000) << 80) | secrets.randbits(80)
    return "hz-" + "".join(_ALPHABET[(value >> (5 * shift)) & 31] for shift in reversed(range(26)))


def _sessions_of(events: list[SessionEvent], kinds: set[str]) -> set[str]:
    """The session ids named by catalog records of these kinds."""
    return {str(event.data.get("session_id")) for event in events if event.kind in kinds}


def _verified(read: SessionRead) -> SessionRead:
    if read.problem:
        msg = "This session's authoritative journal needs repair before it can be read or changed"
        raise HeinzelError(msg)
    return read


class PersonalSessionRepository:
    """One authenticated owner's separate main, control and creation stores; never rooted in project settings."""

    def __init__(self, current: CurrentUser, *, clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        """Resolve identity for every call, so a cached service cannot retain another request's owner."""
        self.current = current
        self.clock = clock

    @property
    def principal_id(self) -> str:
        """The trusted active principal; unauthenticated calls never fall back to installation ownership."""
        return self.current.principal().id

    @property
    def search_storage_id(self) -> str:
        """Distinguish independent private owner roots in process-local search caches."""
        return str(self.current.directory.parent.absolute())

    @property
    def authentication(self) -> Authentication:
        """Read the actual trusted call context, without recording credentials or audience."""
        return self.current.context().authentication

    def _store(self, namespace: str) -> SessionStore:
        root = self.current.directory.parent / "heinzel-sessions" / self.principal_id / namespace
        return self._told(SessionStore(root, clock=self.clock), namespace)

    def _told(self, store: SessionStore, namespace: str) -> SessionStore:
        """Have every record of this store told to the windows (`_heinzel_news`); what only counts is not."""
        if namespace not in QUIET_STORES:
            store.told = partial(tell_record, self.current.directory.parent)
        return store

    def owner_store(self, namespace: str, project: SessionProjector, version: str) -> SessionStore:
        """A store of this owner that belongs to no one Heinzel, with a running projection of its own."""
        root = self._store(namespace).root
        store = SessionStore(root, clock=self.clock, project=project, projection_version=version)
        return self._told(store, namespace)

    def _catalog(self) -> SessionRead:
        try:
            return _verified(self._store("catalog").read("creations"))
        except FileNotFoundError:
            return SessionRead()

    def _owned(self, session_id: str) -> None:
        _SESSION.validate_python(session_id)
        if session_id not in self.reserved_session_ids():
            msg = "No such personal Heinzel for the authenticated owner"
            raise HeinzelError(msg)

    def was_deleted(self, session_id: str) -> bool:
        """Whether this id is one that was deleted for good here, or is being deleted."""
        return self._gone(session_id)

    def _gone(self, session_id: str) -> bool:
        return session_id in _sessions_of(self._catalog().events, {_DELETING, _DELETED})

    def _still_owned(self, session_id: str) -> None:
        """Re-check after a shared ledger lock is won, so no record lands after a deletion started (ADR 0148).

        Raises:
            HeinzelError: If the session was deleted while this writer waited.
        """
        if self._gone(session_id):
            msg = "No such personal Heinzel for the authenticated owner"
            raise HeinzelError(msg)

    def unsettled_target_intents(self, session_id: str) -> int:
        """How many document appends this Heinzel started without a recorded outcome, across every target fence."""
        store = self._store("draft-targets")
        try:
            targets = [head.session for head in store.heads()]
        except FileNotFoundError:
            return 0
        count = 0
        for target in targets:
            events = _verified(store.read(target)).events
            settled = {
                event.key for event in events if event.kind in {"draft.target-settled", "draft.target-set-aside"}
            }
            count += sum(
                1
                for event in events
                if event.kind == "draft.target-intent"
                and event.data.get("session") == session_id
                and event.key not in settled
            )
        return count

    @contextmanager
    def _writer(self, namespace: str, session_id: str, *, wait: bool) -> Generator[SessionWriter]:
        """Open an owned session writer; one that waited past a deletion removes what it recreated and refuses.

        Yields:
            The active writer of a session that is still owned.

        Raises:
            HeinzelError: If the session is not owned, or was deleted while this writer waited.
        """
        self._owned(session_id)
        with self._store(namespace).writer(session_id, wait=wait) as writer:
            if self._gone(session_id):
                writer.remove()
                msg = "No such personal Heinzel for the authenticated owner"
                raise HeinzelError(msg)
            yield writer

    def deletion_state(self, session_id: str) -> Literal["live", "deleting", "deleted"]:
        """Where a reserved session stands in deletion (ADR 0148).

        Raises:
            HeinzelError: If the session was never reserved by this owner.
        """
        _SESSION.validate_python(session_id)
        events = self._catalog().events
        mine = [event for event in events if event.data.get("session_id") == session_id]
        if not any(event.kind == "creation.reserved" for event in mine):
            msg = "No such personal Heinzel for the authenticated owner"
            raise HeinzelError(msg)
        kinds = {event.kind for event in mine}
        return "deleted" if _DELETED in kinds else "deleting" if _DELETING in kinds else "live"

    def deleted_at(self, session_id: str) -> datetime | None:
        """When this owner's session was deleted for good, from its tombstone."""
        return self._marked_at(session_id, _DELETED)

    def deleting_since(self, session_id: str) -> datetime | None:
        """When the deletion of this owner's session began, from its mark."""
        return self._marked_at(session_id, _DELETING)

    def _marked_at(self, session_id: str, kind: str) -> datetime | None:
        events = self._catalog().events
        return next((e.ts for e in events if e.kind == kind and e.data.get("session_id") == session_id), None)

    def pending_deletions(self) -> tuple[str, ...]:
        """Sessions whose deletion started and has not finished, oldest first."""
        events = self._catalog().events
        done = _sessions_of(events, {_DELETED})
        return tuple(
            dict.fromkeys(
                _SESSION.validate_python(event.data.get("session_id"))
                for event in events
                if event.kind == _DELETING and event.data.get("session_id") not in done
            )
        )

    def mark_deleting(self, session_id: str) -> None:
        """Record the intent to delete before anything is removed; from now on the session is refused everywhere.

        The caller holds this session's main and control writers.
        """
        self._owned(session_id)
        catalog = self._store("catalog")
        data: dict[str, JsonValue] = {"session_id": session_id}
        with catalog.writer("creations", wait=True) as writer:
            writer.append(_DELETING, key=f"delete:{session_id}", data=data)
        tell_gone(self.current.directory.parent, session_id)

    def remove_session_store(self, namespace: str, session_id: str) -> None:
        """Remove one per-Heinzel folder of a session marked for deletion; an absent folder is already done.

        Raises:
            HeinzelError: If the session is not being deleted or the namespace is not a per-Heinzel one.
        """
        if namespace not in SESSION_NAMESPACES or self.deletion_state(session_id) == "live":
            msg = "Only a Heinzel marked for deletion can lose its stores"
            raise HeinzelError(msg)
        with self._store(namespace).writer(session_id, wait=True) as writer:
            writer.remove()

    def mark_deleted(self, session_id: str) -> None:
        """Record the content-free tombstone once every per-Heinzel store is gone.

        Raises:
            HeinzelError: If the deletion was never started.
        """
        if self.deletion_state(session_id) == "live":
            msg = "Only a Heinzel marked for deletion can be recorded as deleted"
            raise HeinzelError(msg)
        catalog = self._store("catalog")
        with catalog.writer("creations", wait=True) as writer:
            writer.append(_DELETED, key=f"deleted:{session_id}", data={"session_id": session_id})
        tell_gone(self.current.directory.parent, session_id)

    def reserve(self, request_id: str, payload_hash: str) -> str:
        """Reserve a stable identity before initialization; replay repairs an interrupted creation.

        Raises:
            HeinzelError: If the same request names a different payload or the catalog is damaged.
        """
        _REQUEST.validate_python(request_id)
        _DIGEST.validate_python(payload_hash)
        catalog = self._store("catalog")
        with catalog.writer("creations", wait=True) as writer:
            records = _verified(catalog.read("creations")).events
            prior = next((event for event in records if event.key == request_id), None)
            if prior is not None:
                if prior.kind != "creation.reserved" or prior.data.get("payload_hash") != payload_hash:
                    msg = "This creation request already identifies different Heinzel details"
                    raise HeinzelError(msg)
                session_id = _SESSION.validate_python(prior.data["session_id"])
                if session_id in _sessions_of(records, {_DELETING, _DELETED}):
                    msg = "This creation request made a Heinzel that was deleted; use a new request to create one"
                    raise HeinzelError(msg)
                return session_id
            session_id = _identifier(self.clock())
            writer.append(
                "creation.reserved", key=request_id, data={"session_id": session_id, "payload_hash": payload_hash}
            )
            return session_id

    def take_in(self, session_id: str, request_id: str) -> None:
        """Let a Heinzel that another workspace made belong to this owner, by the id it has; again changes nothing.

        Raises:
            HeinzelError: If the id is none, it was deleted for good here, or the catalog is damaged.
        """
        _SESSION.validate_python(session_id)
        _REQUEST.validate_python(request_id)
        catalog = self._store("catalog")
        with catalog.writer("creations", wait=True) as writer:
            try:
                events = _verified(catalog.read("creations")).events
            except FileNotFoundError:
                events = []
            if session_id in _sessions_of(events, {_DELETING, _DELETED}):
                msg = "This Heinzel was deleted for good here, so it can't come back"
                raise HeinzelError(msg)
            if not any(e.kind == "creation.reserved" and e.data.get("session_id") == session_id for e in events):
                digest = hashlib.sha256(request_id.encode()).hexdigest()
                data: dict[str, JsonValue] = {"session_id": session_id, "payload_hash": digest}
                writer.append("creation.reserved", key=request_id, data=data)

    def reserved(self, request_id: str) -> str | None:
        """The session this creation request has reserved, without reserving one."""
        for event in self._catalog().events:
            if event.kind == "creation.reserved" and event.key == request_id:
                return _SESSION.validate_python(event.data.get("session_id"))
        return None

    def reserved_session_ids(self) -> tuple[str, ...]:
        """List every owner-reserved session, including incomplete creations, but none deleted or being deleted.

        Raises:
            HeinzelError: If the owner catalog is damaged or contains invalid identities.
        """
        events = self._catalog().events
        gone = _sessions_of(events, {_DELETING, _DELETED})
        return tuple(
            dict.fromkeys(
                _SESSION.validate_python(event.data.get("session_id"))
                for event in events
                if event.kind == "creation.reserved" and event.data.get("session_id") not in gone
            )
        )

    def verify_reserved_session_stores(self, sessions: tuple[str, ...]) -> None:
        """Compare physical owner stores with reservations without relying on a derived index.

        Raises:
            HeinzelError: If owned journals are missing, unsafe or absent from the owner catalog.
        """
        expected = set(sessions)
        events = self._catalog().events
        # A deletion in progress may still have folders, under their names or renamed hidden (ADR 0148).
        tolerated = _sessions_of(events, {_DELETING, _DELETED}) - expected
        base = os.open(self.current.directory.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            try:
                all_owners = os.open("heinzel-sessions", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=base)
                try:
                    owner = os.open(self.principal_id, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=all_owners)
                    try:
                        if os.fstat(all_owners).st_uid != os.getuid() or os.fstat(owner).st_uid != os.getuid():
                            msg = "The owner session stores need repair"
                            raise HeinzelError(msg)
                        for namespace in ("main", "control"):
                            self._verify_reserved_namespace(owner, namespace, expected, tolerated)
                    finally:
                        os.close(owner)
                finally:
                    os.close(all_owners)
            except FileNotFoundError:
                if expected:
                    msg = "The owner session stores need repair"
                    raise HeinzelError(msg) from None
        finally:
            os.close(base)

    @staticmethod
    def _verify_reserved_namespace(owner: int, namespace: str, expected: set[str], tolerated: set[str]) -> None:
        try:
            with PersonalSessionRepository._private_store(owner, namespace) as root:
                found: set[str] = set()
                with os.scandir(root) as entries:
                    for entry in entries:
                        if entry.name.removeprefix(".removed-") in tolerated:
                            continue
                        if entry.is_symlink() or (
                            entry.name.startswith("hz-") and not entry.is_dir(follow_symlinks=False)
                        ):
                            msg = "The owner session stores need repair"
                            raise HeinzelError(msg)
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name not in expected:
                                msg = "The owner session stores need repair"
                                raise HeinzelError(msg)
                            with PersonalSessionRepository._private_store(root, entry.name):
                                found.add(entry.name)
                if found != expected:
                    msg = "The owner session stores need repair"
                    raise HeinzelError(msg)
        except FileNotFoundError:
            if expected:
                msg = "The owner session stores need repair"
                raise HeinzelError(msg) from None

    @staticmethod
    @contextmanager
    def _private_store(parent: int, name: str) -> Generator[int]:
        """Inspect an existing private owner store without creating or following it.

        Yields:
            The verified directory descriptor, closed when inspection ends.

        Raises:
            HeinzelError: If the store is not private or does not belong to this user.
            OSError: If the existing directory cannot be safely opened.
        """
        descriptor = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        try:
            info = os.fstat(descriptor)
            if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != _PRIVATE_DIRECTORY_MODE:
                msg = "The owner session stores need repair"
                raise HeinzelError(msg)
            yield descriptor
        finally:
            os.close(descriptor)

    def heads(self) -> list[SessionHead]:
        """Only owned agent spines; the separate catalog and inbox roots are never extra sessions."""
        owned = set(self.reserved_session_ids())
        return [head for head in self._store("main").heads() if head.session in owned]

    def budget_read(self, session_id: str) -> SessionRead:
        """Read the current owner's shared budget ledger after checking session ownership."""
        self._owned(session_id)
        try:
            return _verified(self._store("budget").read("reservations"))
        except FileNotFoundError:
            return SessionRead()

    def draft_target_read(self, session_id: str, target: str) -> SessionRead:
        """Read a shared owner target fence after checking both session ownership and its opaque identity.

        Raises:
            HeinzelError: If the session, target or authoritative ledger is invalid.
        """
        self._owned(session_id)
        _DIGEST.validate_python(target)
        try:
            return _verified(self._store("draft-targets").read("target-" + target))
        except FileNotFoundError:
            return SessionRead()

    @contextmanager
    def draft_target_writer(self, session_id: str, target: str, *, wait: bool = False) -> Generator[SessionWriter]:
        """Serialize cooperating draft workers before acquiring any session main/control writer.

        Yields:
            The owner-private target ledger, held through mutation and synchronous quiescence.
        """
        self._owned(session_id)
        _DIGEST.validate_python(target)
        with self._store("draft-targets").writer("target-" + target, wait=wait) as writer:
            self._still_owned(session_id)
            yield writer

    def is_draft_target_writer(self, session_id: str, target: str, writer: SessionWriter) -> bool:
        """Verify the actual owner target fence, rather than accepting a caller's asserted lock ownership."""
        self._owned(session_id)
        _DIGEST.validate_python(target)
        return (
            writer.active
            and writer.session == "target-" + target
            and writer.store.root == self._store("draft-targets").root
        )

    @contextmanager
    def budget_writer(self, session_id: str) -> Generator[SessionWriter]:
        """Serialize reservations across this owner's sessions after verifying session ownership.

        Yields:
            The exclusively locked owner budget writer.
        """
        self._owned(session_id)
        with self._store("budget").writer("reservations", wait=True) as writer:
            self._still_owned(session_id)
            yield writer

    def subscription_read(self, session_id: str) -> SessionRead:
        """Read an owner-scoped slot ledger only after checking session ownership."""
        self._owned(session_id)
        try:
            return _verified(self._store("subscription").read("slots"))
        except FileNotFoundError:
            return SessionRead()

    @contextmanager
    def subscription_writer(self, session_id: str) -> Generator[SessionWriter]:
        """Serialize slots across an owner's sessions.

        Yields:
            The exclusively locked owner slot writer.
        """
        self._owned(session_id)
        with self._store("subscription").writer("slots", wait=True) as writer:
            self._still_owned(session_id)
            yield writer

    def main_read(self, session_id: str) -> SessionRead:
        """Read only after ownership is established; damaged prefixes cannot authorize resumed work."""
        self._owned(session_id)
        return _verified(self._store("main").read(session_id))

    def control_read(self, session_id: str) -> SessionRead:
        """Read accepted controls independently of an active turn's lock."""
        self._owned(session_id)
        return _verified(self._store("control").read(session_id))

    def search_catalog_page(
        self, *, position: tuple[int, str | None], anchor: tuple[int, str | None] | None, limit: int
    ) -> tuple[SessionRead, tuple[int, str | None]]:
        """Read a bounded page of the authenticated owner's reservation catalog.

        Raises:
            HeinzelError: If the catalog is damaged or the cursor is invalid.
            FileNotFoundError: If required catalog storage disappears.
        """
        try:
            return self._store("catalog").indexed_page("creations", position=position, anchor=anchor, limit=limit)
        except (FileNotFoundError, HeinzelError):
            if position == (0, None) and anchor in (None, (0, None)) and not self._catalog().events:
                self.verify_reserved_session_stores(())
                return SessionRead(), (0, None)
            raise

    def search_body_inventory(
        self, session_id: str, source: str, *, known: tuple[int, int, int, int] | None
    ) -> tuple[tuple[int, int, int, int] | None, frozenset[str] | None]:
        """Inspect retained body IDs under the current owner's selected session.

        Raises:
            HeinzelError: If the source is invalid or the session is unavailable.
        """
        self._owned(session_id)
        if source not in {"main", "control"}:
            msg = "Invalid message body source"
            raise HeinzelError(msg)
        return self._store(source).body_inventory(session_id, known=known)

    def control_indexed_page(
        self,
        session_id: str,
        *,
        position: tuple[int, str | None],
        anchor: tuple[int, str | None] | None,
        limit: int,
    ) -> tuple[SessionRead, tuple[int, str | None]]:
        """Read a bounded indexed page after checking current owner reservation."""
        self._owned(session_id)
        return self._store("control").indexed_page(session_id, position=position, anchor=anchor, limit=limit)

    @contextmanager
    def main_writer(self, session_id: str, *, wait: bool = False) -> Generator[SessionWriter]:
        """One long turn writer, acquired before the short control writer if both are needed.

        Yields:
            The owner's active main writer; it adds nothing for one that has left by a move.
        """
        with self._writer("main", session_id, wait=wait) as writer, self._asking(writer) as asking:
            yield asking

    @contextmanager
    def _asking(self, writer: SessionWriter) -> Generator[SessionWriter]:
        asking = LeftWriter(writer, self._store("control").root / writer.session / "session.jsonl")
        try:
            yield asking
        finally:
            asking.active = False

    def is_main_writer(self, session_id: str, writer: SessionWriter) -> bool:
        """Check the scoped active owner/session writer before dispatching a granted operation."""
        self._owned(session_id)
        return writer.active and writer.session == session_id and writer.store.root == self._store("main").root

    @contextmanager
    def control_writer(self, session_id: str) -> Generator[SessionWriter]:
        """Wait only for this short control journal, never for a main turn writer.

        Yields:
            The owner's short control writer; it adds nothing for one that has left by a move.
        """
        with self._writer("control", session_id, wait=True) as writer, self._asking(writer) as asking:
            yield asking

    @contextmanager
    def mover_writer(self, session_id: str) -> Generator[SessionWriter]:
        """As `control_writer`, for the move itself: it alone writes where a Heinzel has left or comes in.

        Yields:
            The owner's short control writer.
        """
        with self._writer("control", session_id, wait=True) as writer:
            yield writer

    def body(self, session_id: str, body_id: str, *, expected_hash: str, control: bool = False) -> list[JsonValue]:
        """Read hash-verified immutable private content without locking a running turn."""
        self._owned(session_id)
        return self._store("control" if control else "main").body(session_id, body_id, expected_hash=expected_hash)
