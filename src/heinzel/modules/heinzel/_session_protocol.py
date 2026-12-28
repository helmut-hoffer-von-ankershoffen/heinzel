"""The narrow persistence seam shared by personal chat and contract execution."""

from contextlib import AbstractContextManager
from typing import Protocol

from pydantic import JsonValue

from heinzel import SessionHead, SessionProjector, SessionRead, SessionStore, SessionWriter
from heinzel.kernel import Authentication


class SessionRepository(Protocol):
    """Every method enforces the current authenticated principal's ownership before reading bodies or writing.

    Main and control journals have separate private roots. A control method never waits for a main writer; active
    turns acquire main first and then the short control writer. Body ids are opaque ids, never host paths.
    """

    @property
    def principal_id(self) -> str:
        """The current trusted principal; absence of a trusted context is an error, never an owner fallback."""
        ...

    @property
    def search_storage_id(self) -> str:
        """Distinguish independent private roots in a process-local search cache."""
        ...

    @property
    def authentication(self) -> Authentication:
        """The verified current call's channel; never a request argument or approval claim."""
        ...

    def heads(self) -> list[SessionHead]:
        """Owned agents only; creation catalogs and control journals do not appear as extra agents."""
        ...

    def owner_store(self, namespace: str, project: SessionProjector, version: str) -> SessionStore:
        """A store of this owner that belongs to no one Heinzel, with a running projection of its own."""
        ...

    def take_in(self, session_id: str, request_id: str) -> None:
        """Let a Heinzel that another workspace made belong to this owner, by the id it has; again changes nothing."""
        ...

    def reserved_session_ids(self) -> tuple[str, ...]:
        """Every Heinzel this owner has or had, by id."""
        ...

    def budget_read(self, session_id: str) -> SessionRead:
        """Read the authenticated owner's shared budget ledger after checking session ownership."""
        ...

    def budget_writer(self, session_id: str) -> AbstractContextManager[SessionWriter]:
        """Serialize this owner's reservations after checking session ownership."""
        ...

    def subscription_read(self, session_id: str) -> SessionRead:
        """Read owner-scoped subscription request slots."""
        ...

    def subscription_writer(self, session_id: str) -> AbstractContextManager[SessionWriter]:
        """Serialize the owner-scoped subscription request ledger."""
        ...

    def main_read(self, session_id: str) -> SessionRead:
        """Verified turn/checkpoint/effect metadata, refusing a damaged authoritative spine."""
        ...

    def search_catalog_page(
        self, *, position: tuple[int, str | None], anchor: tuple[int, str | None] | None, limit: int
    ) -> tuple[SessionRead, tuple[int, str | None]]:
        """Read one bounded authenticated owner catalog page."""
        ...

    def search_body_inventory(
        self, session_id: str, source: str, *, known: tuple[int, int, int, int] | None
    ) -> tuple[tuple[int, int, int, int] | None, frozenset[str] | None]:
        """Inspect retained body IDs under the current owner."""
        ...

    def control_indexed_page(
        self,
        session_id: str,
        *,
        position: tuple[int, str | None],
        anchor: tuple[int, str | None] | None,
        limit: int,
    ) -> tuple[SessionRead, tuple[int, str | None]]:
        """Read an owner-checked bounded derived event page."""
        ...

    def control_read(self, session_id: str) -> SessionRead:
        """Verified accepted messages and acknowledged controls, without waiting for an active turn."""
        ...

    def main_writer(self, session_id: str, *, wait: bool = False) -> AbstractContextManager[SessionWriter]:
        """Own the active turn; wait is reserved for short creation repair, before taking the control writer."""
        ...

    def is_main_writer(self, session_id: str, writer: SessionWriter) -> bool:
        """Verify an active writer is scoped to this principal's main journal."""
        ...

    def control_writer(self, session_id: str) -> AbstractContextManager[SessionWriter]:
        """Own only the short control append; never acquire or wait for the main writer here.

        Neither this one nor the main writer adds anything for a Heinzel that has left by a move (ADR 0225).
        """
        ...

    def mover_writer(self, session_id: str) -> AbstractContextManager[SessionWriter]:
        """The control writer of the move itself, the only one that writes where a Heinzel has left or comes in."""
        ...

    def body(self, session_id: str, body_id: str, *, expected_hash: str, control: bool = False) -> list[JsonValue]:
        """Read an immutable checkpoint body through the public hash-verified reader, without a turn lock."""
        ...

    def reserve(self, request_id: str, payload_hash: str) -> str:
        """Reserve one stable id per canonical creation request; release the catalog before initialization."""
        ...
