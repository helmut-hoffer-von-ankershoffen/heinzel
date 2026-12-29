"""Where a run of a job works, how it ended, and hz's own answer in the chat where it has no report (ADR 0194).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_again",
    "heinzel.modules.heinzel._job_turn",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._session_models",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_words",
]

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from heinzel.modules.heinzel._job_again import begins_again
from heinzel.modules.heinzel._job_turn import PACE
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_models import SessionMessage
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_words import reason_of

if TYPE_CHECKING:
    from heinzel.modules.heinzel._folder_commands import Works
    from heinzel.modules.heinzel._job_choice import RunSays
    from heinzel.modules.heinzel._job_models import JobRun, MayFolder
    from heinzel.modules.heinzel._job_tools import JobTools
    from heinzel.modules.heinzel._model_names import RanOn
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._turn_pace import TurnPace
    from heinzel.spec._private_data import DataKind


@dataclass(frozen=True, slots=True)
class At:
    """The folder a run works in."""

    works: "Works"
    may: "MayFolder"
    ends: Callable[[], bool]
    """Whether its process is about to end."""


def not_done(message: SessionMessage, tools: "JobTools", pace: "TurnPace | None" = None) -> str:
    """Why a run that came to its end did not do its job; empty when it did."""
    if message.ending is not None:
        unknown = "" if message.ending == "tokens" else "the AI gave no answer that hz could use"
        why = reason_of(message.ending, pace or PACE, message.problem[:500] or unknown)
        return f"The Heinzel did not finish its report: {why}."
    if nothing := tools.unread.nothing():
        return nothing
    from heinzel.modules.heinzel._job_report import is_stray  # noqa: PLC0415 - the engine is loaded by the run itself

    return f"The Heinzel wrote only “{tools.report.strip()}”, which is no report." if is_stray(tools.report) else ""


@dataclass
class Ended:
    """How a run ended, by the names its record has for it; as it begins, what stays when Ctrl-C ends it."""

    outcome: str = "failed"
    reason: str = "It was stopped"
    report: str = ""
    unread: list[str] = field(default_factory=list[str])
    read: "list[DataKind]" = field(default_factory=list["DataKind"])
    left: list[str] = field(default_factory=list[str])
    limit: str | None = None
    ran_on: "RanOn | None" = None

    def take(self, message: SessionMessage, tools: "JobTools", says: "RunSays", pace: "TurnPace") -> None:
        """What a turn that came to its end leaves."""
        self.report = "\n\n".join(filter(None, [tools.begins, tools.reported()]))
        self.unread, self.read, self.limit = tools.missing(), tools.unread.read(), message.limit
        self.reason = not_done(message, tools, pace)
        self.outcome = "failed" if self.reason else "done"
        says.keep(message.backend_binding, self.ran_on, done=not self.reason)
        self.left = tools.unread.for_the_next(finished=not self.reason and not tools.cut)
        if tools.cut and not self.left:
            self.outcome, self.reason = "partly", tools.cut
        if not self.reason and (whole := tools.unread.left_out(tools.expected)):
            self.outcome, self.reason = "partly", whole


def answer_line(crud: "SessionCrud", session: str, ended: "JobRun") -> None:
    """Answer the run's line in the chat with why it has no report, unless it has an answer."""
    turn, repository, anew = interactive_turn_id(ended.run_id), crud.repository, begins_again(ended)
    why = f"{ended.reason.rstrip('.')}."
    with repository.control_writer(session) as writer:
        events = repository.control_read(session).events
        if any(e.key == turn and e.kind in {"message.replied", "interactive.abandoned"} for e in events):
            return
        if not any(e.key == turn and e.kind == "interactive.started" for e in events):
            writer.append("interactive.started", key=turn, turn=turn, data={"message_id": ended.run_id})
        reply = SessionMessage(
            id="reply-" + hashlib.sha256(ended.run_id.encode()).hexdigest(),
            seq=1,
            turn_id=turn,
            role="assistant",
            text=why if ended.outcome == "skipped" else f"This run did not get done: {why}",
            at=datetime.now(UTC),
            status="completed" if anew else "failed",
        )
        body = immutable_body(writer, "reply", reply.model_dump(mode="json"), control=True)
        writer.append(
            "message.replied",
            key=turn,
            turn=turn,
            data={"message_id": reply.id, **body.model_dump(mode="json")},
        )


__all__ = ["At", "Ended", "answer_line", "not_done"]
