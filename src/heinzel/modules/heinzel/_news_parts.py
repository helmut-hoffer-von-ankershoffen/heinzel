"""Which parts of a Heinzel a record is about, so that a window reads only those anew (`_heinzel_news`).

Every record of every Heinzel goes through here on its way out of the journal. One whose kind is not in the table is
told with all parts: a new kind costs a few reads until somebody writes it down, and never an old figure.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Final

from heinzel.services.core._heinzel_news import tell

if TYPE_CHECKING:
    import sqlite3

PARTS: Final = (
    *("self", "jobs", "asks", "changes", "own", "talk", "level", "folders", "data", "places", "alerts", "topics"),
    *("notes", "skills", "todo", "mind", "made", "chat", "crew", "calendar", "cost"),
    "settings",
)
"""All there are. `self` is what the row of the list has: name, look, mood, state, what it does and what waits.

`cost` is told by the ledger of what the AI used (`heinzel.modules.ai._usage`), once the entry stands in it.
`settings` is told by hz's own settings (`heinzel.modules.system.config`), for no one Heinzel."""

QUIET: Final[tuple[str, ...]] = ()
"""Nothing a window shows by itself: it comes with the end of the answer, or is only counted."""

QUIET_STORES: Final = frozenset({"budget", "subscription", "draft-targets", "key-costs", "web-searches"})
"""Whole stores that only count. The catalog is not among them: whoever is new there says so in its own journal."""

_ASKED: Final = ("self", "asks")
_ANSWERED: Final = ("self", "jobs", "asks", "changes")
_SAID: Final = ("self", "chat")
_JOB: Final = ("self", "jobs", "changes")
_RUN: Final = ("self", "jobs", "made")
_OWN: Final = ("own", "changes")
_PROPOSED: Final = ("self", "chat")
_REWOUND: Final = ("self", "jobs", "asks", "changes", "talk", "folders", "made", "chat")
_HAND: Final = ("self", "chat", "calendar")

KINDS: Final[Mapping[str, tuple[str, ...]]] = {
    # Who it is -------------------------------------------------------------------------------------------------------
    "creation.reserved": QUIET,  # `session.created` says it once there is something to read
    "creation.deleting": QUIET,  # the catalog's journal names no Heinzel, so `tell_gone` says which one
    "creation.deleted": QUIET,
    "session.created": ("self",),
    "profile.updated": ("self", "changes", "level"),
    "profile.proposed": _PROPOSED,
    "heinzel.retired": ("self", "jobs", "asks", "changes", "own", "data", "alerts", "topics", "crew", "calendar"),
    "heinzel.restored": ("self", "jobs", "asks", "changes", "own", "data", "alerts", "topics", "crew", "calendar"),
    "mood.said": ("self",),
    "mood.thanked": ("self", "chat"),
    # What is said ----------------------------------------------------------------------------------------------------
    "message.accepted": _SAID,
    "message.replied": _SAID,
    "message.about": QUIET,  # beside the message, before it is accepted
    "message.beside": QUIET,
    "message.place-first": QUIET,
    "interactive.started": ("self",),
    "interactive.abandoned": _SAID,
    "interactive.stop": _SAID,
    "interactive.went-on": _SAID,
    "interactive.checkpoint": QUIET,  # copies of a turn that is not over
    "interactive.context": QUIET,
    "interactive.tool": QUIET,
    "interactive.said": QUIET,
    "pictures.shown": ("chat",),
    "interactive.had": QUIET,  # what an answer had in mind is read when it is opened
    "interactive.had-words": QUIET,
    "interactive.skill-tool": QUIET,
    "interactive.proposed": _PROPOSED,
    "interactive.summary": ("talk",),
    "interactive.summary-line": ("talk",),
    "question.asked": _PROPOSED,
    "helper.started": QUIET,  # the answer that waits for its helpers shows them itself
    "helper.step": QUIET,
    "helper.ran": QUIET,
    "helper.checkpoint": QUIET,
    "helper.ended": QUIET,
    "helper.stop": QUIET,
    "helper.told": QUIET,
    # How it talks ----------------------------------------------------------------------------------------------------
    "talk.length": ("talk",),
    "talk.rewound": _REWOUND,
    "talk.rewind-undone": _REWOUND,
    "talk.model": ("talk", "level", "changes"),
    "talk.asked": _ASKED,
    "chat.place-switched": ("places",),
    # Its jobs --------------------------------------------------------------------------------------------------------
    "job.role": ("self", "jobs", "changes"),
    "job.saved": _JOB,
    "job.paused": _JOB,
    "job.resumed": _JOB,
    "job.removed": _JOB,
    "job.started": _RUN,
    "job.ended": _RUN,
    "job.told": QUIET,
    "job.kept": ("jobs",),
    "job.run-handed": ("jobs",),
    "job.folder-told": ("jobs", "asks"),
    "job.instead": ("jobs", "level"),
    "job.model.asked": ("jobs", "level"),
    "place.set": ("jobs", "changes"),
    "place.forgotten": ("jobs", "changes"),
    "job.used": QUIET,  # the end of the run says what it used
    "job.went-on": ("self", "jobs"),
    "job.limit": ("jobs", "changes"),
    "job.limit-asked": _ASKED,
    "job.asked": _ASKED,
    "heinzel.asked": _ASKED,
    "heinzel.answered": _ANSWERED,
    "heinzel.access-taken": ("self", "jobs", "asks", "changes", "data"),
    "ai.asked": QUIET,
    "ai.billed": QUIET,
    # What it does by itself ------------------------------------------------------------------------------------------
    "own.saved": _OWN,
    "own.dropped": _OWN,
    "own.switched": _OWN,
    "own.began": ("self", "own"),
    "own.asked": _ASKED,
    "dream.ended": ("self", "mind", "notes"),
    "dream.undone": ("mind", "notes"),
    # What it may use -------------------------------------------------------------------------------------------------
    "data.asked": ("self", "chat", "data"),
    "data.answered": ("self", "chat", "data"),
    "data.taken-back": ("data",),
    "data.kept-in": ("data",),
    "data.missed": ("self", "chat", "data"),
    "data.read": QUIET,
    "outside.heard": QUIET,
    "web.read": QUIET,
    "web.only": QUIET,
    "search.asked": ("self", "chat"),
    "search.answered": ("self", "chat"),
    "search.done": QUIET,
    "skill.asked": _ASKED,
    "outside.asked": _ASKED,
    "profile.asked": _ASKED,
    "skill.wrote": ("skills", "changes", "chat"),
    "skill.by-itself": ("skills",),
    "skill.undo-asked": QUIET,
    "instructions.heard": ("mind", "chat"),
    "instructions.noticed": ("mind", "chat"),
    "instructions.off": ("mind",),
    "instructions.taken": ("mind", "chat"),
    "instructions.text": QUIET,
    "outside.wanted": ("asks",),
    "alert.allowed": ("alerts", "topics", "changes"),
    "alert.ended": ("alerts", "topics", "changes"),
    # What it has and makes -------------------------------------------------------------------------------------------
    "thing.came": ("folders", "chat"),
    "thing.noted": ("folders", "chat"),
    "thing.named": ("folders", "chat"),
    "thing.gone": ("folders", "chat"),
    "files.made": ("made", "chat"),
    "files.undone": ("made", "chat"),
    "files.back": ("made", "chat"),
    "hand.did": _HAND,
    "hand.suggested": _HAND,
    "hand.said": QUIET,  # the answer has told of it
    "hand.answered": _HAND,
    "hand.step": QUIET,  # each of them ends with one of the others
    "hand.undone": _HAND,
    "hand.unsure": _HAND,
    "artifact.saved": ("made", "changes"),
    "artifact.removed": ("made", "changes"),
    "artifact.value": ("made",),
    # With the others -------------------------------------------------------------------------------------------------
    "crew.did": ("changes",),
    "crew.tagged": ("changes",),  # its page tells the tags
    "crew.undo-offered": ("changes",),
    "crew.undo-asked": QUIET,
    "message.written": ("crew", "topics"),
    "message.moved": ("crew", "topics"),
    "heinzel.moved-decided": ("self", "jobs", "own", "data", "folders", "alerts", "crew"),
    "message.reached": ("crew", "topics"),
    "message.woke": ("crew",),
    "message.slept": ("crew",),
    "message.held": ("crew",),
    "message.told-back": QUIET,
    "message.carried": QUIET,
    "task.given": ("crew",),
    "task.said": ("crew",),
    "task.began": ("crew",),
    "task.ended": ("crew",),
    "task.held": ("crew",),
    "task.stopped": ("crew",),
    "agent.hears": ("crew",),
    "agent.away": ("crew",),
    "agent.back": ("crew",),
    # Contracts, schedules and drafts of before the jobs: they stand in the chat and count as what waits --------------
    "contract.proposed": _PROPOSED,
    "schedule.proposed": _PROPOSED,
    "schedule.activated": _PROPOSED,
    "schedule.pause": _PROPOSED,
    "schedule.resume": _PROPOSED,
    "check-in.declined": _PROPOSED,
    "agent.proposed": _PROPOSED,
    "agent.contract-accepted": _PROPOSED,
    "agent.schedule-proposed": _PROPOSED,
    "agent.schedule-approved": _PROPOSED,
    "agent.schedule-declined": _PROPOSED,
    "agent.schedule-paused": _PROPOSED,
    "agent.schedule-failed": _PROPOSED,
    "approval.issued": ("self",),
    "artifact.associated": ("made",),
    "skill.draft": _PROPOSED,
    "skill.sharing": _PROPOSED,
    "connected.proposed": _PROPOSED,
    "connected.approved": _PROPOSED,
    "connected.revoked": _PROPOSED,
    "connected-set.proposed": _PROPOSED,
    "connected-set.reviewed": _PROPOSED,
    "connected-set.approved": _PROPOSED,
    "connected-set.revoked": _PROPOSED,
    "connected-set-input.started": QUIET,
    "connected-set-input.observed": QUIET,
    "input-item.observed": QUIET,
    "input-snapshot.observed": QUIET,
    "model.grant-proposed": _PROPOSED,
    "model.grant-approved": _PROPOSED,
    "model.ledger-initialized": QUIET,
    "model.reserved": QUIET,
    "notification.proposed": _PROPOSED,
    "notification.approved": _PROPOSED,
    "notification.attempted": QUIET,
    "notification.recorded": _PROPOSED,
    "notification.uncertain": _PROPOSED,
    "scheduled-notification.attempted": QUIET,
    "scheduled-notification.abandoned": _PROPOSED,
    "scheduled-notification.recorded": _PROPOSED,
    "playbook.previewed": _PROPOSED,
    "playbook.draft-requested": _PROPOSED,
    "schedule-suggestion.proposed": _PROPOSED,
    "source-suggestion.proposed": _PROPOSED,
    "source-set-suggestion.proposed": _PROPOSED,
    "subscription.slot": QUIET,
    "draft.workflow-message": _PROPOSED,
    "draft.published": _PROPOSED,
    "draft.share-approved": _PROPOSED,
    "draft.activated": _PROPOSED,
    "draft.paused": _PROPOSED,
    "draft.revoked": _PROPOSED,
    "draft.publication-proposed": _PROPOSED,
    "draft.share-proposed": _PROPOSED,
    "draft.release-observed": _PROPOSED,
    "draft.append-attempted": _PROPOSED,
    "draft.append-acknowledged": _PROPOSED,
    "draft.append-uncertain": _PROPOSED,
    "draft.review-notice-attempted": _PROPOSED,
    "draft.review-notice-acknowledged": _PROPOSED,
    "draft.review-notice-uncertain": _PROPOSED,
    "draft.share-attempted": _PROPOSED,
    "draft.share-acknowledged": _PROPOSED,
    "draft.share-uncertain": _PROPOSED,
    "draft.confirmation-notice-attempted": _PROPOSED,
    "draft.confirmation-notice-acknowledged": _PROPOSED,
    "draft.confirmation-notice-uncertain": _PROPOSED,
    "draft.target-held": _PROPOSED,
    "draft.target-set-aside": _PROPOSED,
    "draft.budget-held": QUIET,
    "draft.feed-page": QUIET,
    "draft.poll-started": QUIET,
    "draft.release-reserved": QUIET,
    "draft.target-intent": QUIET,
    "draft.target-settled": QUIET,
}
"""Every kind that hz writes, with what a window then reads anew. `heinzel_news_told_test.py` holds it to the source."""


def parts_of(kind: str) -> tuple[str, ...]:
    """What a record of this kind is about; all there is for one that nobody has written down yet."""
    return KINDS.get(kind, PARTS)


def tell_record(root: Path, session: str, kind: str) -> None:
    """Say that this record stands in the journal of a Heinzel, or in one that belongs to no one of them."""
    if parts := parts_of(kind):
        tell(root, session if session.startswith("hz-") else "", *parts)


def tell_gone(root: Path, session: str) -> None:
    """Say that a Heinzel is deleted for good: once when it begins, once when nothing of it is left to read."""
    tell(root, session, "self", "crew")


def tell_pages(root: Path, sessions: Iterable[str]) -> None:
    """Say that notes changed, the pages of these Heinzels among them; with none it is about the notes alone."""
    for session in sessions:
        tell(root, session, "self", "notes", "todo", "mind", "topics")
    tell(root, "", "notes", "topics")


def shelf_sign(db: "sqlite3.Connection") -> tuple[object, ...]:
    """What a window shows of the skills. Without `seen`, which each look writes: looking twice is no change."""
    rows = (
        "SELECT id, name, state, version, print, about, writer, at, source, gone, was FROM skills ORDER BY id",
        "SELECT skill, heinzel FROM off ORDER BY skill, heinzel",
        "SELECT skill, went, COUNT(*), MAX(number) FROM uses GROUP BY skill, went ORDER BY skill, went",
    )
    return tuple(row for each in rows for row in (each, *db.execute(each)))


def tell_shelf(root: Path) -> None:
    """Say that the skills changed."""
    tell(root, "", "skills")


__all__ = [
    "KINDS",
    "PARTS",
    "QUIET_STORES",
    "parts_of",
    "shelf_sign",
    "tell_gone",
    "tell_pages",
    "tell_record",
    "tell_shelf",
]
