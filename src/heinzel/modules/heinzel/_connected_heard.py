"""What came into a turn beside the guarded operations, and may hold words somebody else has written.

An approved connected read asks no operation, so their guard does not see it (ADR 0193). A shared page or text comes as
a message of the person (ADR 0183), and so does the text of a chat link, which anybody may have written (ADR 0170): the
app sends it at once, under an id of its own. What the turn hears counts the same: a Heinzel does not change itself at
once on what a calendar entry or a page says (ADR 0198).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._data_journal",
]

from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._data_journal import note_stranger
from heinzel.services.session._data_heard import note_stranger as tell_rights
from heinzel.spec._private_data import KIND_OF_CAPABILITY

if TYPE_CHECKING:
    from heinzel import SessionEvent
    from heinzel.modules.heinzel._connected_read_set_approvals import ConnectedReadSetApprovals
    from heinzel.modules.heinzel._data_rights import TurnDataRights
    from heinzel.modules.heinzel._job_tools import JobTools
    from heinzel.modules.heinzel._session_protocol import SessionRepository

FROM_FILES: Final = "files"
"""The word for what came in a file or a folder its person gave the Heinzel themselves; it is no capability."""


def passed_on(accepted: "SessionEvent") -> bool:
    """Whether the person did not type this message: a page or text shared from a device, or the text of a chat link."""
    key = accepted.key or ""
    return key.startswith("message-link-") or (
        accepted.data.get("origin") == "web-device" and key.startswith("message-share-")
    )


def capability_of(approvals: "ConnectedReadSetApprovals", session: str, handle: str) -> str:
    """What the approved entry `handle` reads; empty when there is no such entry, and then nothing is read."""
    entries = approvals.approved(session).proposal.entries
    return next((each.terms.capability for each in entries if each.handle == handle), "")


def note_connected(  # noqa: PLR0913 - one turn, what it may read and what it can change
    repository: "SessionRepository",
    session: str,
    turn: str,
    capability: str,
    *,
    rights: "TurnDataRights | None",
    tools: "JobTools | None",
) -> None:
    """Record that the turn heard a provider, also in an error, before the model is told."""
    if tools is not None:
        tools.hears_a_stranger()
    # What stands in a file its person gave it is no reason to keep it from the folder they gave as well (ADR 0224).
    given = capability == FROM_FILES
    where, capability = (FROM_FILES, "documents") if given else ("plugin", capability)
    if rights is None:
        note_stranger(repository, session, turn, where)
        return
    if (kind := KIND_OF_CAPABILITY.get(capability)) is not None:
        rights.note_read(kind)
    tell_rights(rights, where)
