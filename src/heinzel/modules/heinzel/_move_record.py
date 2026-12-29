"""A Heinzel's record goes on in another workspace: the same entries, numbers and times, in its own chain (ADR 0225).

What arrives stays byte for byte beside it. From it the new home writes the record it goes on with: the owner is the one
of this workspace, and what holds only where it was written, such as a yes, leaves an empty line in its place, so that
every number still leads to the same entry. One that comes back finds the record it left behind and goes on below it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import hashlib
import os
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Final, cast

from heinzel import HeinzelError, SessionEvent, SessionRead
from heinzel.modules.heinzel._move_marks import LEFT
from heinzel.services.session._session_io import child, directory, encoded, open_file, scan
from heinzel.services.session._session_lines import MAX_LINE

if TYPE_CHECKING:
    from pydantic import JsonValue

SPINE: Final = "session.jsonl"
COMES: Final = frozenset(
    {
        "session.created",
        "profile.updated",
        "agent.schedule-failed",
        "artifact.removed",
        "artifact.saved",
        "artifact.value",
        "draft.workflow-message",
        "dream.ended",
        "dream.undone",
        "files.back",
        "files.made",
        "files.undone",
        "heinzel.retired",
        "heinzel.restored",
        "heinzel.asked",
        "heinzel.answered",
        "heinzel.access-taken",
        "heinzel.moved",
        "heinzel.moved-decided",
        "crew.did",
        "crew.tagged",
        "message.accepted",
        "message.replied",
        "message.about",
        "message.beside",
        "interactive.abandoned",
        "interactive.checkpoint",
        "interactive.context",
        "interactive.said",
        "interactive.started",
        "interactive.stop",
        "interactive.summary",
        "interactive.summary-line",
        "interactive.skill-tool",
        "interactive.tool",
        "interactive.went-on",
        "job.asked",
        "job.ended",
        "job.limit",
        "job.limit-asked",
        "job.paused",
        "job.removed",
        "job.resumed",
        "job.role",
        "job.saved",
        "job.started",
        "job.told",
        "job.used",
        "job.went-on",
        "own.asked",
        "own.began",
        "own.dropped",
        "own.saved",
        "own.switched",
        "mood.said",
        "mood.thanked",
        "alert.allowed",
        "alert.ended",
        "data.answered",
        "data.asked",
        "data.kept-in",
        "data.missed",
        "data.read",
        "data.taken-back",
        "job.kept",
        "outside.heard",
        "outside.wanted",
        "pictures.found",
        "pictures.shown",
        "search.answered",
        "search.asked",
        "search.done",
        "search.not-made",
        "search.sent",
        "talk.asked",
        "talk.length",
        "talk.model",
        "talk.rewind-undone",
        "talk.rewound",
        "thing.came",
        "thing.gone",
        "thing.named",
        "thing.noted",
        "helper.checkpoint",
        "helper.ended",
        "helper.ran",
        "helper.started",
        "helper.step",
        "helper.stop",
        "helper.told",
        "skill.by-itself",
        "skill.draft",
        "skill.wrote",
        "question.asked",
        "web.only",
        "web.read",
        LEFT,
    }
)
"""The records that come along. Any other leaves an empty line: a kind this list doesn't know may be a yes."""
STAYS: Final = {
    "a yes, a proposal for one, or what was done with it": """
        agent.proposed agent.schedule-declined agent.schedule-paused agent.schedule-proposed approval.issued
        check-in.declined connected.proposed connected.revoked connected-set.proposed connected-set.reviewed
        connected-set.revoked contract.proposed draft.* interactive.proposed job.folder-told job.model.asked
        model.grant-proposed notification.* outside.asked playbook.draft-requested
        playbook.previewed profile.asked profile.proposed schedule.*
        schedule-suggestion.proposed scheduled-notification.* skill.asked skill.sharing
        source-set-suggestion.proposed source-suggestion.proposed""",
    "what was read for it with such a yes": """
        connected-set-input.observed connected-set-input.started input-item.observed input-snapshot.observed""",
    "about this computer: its AI and what that cost, its documents, its Heinzels, the place a chat was held in, "
    "which text of the files in a folder given here counts, "
    "what it did in the calendar and the files connected here": """
        ai.asked ai.billed artifact.associated chat.place-switched crew.undo-asked crew.undo-offered hand.*
        instructions.*
        interactive.had interactive.had-words job.instead job.run-handed message.place-first place.forgotten place.set
        model.ledger-initialized model.reserved skill.undo-asked
        subscription.slot""",
}
"""What a move leaves behind, by its reason. A test holds each kind hz writes to one of the two lists."""
_CHANGED: Final = (
    "The record this Heinzel left there was changed since, so it can't go on below it. It stays where it is"
)


def owner_of(events: Iterable[SessionEvent]) -> str:
    """Whose record this is, as its first entry says.

    Raises:
        HeinzelError: If it does not say so.
    """
    first = next(iter(events), None)
    owner = first.data.get("owner_id") if first is not None and first.kind == "session.created" else None
    if not isinstance(owner, str) or not owner:
        msg = "This is no whole record of a Heinzel"
        raise HeinzelError(msg)
    return owner


def read_whole(folder: Path) -> SessionRead:
    """The record in this folder, checked from its first entry to its last.

    Raises:
        HeinzelError: If anything of it is not as it was written.
    """
    with directory(folder) as inside:
        read = scan(inside)
    if read.problem or not read.events or raw_of(folder).count(b"\n") != len(read.events):
        msg = "The record of this Heinzel did not arrive as it was written"
        raise HeinzelError(msg)
    return read


def as_here(event: SessionEvent, was: str, now: str) -> SessionEvent:
    """One entry as it stands in the record of this workspace; the chain is not in it yet."""
    if event.kind not in COMES:
        return event.model_copy(update={"kind": LEFT, "key": None, "data": {"kind": event.kind}, "prev": None})
    data = {
        name: now if name in {"owner", "owner_id"} and value == was else value for name, value in event.data.items()
    }
    return event.model_copy(update={"data": data, "prev": None})


def goes_on_with(here: Sequence[SessionEvent], came: Sequence[SessionEvent], was: str, now: str) -> list[SessionEvent]:
    """The entries that are new here, for a record that begins or goes on below `here`.

    Raises:
        HeinzelError: If what stands here is not the beginning of what came.
    """
    wanted = [as_here(each, was, now) for each in came]
    if len(here) > len(wanted) or any(
        as_here(mine, now, now) != theirs for mine, theirs in zip(here, wanted, strict=False)
    ):
        raise HeinzelError(_CHANGED)
    return wanted[len(here) :]


def write_beside(before: bytes, last: str | None, new: Sequence[SessionEvent], beside: Path) -> None:
    """Write the whole record as it will stand here into the file `beside`; `last`: the hash it goes on from.

    Raises:
        HeinzelError: If an entry is too long.
    """
    lines = [before]
    for each in new:
        line = encoded(cast("JsonValue", each.model_copy(update={"prev": last}).model_dump(mode="json")))
        if len(line) > MAX_LINE:
            msg = "An entry of this record is too long"
            raise HeinzelError(msg)
        last = hashlib.sha256(line).hexdigest()
        lines.append(line)
    descriptor = os.open(beside, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.writelines(lines)
        handle.flush()
        os.fsync(handle.fileno())


def raw_of(folder: Path) -> bytes:
    """The bytes of the record in this folder, up to its last whole line; none when it has none."""
    try:
        with directory(folder) as inside:
            descriptor = open_file(inside, SPINE, os.O_RDONLY)
    except FileNotFoundError:
        return b""
    with os.fdopen(descriptor, "rb") as handle:
        raw = handle.read()
    return raw[: raw.rfind(b"\n") + 1]  # what a cut left after it was never confirmed to anybody


def put_in_place(beside: Path, store: Path, session: str) -> None:
    """Let the record written beside be the one of this Heinzel, at one stroke; the caller holds its lock.

    Who reads meanwhile reads the old one. Done before, it changes nothing.
    """
    with directory(store) as root, child(root, session, create=True) as folder:
        with contextlib.suppress(FileNotFoundError):
            os.replace(beside, SPINE, dst_dir_fd=folder)
        os.fsync(folder)


__all__ = [
    "COMES",
    "SPINE",
    "STAYS",
    "as_here",
    "goes_on_with",
    "owner_of",
    "put_in_place",
    "raw_of",
    "read_whole",
    "write_beside",
]
