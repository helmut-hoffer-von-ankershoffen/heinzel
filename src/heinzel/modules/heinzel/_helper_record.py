"""What is written down about a Heinzel's helpers, and who is still at work (ADR 0228).

The Heinzel's own journal says that a helper began, what it did and how it ended. That it is still at work says a lock
of its process: a helper that began, has no end and holds no lock was lost with its process, and is said to be. It is
never begun again. A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._session_bodies",
]

import contextlib
import fcntl
import os
import secrets
from collections.abc import Generator, Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Final

from pydantic import JsonValue

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._session_bodies import BodyRef, immutable_body

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_protocol import SessionRepository
    from heinzel.modules.heinzel._turn_use import TurnUse

STARTED: Final = "helper.started"
ENDED: Final = "helper.ended"
STOP: Final = "helper.stop"
TOLD: Final = "helper.told"
COPY: Final = "helper.checkpoint"
"""A copy of its work up to there, in a body beside the journal; only its person looks at it (ADR 0242)."""
EACH: Final = 4
"""How many helpers one Heinzel has at work at once."""
ALL: Final = 12
"""How many a Mac has."""
ANSWER: Final = 8_000
"""The most letters of an answer that are read at once. The record keeps all of it: a longer one in a body."""
LOST: Final = "hz was closed while it worked. What it had done until then stays done; it is not begun again."
SHOWN: Final = timedelta(days=7)


@dataclass(frozen=True, slots=True)
class Helper:
    """One helper, as the journal and its lock tell it."""

    id: str
    session: str
    name: str
    """Its task in a few words."""
    task: str
    model: str
    effort: str
    wait: bool
    started: datetime
    ended: datetime | None = None
    state: str = "running"
    words: str = ""
    answer: str = ""
    """Its first letters, at most ``ANSWER``; `whole` gives all of it."""
    letters: int = 0
    body: BodyRef | None = None
    outside: bool = False
    """Whether a stranger's words may be in its answer."""
    private: bool = False
    """Whether it may repeat what was read of the person's data."""
    turn: str = ""
    """The answer it was sent for."""
    call: str = ""
    """The id of the call that sent it, where the record has it."""
    cost_usd: float | None = None
    billing: str = ""


def new_id() -> str:
    """A new name of a helper; its `h-` tells it from a command."""
    return f"h-{secrets.token_hex(5)}"


def _folder(state_dir: Path) -> Path:
    folder = state_dir.resolve() / "helpers"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    return folder


def _locked(path: Path) -> int | None:
    """The open file of a lock that this one now holds; None when somebody else does."""
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        os.close(descriptor)
        return None
    return descriptor


def _taken(path: Path) -> bool:
    held = _locked(path)
    if held is None:
        return True
    os.close(held)
    return False


def at_work(state_dir: Path, session: str, helper: str) -> bool:
    """Whether the process of this helper still runs it."""
    path = _folder(state_dir) / f"{session}.{helper}.lock"
    return path.exists() and _taken(path)


def working(state_dir: Path, session: str) -> list[str]:
    """The helpers of this Heinzel that a process still runs, as their locks tell it."""
    folder = state_dir.resolve() / "helpers"
    return [each.name.split(".")[1] for each in sorted(folder.glob(f"{session}.*.lock")) if _taken(each)]


def ask_to_stop(repository: "SessionRepository", session: str, helper: str) -> None:
    """Record that this helper is to end, once; it looks for that itself."""
    with repository.control_writer(session) as writer:
        if not any(e.kind == STOP and e.data.get("id") == helper for e in repository.control_read(session).events):
            writer.append(STOP, key=f"{helper}-stop", data={"id": helper})


def forget(state_dir: Path, session: str) -> None:
    """Remove the locks that lost helpers of a Heinzel left, which is deleted for good and has none at work."""
    for each in (state_dir.resolve() / "helpers").glob(f"{session}.*.lock"):
        each.unlink(missing_ok=True)


@contextlib.contextmanager
def place(state_dir: Path, session: str, helper: str) -> Generator[None]:
    """Hold this helper's place among those at work, for as long as the block runs.

    Yields:
        Nothing.

    Raises:
        HeinzelError: If this Heinzel or this Mac has as many at work as it may.
    """
    folder = _folder(state_dir)
    path = folder / f"{session}.{helper}.lock"
    gate = os.open(folder / "gate", os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(gate, fcntl.LOCK_EX)  # counting and taking a place are one step
        busy = [other for other in folder.glob("*.lock") if _taken(other)]
        if len(busy) >= ALL:
            msg = f"This Mac has {ALL} sub-Heinzels at work, which is all it takes. Try again when one has ended."
            raise HeinzelError(msg)
        if sum(1 for other in busy if other.name.startswith(f"{session}.")) >= EACH:
            msg = f"You have {EACH} sub-Heinzels at work, which is all one Heinzel takes. Wait for one to end."
            raise HeinzelError(msg)
        held = _locked(path)
    finally:
        os.close(gate)
    try:
        yield
    finally:
        path.unlink(missing_ok=True)
        if held is not None:
            os.close(held)


def told(events: Iterable[SessionEvent]) -> set[str]:
    """The helpers whose end their Heinzel has heard."""
    return {str(event.data.get("id")) for event in events if event.kind == TOLD}


def steps(events: Iterable[SessionEvent]) -> dict[str, str]:
    """What each helper is on: the tool it used last, by its activity name."""
    return {str(e.data.get("id")): str(e.data.get("tool")) for e in events if e.kind == "helper.step"}


def helpers_in(events: Iterable[SessionEvent], session: str) -> dict[str, Helper]:
    """The helpers of a Heinzel as its journal tells them, without looking whether they still run."""
    found: dict[str, Helper] = {}
    for event in events:
        data = event.data
        key = str(data.get("id"))
        if event.kind == STARTED:
            found[key] = Helper(
                key,
                session,
                str(data.get("name", "")),
                str(data.get("task", "")),
                "",
                "",
                data.get("wait") is True,
                event.ts,
                turn=event.turn or "",
                call=str(data.get("call", "")),
            )
        elif event.kind == "helper.ran" and key in found:
            found[key] = replace(found[key], model=str(data.get("model", "")), effort=str(data.get("effort", "")))
        elif event.kind == ENDED and key in found and found[key].ended is None:
            found[key] = _ended(found[key], data, event.ts)
    return found


def _ended(helper: Helper, data: dict[str, JsonValue], at: datetime) -> Helper:
    return replace(
        helper,
        ended=at,
        state=str(data.get("state", "done")),
        words=str(data.get("words", "")),
        answer=str(data.get("answer", "")),
        letters=int(str(data.get("letters") or len(str(data.get("answer", ""))))),
        body=BodyRef.model_validate(data["body"]) if data.get("body") else None,
        outside=data.get("outside") is True,
        private=data.get("private") is True,
        cost_usd=float(cost) if isinstance(cost := data.get("cost_usd"), int | float) else None,
        billing=str(data.get("billing", "")),
    )


def end(  # noqa: PLR0913 - one record's own fields
    repository: "SessionRepository",
    session: str,
    helper: str,
    state: str,
    words: str,
    *,
    answer: str = "",
    outside: bool = False,
    private: bool = False,
    spent: tuple[float | None, str] = (None, ""),
    used: "TurnUse | None" = None,
) -> None:
    """Write down how a helper ended; only the first end counts."""
    data: dict[str, JsonValue] = {"id": helper, "state": state, "words": words[:300]}
    if outside:
        data["outside"] = True
    if private:
        data["private"] = True
    if spent[0] is not None:
        data |= {"cost_usd": spent[0], "billing": spent[1]}
    if used is not None:
        data["used"] = used.model_dump(mode="json")
    with repository.control_writer(session) as writer:
        if answer:
            data["answer"] = answer[:ANSWER]
        if len(answer) > ANSWER:
            data["letters"] = len(answer)
            data["body"] = immutable_body(writer, "helper-answer", answer, control=True).model_dump(mode="json")
        writer.append(ENDED, key=f"{helper}-ended", data=data)


def whole(repository: "SessionRepository", helper: Helper) -> str:
    """All of a helper's answer."""
    if helper.body is None:
        return helper.answer
    ref = helper.body
    [text] = repository.body(helper.session, ref.body_id, expected_hash=ref.body_hash, control=True)
    return str(text)


def known(repository: "SessionRepository", state_dir: Path, session: str) -> list[Helper]:
    """The helpers of a Heinzel, newest first; one that was lost is written down as that, once."""
    helpers = helpers_in(repository.control_read(session).events, session)
    if gone := [key for key, each in helpers.items() if each.ended is None and not at_work(state_dir, session, key)]:
        # A helper writes its end before it lets go of its lock, so the end of one that is gone stands there by now.
        helpers = helpers_in(repository.control_read(session).events, session)
        if lost := [key for key in gone if helpers[key].ended is None]:
            for key in lost:
                end(repository, session, key, "cut-off", LOST)
            helpers = helpers_in(repository.control_read(session).events, session)
    since = datetime.now(UTC) - SHOWN
    return sorted(
        (each for each in helpers.values() if each.ended is None or each.ended >= since),
        key=lambda each: each.started,
        reverse=True,
    )
