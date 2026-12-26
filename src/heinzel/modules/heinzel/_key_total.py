"""What all Heinzels of one person cost together in a month on a key (ADR 0202).

Every request a key pays for is written down here before it is sent, as the most it can cost, and again when its price
is known. So the sum also holds for a request that never ended, for one in another process at the same moment, and
for a Heinzel that is gone. It is this computer's sum: a key that is used on another one as well counts there.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from datetime import datetime
from typing import TYPE_CHECKING, Final, cast

from pydantic import JsonValue

from heinzel import HeinzelError, SessionEvent

if TYPE_CHECKING:
    from heinzel import SessionStore
    from heinzel.modules.heinzel._session_protocol import SessionRepository

ASKED: Final = "key.asked"
PAID: Final = "key.paid"


def running(before: dict[str, JsonValue], event: SessionEvent) -> dict[str, JsonValue]:
    """The sum after `event`, with what each request without a price can have cost at most."""
    usd = event.data.get("usd")
    if event.kind not in {ASKED, PAID} or event.key is None or not isinstance(usd, int | float):
        return before
    unknown = dict(cast("dict[str, float]", before.get("open") or {}))
    total = float(cast("float", before.get("usd") or 0)) + usd
    if event.kind == ASKED:
        unknown[event.key] = usd
    else:
        total -= unknown.pop(event.key, 0)
    return {"usd": round(total, 9), "open": cast("JsonValue", unknown)}


class KeyTotal:
    """The month's sum over all Heinzels, one journal for each month."""

    def __init__(self, repository: "SessionRepository") -> None:
        """Keep it beside the owner's other journals; nothing is created before the first request."""
        self._repository = repository

    def _store(self) -> "SessionStore":
        return self._repository.owner_store("key-costs", running, "key-costs-v1")

    def spent(self, month: datetime) -> float:
        """What they cost in the month that began then, in US dollars.

        Raises:
            HeinzelError: If the sum can't be read.
        """
        head = next((each for each in self._store().heads() if each.session == _name(month)), None)
        if head is None:
            return 0.0
        if head.problem:
            msg = "What your Heinzels cost this month can't be read; its journal needs repair"
            raise HeinzelError(msg)
        return float(cast("float", head.projection.get("usd") or 0))

    def ask(self, month: datetime, request: str, most: float, limit: float, whose: dict[str, str]) -> bool:
        """Write down a request that may cost `most`; False, and nothing written, when `limit` is reached.

        Two Heinzels that ask at the same moment do it one after the other, so they can't pass the limit together.
        """
        with self._store().writer(_name(month), wait=True) as writer:
            if self.spent(month) >= limit:
                return False
            writer.append(ASKED, key=request, data={**whose, "usd": most})
        return True

    def paid(self, month: datetime, request: str, usd: float) -> None:
        """The price of `request` is known now."""
        with self._store().writer(_name(month), wait=True) as writer:
            writer.append(PAID, key=request, data={"usd": usd})


def _name(month: datetime) -> str:
    return f"month-{month:%Y-%m}"
