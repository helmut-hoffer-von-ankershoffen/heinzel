"""How often hz asked a search service this month, on this computer (ADR 0226).

A search is written down before it goes out, so the number also holds for one that never ended, for another process at
the same moment, and after a restart. It is hz's own number: what the service says is only ever less. No word of a
search stands here.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import secrets
from datetime import datetime
from typing import TYPE_CHECKING, Final, cast

from pydantic import JsonValue

from heinzel import HeinzelError, SessionEvent

if TYPE_CHECKING:
    from heinzel import SessionStore
    from heinzel.modules.heinzel._session_protocol import SessionRepository

ASKED: Final = "search.sent"
BACK: Final = "search.not-made"


def counted(before: dict[str, JsonValue], event: SessionEvent) -> dict[str, JsonValue]:
    """The number of each service after `event`."""
    service = event.data.get("service")
    if event.kind not in {ASKED, BACK} or not isinstance(service, str):
        return before
    now = dict(cast("dict[str, int]", before.get("asked") or {}))
    now[service] = max(0, now.get(service, 0) + (1 if event.kind == ASKED else -1))
    return {"asked": cast("JsonValue", now)}


class SearchCount:
    """The month's searches of every service, one journal for each month."""

    def __init__(self, repository: "SessionRepository") -> None:
        """Keep it beside the owner's other journals; nothing is created before the first search."""
        self._repository = repository

    def _store(self) -> "SessionStore":
        return self._repository.owner_store("web-searches", counted, "web-searches-v1")

    def used(self, month: datetime, service: str) -> int:
        """How often hz asked `service` in the month that began then.

        Raises:
            HeinzelError: If the number can't be read: then nothing goes out.
        """
        head = next((each for each in self._store().heads() if each.session == _name(month)), None)
        if head is None:
            return 0
        if head.problem:
            msg = "hz can't read how often it searched this month; that record needs repair"
            raise HeinzelError(msg)
        return cast("dict[str, int]", head.projection.get("asked") or {}).get(service, 0)

    def ask(self, month: datetime, service: str, most: int) -> bool:
        """Write down that a search goes out; False, and nothing written, when `most` is reached.

        Two that ask at the same moment do it one after the other, so they can't pass it together.
        """
        with self._store().writer(_name(month), wait=True) as writer:
            if self.used(month, service) >= most:
                return False
            writer.append(ASKED, key=secrets.token_hex(16), data={"service": service})
        return True

    def back(self, month: datetime, service: str) -> None:
        """The search that was written down last was not made after all."""
        with self._store().writer(_name(month), wait=True) as writer:
            writer.append(BACK, key=secrets.token_hex(16), data={"service": service})


def _name(month: datetime) -> str:
    return f"month-{month:%Y-%m}"
