"""A Heinzel's helpers: begun, watched, stopped and told of (ADR 0228).

A helper works in a thread of its own beside the Heinzel's turn. One that the Heinzel waits for gives its answer back
to the call; one that it does not wait for tells it when it ends, the way the end of a command does (ADR 0224). `hz`'s
lists and stops them beside the commands (`running`, `stop`).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
    "heinzel.modules.heinzel._at_work",
    "heinzel.modules.heinzel._call_id",
    "heinzel.modules.heinzel._done_copies",
    "heinzel.modules.heinzel._helper_run",
    "heinzel.modules.heinzel._message_models",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._turn_progress",
    "heinzel.modules.heinzel._turn_stop",
    "heinzel.modules.heinzel._turn_tracked",
]

import asyncio
import contextvars
import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from importlib import import_module
from importlib.util import find_spec
from typing import TYPE_CHECKING, Final

from pydantic import JsonValue

from heinzel import HeinzelError, Kernel
from heinzel.kernel._logging import get_logger, log_event
from heinzel.modules.heinzel import _helper_record as record
from heinzel.modules.heinzel._at_work import at_work
from heinzel.modules.heinzel._call_id import call_id
from heinzel.modules.heinzel._done_copies import calls_only
from heinzel.modules.heinzel._helper_run import PACE, Asked, Caller, Done, Hears, work
from heinzel.modules.heinzel._message_models import MAX_NEWS
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._turn_progress import Titles
from heinzel.modules.heinzel._turn_stop import stop_wanted
from heinzel.modules.heinzel._turn_tracked import helper_on
from heinzel.services.core._error_kind import broke
from heinzel.spec._place import who_asks
from heinzel.spec._private_data import DataRights

if TYPE_CHECKING:
    from heinzel.modules.heinzel._engine import EngineCheckpoint
    from heinzel.modules.heinzel._helper_record import Helper
    from heinzel.modules.heinzel._session_protocol import SessionRepository

_EVENTS = get_logger("heinzel.helpers")
STOP_WAIT: Final = 6.0
"""So long a Stop waits for the helper's end before it goes back without it."""
_LOOK: Final = 0.1
_NAME: Final = 60
_MORE: Final = 200
"""So many letters the line about what was cut takes at most."""
_WAKES: Final = "heinzel.modules.heinzel._message_wakes"


def name_of(task: str) -> str:
    """A helper's task in a few words."""
    line = " ".join("".join(c for c in task if c.isprintable() or c.isspace()).split())
    return line if len(line) <= _NAME else line[: _NAME - 1].rstrip() + "…"


@dataclass
class _Work:
    """One helper, from the moment it has its place until its end is written down."""

    caller: Caller
    asked: Asked
    wait: bool
    begun: threading.Event
    over: threading.Event
    done: Done | None = None
    problem: str = ""

    def run(self) -> None:
        """Do it and hand its answer over; until both are done its Heinzel does not move away from it.

        Raises:
            HeinzelError: If the end of one that was begun can't be written down.
        """
        crud = self.caller.chat._crud  # noqa: SLF001 # pyright: ignore[reportPrivateUsage]
        try:
            with at_work(crud, self.caller.session):
                self._run(crud.repository)
        except HeinzelError as exc:
            if self.begun.is_set():
                raise
            self.problem = str(exc)
        finally:
            self.begun.set()
            self.over.set()

    def _run(self, repository: "SessionRepository") -> None:
        caller, asked = self.caller, self.asked
        try:
            with record.place(caller.kernel.settings.state_dir, caller.session, asked.id):
                self._write_start(repository)
                self.begun.set()
                self.done = self._do(repository)
                record.end(
                    repository,
                    caller.session,
                    asked.id,
                    self.done.state,
                    self.done.words,
                    answer=self.done.answer,
                    outside=self.done.outside,
                    private=self.done.private,
                    spent=(self.done.cost_usd, self.done.billing),
                    used=self.done.used,
                )
        except HeinzelError as exc:  # no place for one more: it was never begun
            self.problem = str(exc)
        finally:
            self.begun.set()
            self.over.set()
        if self.done is not None and not self.wait:
            self._tell()

    def _write_start(self, repository: "SessionRepository") -> None:
        with repository.control_writer(self.caller.session) as writer:
            writer.append(
                record.STARTED,
                key=self.asked.id,
                turn=self.caller.turn,
                data={
                    "id": self.asked.id,
                    "name": name_of(self.asked.task),
                    "task": self.asked.task[:2000],
                    "wait": self.wait,
                    **({"call": now} if (now := call_id().get("id")) else {}),
                },
            )

    def _do(self, repository: "SessionRepository") -> Done:
        caller, asked = self.caller, self.asked
        session = caller.session

        def wanted_stop() -> bool:
            events = repository.control_read(session).events
            if any(e.kind == record.STOP and e.data.get("id") == asked.id for e in events):
                return True
            return stop_wanted(events, caller.turn) is True

        def step(call: int, tool: str, status: str) -> None:
            with repository.control_writer(session) as writer:
                writer.append(
                    "helper.step",
                    key=f"{asked.id}-{call}-{status}",
                    turn=caller.turn,
                    data={
                        "id": asked.id,
                        "tool": tool,
                        "status": status,
                        **({"call": now} if (now := call_id().get("id")) else {}),
                    },
                )

        def keep(item: "EngineCheckpoint") -> None:
            try:
                words = calls_only(item.body())
                with repository.control_writer(session) as writer:
                    body = immutable_body(writer, "helper-checkpoint", words, control=True).model_dump(mode="json")
                    writer.append(record.COPY, key=f"{asked.id}-copy-{item.step}", data={"helper": asked.id, **body})
            except Exception as exc:  # noqa: BLE001 - its answer never gets lost for a copy to look at
                log_event(_EVENTS, "heinzel.helper.not_kept", level=logging.WARNING, error=broke(exc))

        def began(model: str, effort: str) -> None:
            with repository.control_writer(session) as writer:
                writer.append(
                    "helper.ran",
                    key=f"{asked.id}-ran",
                    data={"id": asked.id, "model": model, "effort": effort, **on},
                )

        on = dict[str, JsonValue]()

        rights = caller.rights if self.wait else self._own_rights()
        try:
            doing = work(
                caller, asked, rights, Hears(wanted_stop, step, began, keep, lambda runs: on.update(helper_on(runs)))
            )
            return asyncio.run(asyncio.wait_for(doing, PACE.seconds + 90))
        except HeinzelError as exc:
            return Done("failed", str(exc)[:300])
        except TimeoutError:
            return Done("ended-by-hz", "It used up its time.")
        except Exception as exc:  # noqa: BLE001 - it always ends with a word for who waits
            log_event(_EVENTS, "heinzel.helper.broke", level=logging.ERROR, error=broke(exc))
            return Done("failed", "Something in this app broke; its log has more.")

    def _own_rights(self) -> DataRights | None:
        """Rights of its own for one that goes on: the Heinzel's turn ends before it does.

        Nobody watches it, so it reads what the person allows for always and asks nothing.
        """
        if self.caller.rights is None:
            return None
        from heinzel.modules.heinzel._data_rights import TurnDataRights  # noqa: PLC0415 - only a turn needs it

        chat, before = self.caller.chat, self.caller.rights
        rights = TurnDataRights(
            chat.current,
            chat._crud.repository,  # noqa: SLF001 # pyright: ignore[reportPrivateUsage]
            self.caller.session,
            f"{self.caller.turn}.{self.asked.id}",
            attended=False,
        )
        rights.repeats = getattr(before, "repeats", None)
        # Its task is in the words of a turn that may have read private data or a stranger's words by now.
        if getattr(before, "has_read", lambda: True)():
            rights.note_read("heard")
        if getattr(before, "heard_a_stranger", lambda: True)():
            rights.note_stranger("heard")
        return rights

    def _tell(self) -> None:
        """Hand the answer of one that went on to its Heinzel, as the end of a command is handed over."""
        done, caller = self.done, self.caller
        if done is None or find_spec(_WAKES) is None:
            return  # it is told with the next turn (`news`)
        wakes = caller.kernel.resolve(import_module(_WAKES).MessageWakes)
        head = f"Your sub-Heinzel “{name_of(self.asked.task)}” has ended. {done.words}"
        # As it is, links and all, like the answer of one it waited for. Keys are taken out where its person reads it
        # (`messages_view`).
        text = f"{head} {shown(done.answer, self.asked.id, most=MAX_NEWS - len(head) - _MORE)}".strip()
        try:
            asker = who_asks()  # came along into this thread
            outside = done.outside or (asker is not None and asker.outside)
            wakes.ended(caller.session, text, outside=outside, private=done.private, mark=self.asked.id, wait=True)
        except (HeinzelError, TypeError) as exc:  # an older way of waking has no `wait`
            log_event(_EVENTS, "heinzel.helper.not_told", level=logging.WARNING, error=broke(exc))
            return
        _mark_told(caller.chat._crud.repository, caller.session, self.asked.id)  # noqa: SLF001 # pyright: ignore[reportPrivateUsage]


def shown(answer: str, helper: str, *, start: int = 0, letters: int = 0, most: int = 0) -> str:
    """What of an answer the Heinzel reads at once, from `start` on, and how it gets what follows.

    `answer` may be only the first part of one that has `letters` letters. `most`: so many come at once.
    """
    part = answer[start : start + (most or record.ANSWER)]
    upto, letters = start + len(part), max(letters, len(answer))
    if upto >= letters:
        return part
    more = f'For what follows, call helper with rest="{helper}", at={upto}.'
    return f"{part}\n[Cut here: {upto} of {letters} letters. {more}]"


def _mark_told(repository: "SessionRepository", session: str, helper: str) -> None:
    with repository.control_writer(session) as writer:
        writer.append(record.TOLD, key=f"{helper}-told", data={"id": helper})


def start(caller: Caller, asked: Asked, *, wait: bool) -> tuple[threading.Event, "_Work"]:
    """Begin a helper; returns when it has its place. `over` is set at its end.

    Raises:
        HeinzelError: If this Heinzel or this Mac has no place for one more.
    """
    job = _Work(caller, asked, wait, threading.Event(), threading.Event())
    context = contextvars.copy_context()  # who is asking goes with it
    threading.Thread(target=context.run, args=(job.run,), name="hz-helper", daemon=wait).start()
    job.begun.wait(60)
    if job.problem:
        raise HeinzelError(job.problem)
    return job.over, job


@dataclass(frozen=True, slots=True)
class _Row:
    """What `hz`'s list of what runs shows of a helper; the same fields as a command's row."""

    id: str
    session: str
    name: str
    started: datetime
    until: datetime
    ended: datetime | None
    state: str
    words: str
    last: str
    outside: bool


def _row(helper: "Helper", on: str = "") -> _Row:
    """The row of a helper; `words` says how it ended, `last` what it is on or the first line it brought."""
    found = helper.answer.strip().splitlines()[0][:200] if helper.answer.strip() else ""
    last = found if helper.ended is not None else on
    return _Row(
        helper.id,
        helper.session,
        helper.name,
        helper.started,
        helper.started + timedelta(seconds=PACE.seconds),
        helper.ended,
        helper.state,
        helper.words,
        last,
        helper.outside,
    )


def running(kernel: Kernel, session: str | None) -> list[_Row]:
    """The helpers that run and those that ended in the last seven days, newest first; None: of all Heinzels."""
    crud = kernel.resolve(SessionCrud)
    sessions = [session] if session else [head.session for head in crud.repository.heads() if not head.problem]
    state = kernel.settings.state_dir
    found: list[_Row] = []
    for one in sessions:
        helpers = record.known(crud.repository, state, one)
        on = (
            record.steps(crud.repository.control_read(one).events)
            if any(each.ended is None for each in helpers)
            else {}
        )
        titles = Titles(kernel)
        found += [_row(each, titles(on[each.id]) if each.id in on else "") for each in helpers]
    return sorted(found, key=lambda row: row.started, reverse=True)


def stop(kernel: Kernel, session: str, helper: str) -> str:
    """End one helper, wait at most six seconds, and say how it ended.

    Raises:
        HeinzelError: If there is no such helper.
    """
    crud = kernel.resolve(SessionCrud)
    state = kernel.settings.state_dir
    known = {each.id: each for each in record.known(crud.repository, state, session)}
    if helper not in known:
        msg = "There is no such sub-Heinzel"
        raise HeinzelError(msg)
    if known[helper].ended is not None:
        return known[helper].words
    with crud.repository.control_writer(session) as writer:
        writer.append(record.STOP, key=f"{helper}-stop", data={"id": helper})
    deadline = time.monotonic() + STOP_WAIT
    while time.monotonic() < deadline:
        now = {each.id: each for each in record.known(crud.repository, state, session)}[helper]
        if now.ended is not None:
            return now.words
        time.sleep(_LOOK)
    return "Stopping."


def news(crud: SessionCrud, session: str) -> list["Helper"]:
    """The helpers that went on and ended, which their Heinzel has not heard of; marks them as heard."""
    events = crud.repository.control_read(session).events
    heard = record.told(events)
    ended = [
        each
        for each in record.helpers_in(events, session).values()
        if not each.wait and each.ended is not None and each.id not in heard
    ]
    for each in ended:
        _mark_told(crud.repository, session, each.id)
    return ended


__all__ = ["STOP_WAIT", "name_of", "news", "running", "start", "stop"]
