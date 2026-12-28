"""How a person ends an hour of reading in words: “stop reading my mail” (ADR 0193).

Ending it needs no press: whoever asks for it, the Heinzel can only do less afterwards. It ends an hour alone. An Always
also carries work that nobody watches, so only its person takes that back, on the Heinzel's page.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._data_hour",
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._data_rights",
    "heinzel.modules.heinzel._session_crud",
]

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

from heinzel import CurrentUser, Kernel
from heinzel.kernel import ChatToolError
from heinzel.modules.heinzel._data_hour import hours
from heinzel.modules.heinzel._data_journal import WORDS, always_since, take_back
from heinzel.modules.heinzel._data_rights import READS
from heinzel.modules.heinzel._job_place_tools import PlaceTool
from heinzel.modules.heinzel._session_crud import SessionCrud

if TYPE_CHECKING:
    from heinzel.spec._private_data import DataKind

NAME: Final = "stop_reading"
_SAYS: Final = (
    "End that you may read a kind of your person's data in this chat. Use it when they say you should stop reading it, "
    "like “stop reading my mail”."
)


def stops(kernel: Kernel, session: str) -> PlaceTool:
    """The tool for the chat of `session`."""

    def stop(kind: object) -> str:
        wanted: DataKind | None = next((known for known in WORDS if known == kind), None)
        if wanted is None:
            msg = f"kind is one of {', '.join(WORDS)}"
            raise ChatToolError(msg)
        crud, data = kernel.resolve(SessionCrud), WORDS[wanted]
        with kernel.resolve(CurrentUser).local_read(READS):
            events, now = crud.repository.control_read(session).events, datetime.now(UTC)
            if wanted in always_since(events):
                return (
                    f"Not ended: they said Always for their {data}. Only they take that back, on your page under What "
                    "it may use. Say so in one short sentence."
                )
            if wanted not in hours(events, now):
                return f"You may not read their {data} now without asking, so there is nothing to end. Say so."
            take_back(crud.repository, session, wanted, now)
        return (
            f"Ended: from now on you ask again before you read their {data}. What you read before stays in this chat."
        )

    takes = {"kind": {"type": "string", "enum": [*WORDS], "description": "Which data."}}
    return PlaceTool(NAME, _SAYS, takes, stop, read_only=False)


__all__ = ["NAME", "stops"]
