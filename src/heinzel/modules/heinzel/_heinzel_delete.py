"""Delete a Heinzel, which is one chat, for good: the mark first, each part, a line without content last (ADR 0148).

Only its person does that, by a press on the chat's own menu. What belongs to a chat is one list, in `_chat_parts.py`.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
    "heinzel.modules.heinzel._helper_record",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_left",
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._move_between",
    "heinzel.modules.heinzel._move_marks",
    "heinzel.modules.heinzel._note_erase",
    "heinzel.modules.heinzel._session_repository",
    "heinzel.modules.heinzel._thing_journal",
    "heinzel.modules.heinzel._turn_stop",
]

import logging
import sqlite3
import time
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Final

from pydantic import Field

from heinzel import Check, CurrentUser, HeinzelError, Kernel, Module, NothingDue, Status
from heinzel.modules.heinzel import _chat_parts
from heinzel.modules.heinzel._helper_record import ask_to_stop as ask_helper_to_stop
from heinzel.modules.heinzel._helper_record import working
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_left import going
from heinzel.modules.heinzel._job_operations import Identity, owner_only
from heinzel.modules.heinzel._move_between import Moves
from heinzel.modules.heinzel._move_marks import MOVED, leaves_by
from heinzel.modules.heinzel._note_erase import erase_rest
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import SessionId, SessionList
from heinzel.modules.heinzel._session_repository import SESSION_NAMESPACES
from heinzel.modules.heinzel._thing_journal import ThingJournal
from heinzel.modules.heinzel._turn_stop import ask_to_stop
from heinzel.services.core._logging import get_logger, log_event
from heinzel.services.core._notifications import HeinzelNoticeRemoval
from heinzel.services.session._chat_services import PersonalChatRemoval
from heinzel.spec._model import BaseModel

_EVENTS = get_logger("heinzel.delete")
_ENDED: Final = frozenset({"message.replied", "interactive.abandoned"})
STOPPING: Final = 30.0
"""So many seconds an answer or a run has to end after it was stopped; a change that has begun ends first."""
_LOOK: Final = 0.1
_FAULTS: Final = (HeinzelError, OSError, sqlite3.Error)
"""What a part raises that can't go now, such as an index on a full disk."""


class UnclearChat(BaseModel):
    """A damaged chat that can't be read, so nobody can tell which Heinzel it is with."""

    name: str = Field(description="Its name on the disk.")
    changed: datetime = Field(description="When it was last written to.")


class HeinzelDeleted(BaseModel):
    """What stays after a Heinzel was deleted for good."""

    session_id: SessionId = Field(description="The identity of the deleted Heinzel; nothing else about it is kept.")
    deleted_at: datetime | None = Field(description="When the deletion finished; none while something is still there.")
    unfinished: str = Field(
        default="", description="Why something of it is still there. It is gone from the app, and hz goes on by itself."
    )
    waits_for: list[str] = Field(
        default_factory=list,
        description="Your other computers that still have a copy of its page; it goes there as well.",
    )
    stays_on: list[str] = Field(
        default_factory=list, description="Computers that are not connected any more and may keep a copy of its page."
    )
    copies_unknown: bool = Field(
        default=False, description="Whether hz can't tell now which other computers still have a copy."
    )
    unclear_chats: list[UnclearChat] = Field(
        default_factory=list[UnclearChat],
        description="Damaged chats that may be with it or with another Heinzel: they stay until you say otherwise.",
    )


class DeletionPreview(BaseModel):
    """What goes when this Heinzel is deleted for good, for the question before it."""

    session_id: SessionId = Field(description="The Heinzel.")
    name: str = Field(description="Its name.")
    jobs: list[str] = Field(description="The names of its jobs, which end.")
    files: int = Field(description="How many files, photos and folders are in its chat; a folder itself stays.")
    lives_on: str = Field(
        default="", description="Your other computer it moved to: it goes on there, and only what is left here goes."
    )
    came_from: str = Field(
        default="", description="Your other computer it moved here from, which keeps its chat from before the move."
    )


_FIRST_RETRY = 60.0
_LAST_RETRY = 3600.0
_RETRY: dict[str, tuple[float, float]] = {}
"""Per session: when the next background retry may run and the current delay; lists poll often."""


class HeinzelDeletion:
    """Removes a Heinzel's record and all that belongs to its chat, resumably and idempotently."""

    def __init__(
        self,
        crud: SessionCrud,
        chats: PersonalChatRemoval | None,
        notifications: HeinzelNoticeRemoval | None = None,
        kernel: Kernel | None = None,
    ) -> None:
        """Use the owner's session service, the optional runner and notification services, and hz for the parts."""
        self.crud = crud
        self.chats = chats
        self.notifications = notifications
        self.kernel = kernel

    def _missing_modules(self) -> list[str]:
        """Built-in modules that keep this Heinzel's content but are turned off, so they cannot remove it."""
        return [
            name
            for name, service in (("system.runner", self.chats), ("system.notify", self.notifications))
            if service is None
        ]

    def preview(self, session_id: str) -> DeletionPreview:
        """What goes with this Heinzel; one that moved to another computer keeps its jobs there."""
        events = self.crud.repository.control_read(session_id).events
        away = leaves_by(events) is not None
        came = next((str(each.data.get("from")) for each in reversed(events) if each.kind == MOVED), "")
        home = self.kernel.resolve(Moves).home_of(session_id) if away and self.kernel is not None else None
        return DeletionPreview(
            session_id=session_id,
            name=self.crud.snapshot(session_id, limit=1).name,
            jobs=[] if away else [each.job.title for each in JobJournal(self.crud).jobs(session_id)],
            files=len(ThingJournal(self.crud, session_id).all()),
            lives_on=home.home if home is not None else "",
            came_from="" if away else came,
        )

    def delete(self, session_id: str) -> HeinzelDeleted:
        """Delete a Heinzel for good, after the answer or run that goes on was stopped; asking again finishes it.

        Raises:
            HeinzelError: If something it does now can't be ended in time, a change in a document has no outcome yet, or
                a module that keeps something of it is off. Then nothing was deleted.
        """
        repository = self.crud.repository
        if repository.deletion_state(session_id) == "live":
            if missing := self._missing_modules():
                msg = f"Turn on {' and '.join(missing)} first: it keeps some of what this Heinzel wrote"
                raise HeinzelError(msg)
            # Lock order (ADR 0148 §5): main, then control; the catalog is taken inside.
            with self._silent(session_id), repository.control_writer(session_id):
                if repository.unsettled_target_intents(session_id):
                    msg = "Nothing was deleted: a change in a document has no known outcome yet. Settle it first"
                    raise HeinzelError(msg)
                if why := next(filter(None, (hold(self, session_id) for hold in _chat_parts.HOLDS)), ""):
                    msg = f"Nothing was deleted: {why}"
                    raise HeinzelError(msg)
                repository.mark_deleting(session_id)
        return self.finish(session_id)

    def delete_or_go_on(self, session_id: str) -> HeinzelDeleted:
        """The same for a person: once it has begun there is no way back, so what is left then is no refusal.

        Raises:
            HeinzelError: If it did not begin; then nothing was deleted.
            OSError: If it did not begin because of the disk.
            Error: The same, from an index.
        """
        try:
            return self.delete(session_id)
        except _FAULTS as exc:
            if self.crud.repository.deletion_state(session_id) != "deleting":
                raise
            why = str(exc) if isinstance(exc, HeinzelError) else "The disk refused to remove a part of it."
            return HeinzelDeleted(session_id=session_id, deleted_at=None, unfinished=why, unclear_chats=self._unclear())

    def _unclear(self) -> list[UnclearChat]:
        found = self.chats.damaged() if self.chats is not None else []
        return [UnclearChat(name=each.name, changed=each.changed) for each in found]

    def delete_unclear(self, session_id: str, chat: str) -> list[UnclearChat]:
        """Delete one damaged chat that may have been with a deleted Heinzel, and may be with another; what is left.

        Raises:
            HeinzelError: If that Heinzel is not deleted, or the chat is gone, busy or can be read by now.
        """
        if self.crud.repository.deletion_state(session_id) == "live" or self.chats is None:
            msg = "Only after a Heinzel was deleted for good is there a chat of which nobody can tell"
            raise HeinzelError(msg)
        try:
            self.chats.remove_damaged(chat)
        except OSError as exc:
            msg = "The disk refused to remove it. Try again"
            raise HeinzelError(msg) from exc
        return self._unclear()

    @contextmanager
    def _silent(self, session_id: str) -> Generator[None]:
        """Stop what this Heinzel does now, and hold it so that nothing new begins.

        Yields:
            Once nothing of it goes on.

        Raises:
            HeinzelError: If it can't be ended in time.
        """
        repository, until = self.crud.repository, time.monotonic() + STOPPING
        origin = str(repository.authentication)
        while True:
            hold = repository.main_writer(session_id)
            try:
                hold.__enter__()
            except HeinzelError as exc:
                if not getattr(exc, "busy", False):
                    raise
                if time.monotonic() > until:
                    msg = "Nothing was deleted: it is still finishing something. Try again in a moment"
                    raise HeinzelError(msg) from exc
            else:
                try:
                    # No helper begins without its Heinzel, which is held; a run may, and waits for it (`HOLDS`).
                    if not self._helpers_at_work(session_id) and not self._runs_at_work(session_id):
                        yield
                        return
                finally:
                    hold.__exit__(None, None, None)
                if time.monotonic() > until:
                    who = "a sub-Heinzel" if self._helpers_at_work(session_id) else "a job"
                    msg = f"Nothing was deleted: {who} of it is still finishing something. Try again in a moment"
                    raise HeinzelError(msg)
            self._ask_all_to_stop(session_id, origin)
            time.sleep(_LOOK)

    def _ask_all_to_stop(self, session_id: str, origin: str) -> None:
        repository = self.crud.repository
        events = repository.control_read(session_id).events
        ended = {event.key for event in events if event.kind in _ENDED}
        for event in events:
            if event.kind == "interactive.started" and event.key not in ended:
                ask_to_stop(repository, session_id, str(event.data["message_id"]), origin)
        for run in self._runs_at_work(session_id):  # also one whose turn has not begun, such as in a folder
            ask_to_stop(repository, session_id, run, origin)
        for helper in self._helpers_at_work(session_id):
            ask_helper_to_stop(repository, session_id, helper)

    def _helpers_at_work(self, session_id: str) -> list[str]:
        if self.kernel is None:
            return []
        return working(self.kernel.settings.state_dir, session_id)

    def _runs_at_work(self, session_id: str) -> list[str]:
        return [] if self.kernel is None else going(self.kernel.settings.state_dir, session_id)

    def _forget_record(self, session_id: str) -> None:
        for namespace in SESSION_NAMESPACES:
            self.crud.repository.remove_session_store(namespace, session_id)
        for part in _chat_parts.MEMORY:
            part.forget(self, session_id)

    def finish(self, session_id: str) -> HeinzelDeleted:
        """Complete a started deletion: every part first, then the record, then the line that stays.

        One part that can't be removed now does not keep the others from going, but the record stays until all are gone.

        Raises:
            HeinzelError: If the deletion was never started, a part cannot be removed yet or a module is off.
            OSError: If the disk refuses one.
            Error: The same, from an index.
        """
        repository = self.crud.repository
        if repository.deletion_state(session_id) == "deleting":
            fault: Exception | None = None
            for part in _chat_parts.PARTS:
                try:
                    part.forget(self, session_id)
                except _FAULTS as exc:
                    fault = fault or exc
                    log_event(_EVENTS, "heinzel.delete.part_stays", level=logging.WARNING, session=session_id)
            if fault is not None:
                raise fault
            self._forget_record(session_id)
            if missing := self._missing_modules():
                msg = f"Turn on {' and '.join(missing)} to finish deleting: it keeps some of what this Heinzel wrote"
                raise HeinzelError(msg)
            repository.mark_deleted(session_id)
        deleted_at = repository.deleted_at(session_id)
        if deleted_at is None:
            msg = "This Heinzel is not being deleted"
            raise HeinzelError(msg)
        began = repository.deleting_since(session_id) or deleted_at  # a part went before the end
        copies, unknown = list[_chat_parts.Copies](), False
        for ask in _chat_parts.ELSEWHERE:
            try:
                copies.append(ask(self, began))
            except _FAULTS:  # it is deleted all the same; that nobody has a copy would be a guess
                unknown = True
        return HeinzelDeleted(
            session_id=session_id,
            deleted_at=deleted_at,
            waits_for=list(dict.fromkeys(name for each in copies for name in each.waits)),
            stays_on=list(dict.fromkeys(name for each in copies for name in each.stays)),
            copies_unknown=unknown,
            unclear_chats=self._unclear(),
        )

    def health(self) -> list[Check]:
        """One doctor finding per deletion that has not finished, naming what it waits for and the fix (ADR 0148).

        A deletion stuck in `forgetting` keeps copies on this machine, so it must surface again, not only once.
        """
        repository = self.crud.repository
        try:
            pending = repository.pending_deletions()
        except HeinzelError:
            return []  # no authenticated owner here: the owner's own doctor run reports it
        checks = [
            Check(
                name=f"damaged chat {each.name}",
                status=Status.UP,  # nothing is wrong with hz, as with the other copies it kept
                detail="This chat can't be read, so hz can't tell which Heinzel it is with. It may hold words of one "
                f"you deleted. If nobody needs it, delete its folder: {each.folder}",
            )
            for each in (self.chats.damaged() if self.chats is not None else [])
        ]
        for session_id in pending:
            modules = self._missing_modules()
            fix = (
                f"Turn on {' and '.join(modules)}; hz then finishes the deletion by itself"
                if modules
                else "Open Heinzelmännchen; hz then finishes it by itself"
            )
            checks.append(
                Check(
                    name=f"heinzel deletion {session_id}",
                    status=Status.DEGRADED,
                    detail=f"Deleted Heinzel {session_id} is not fully gone yet; waiting for "
                    f"{', '.join(modules) or 'a retry'}",
                    fix=fix,
                    cause="A deletion has not finished",
                )
            )
        return checks

    def listing(self) -> SessionList:
        """List the owner's Heinzels after finishing any deletion a crash interrupted."""
        self.finish_pending()
        return self.crud.listing()

    def sweep(self) -> None:
        """Delete what a removal of chats or notes left in the middle; what can't go now goes a minute later."""
        try:
            if self.chats is not None:
                self.chats.sweep()
        except _FAULTS:
            log_event(_EVENTS, "heinzel.delete.sweep_failed", level=logging.WARNING)
        try:
            if self.kernel is not None:
                erase_rest(self.kernel)
        except _FAULTS:
            log_event(_EVENTS, "heinzel.delete.notes_stay", level=logging.WARNING)

    def finish_pending(self, *, now: float | None = None) -> None:
        """Finish deletions a crash or a busy plugin left; each retries with backoff, from a minute to an hour.

        No fault of one reaches the caller: the list of all Heinzels comes through here.
        """
        moment = time.monotonic() if now is None else now
        for session_id in self.crud.repository.pending_deletions():
            due, delay = _RETRY.get(session_id, (0.0, 0.0))
            if moment < due:
                continue
            try:
                self.finish(session_id)
                done = True
            except Exception:  # noqa: BLE001 - see above; the next try comes by itself
                log_event(_EVENTS, "heinzel.delete.resume_failed", level=logging.WARNING, session=session_id)
                done = False
            if done:
                _RETRY.pop(session_id, None)
            else:
                delay = min(max(delay * 2, _FIRST_RETRY), _LAST_RETRY)
                _RETRY[session_id] = (moment + delay, delay)


def deletion(service: SessionCrud, kernel: Kernel) -> HeinzelDeletion:
    """Build the deletion with what this hz has: a runner or notices that are off stay out of it."""
    chats = kernel.resolve(PersonalChatRemoval) if kernel.provides(PersonalChatRemoval) else None
    notices = kernel.resolve(HeinzelNoticeRemoval) if kernel.provides(HeinzelNoticeRemoval) else None
    return HeinzelDeletion(service, chats, notices, kernel)


def _person_only(current: CurrentUser) -> None:
    """Hold to the person whose hz it is.

    Raises:
        HeinzelError: If somebody else asks, or an agent.
    """
    try:
        owner_only(current)
    except HeinzelError:
        msg = "Only you delete a Heinzel for good, and no agent does it for you"
        raise HeinzelError(msg) from None


def register_deletion(module: Module) -> None:
    """Declare the deletion for good: in the app alone, so no job, no Heinzel and no other head can begin one.

    The list of Heinzels ends a deletion that was cut off, so it provides the service (`_session_list`).
    """

    @module.operation(private=True, heads=frozenset({"web"}), audience="everyday")
    def deletion_preview(current: CurrentUser, service: HeinzelDeletion, session_id: Identity) -> DeletionPreview:
        """Say what would go with a Heinzel, for the question before it is deleted for good."""
        _person_only(current)
        return service.preview(session_id)

    @module.operation(private=True, read_only=False, heads=frozenset({"web"}), audience="everyday", agents="never")
    def delete_for_good(
        current: CurrentUser,
        service: HeinzelDeletion,
        session_id: Identity,
        cannot_be_undone: Annotated[bool, Field(strict=True, description="That you know there is no way back.")],
    ) -> HeinzelDeleted:
        """Delete a Heinzel for good with its chat, its jobs and its files; there is no way back.

        Raises:
            HeinzelError: If it isn't you, you did not say that you know, or it can't be deleted now.
        """
        _person_only(current)
        if not cannot_be_undone:
            msg = "Say that you know it can't be undone"
            raise HeinzelError(msg)
        return service.delete_or_go_on(session_id)

    @module.operation(private=True, read_only=False, heads=frozenset({"web"}), audience="everyday", agents="never")
    def delete_unclear_chat(
        current: CurrentUser,
        service: HeinzelDeletion,
        session_id: Identity,
        chat: Annotated[str, Field(min_length=1, max_length=200, description="Which, as the deletion named it.")],
        may_be_of_another: Annotated[
            bool, Field(strict=True, description="That you know it may be another Heinzel's, and can't come back.")
        ],
    ) -> list[UnclearChat]:
        """Delete one damaged chat that may be a deleted Heinzel's or another's; returns what is left.

        Raises:
            HeinzelError: If it isn't you, you did not say that you know, or it is gone, busy or can be read by now.
        """
        _person_only(current)
        if not may_be_of_another:
            msg = "Say that you know it may be another Heinzel's"
            raise HeinzelError(msg)
        return service.delete_unclear(session_id, chat)

    @module.job(schedule="* * * * *", name="deletions-finish", timeout="5m")
    def deletions_finish(service: HeinzelDeletion) -> NothingDue | dict[str, int]:
        """Finish what a crash or a part that was busy left of a deletion."""
        service.sweep()
        service.finish_pending()
        waiting = len(service.crud.repository.pending_deletions())
        return {"waiting": waiting} if waiting else NothingDue(result={"waiting": 0})


__all__ = ["DeletionPreview", "HeinzelDeleted", "HeinzelDeletion", "UnclearChat", "deletion", "register_deletion"]
