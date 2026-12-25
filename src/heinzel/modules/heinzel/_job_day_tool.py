"""What a Heinzel can do in a chat about the day of its jobs: say how it stands, lower it, ask for more (ADR 0203).

Less counts at once. More, no limit or going on today is a question, and so is all of it once the turn heard words that
somebody else may have written: only the person's press on the card is a yes.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._job_day", "heinzel.modules.heinzel._job_limit"]

from typing import TYPE_CHECKING, Annotated, Any

from pydantic import ConfigDict, Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._job_day import DayAsk, DayLimit
from heinzel.modules.heinzel._job_limit import LEAST, ask_day, dollars, limit_of, set_limit
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.modules.heinzel._session_crud import SessionCrud


class Day(BaseModel):
    """What the model says about the day."""

    model_config = ConfigDict(extra="forbid")

    usd: Annotated[float, Field(ge=LEAST, le=1000, allow_inf_nan=False)] | None = None
    no_limit: bool = False
    go_on: bool = False


def day_tool() -> "dict[str, JsonValue]":
    """How the model sees it."""
    return {
        "name": "day_limit",
        "description": "What all your own jobs together may use in a day; then they pause until tomorrow. Only when "
        "your person speaks of money or a limit, or lets paused jobs go on. Less counts at once; anything else is a "
        "card your person presses. To use nothing at all, pause your jobs with job_change.",
        "schema": {
            "type": "object",
            "properties": {
                "usd": {"type": "number", "minimum": LEAST, "description": "US dollars a day."},
                "no_limit": {"type": "boolean", "description": "true: they may use as much as they need."},
                "go_on": {
                    "type": "boolean",
                    "description": "true: they go on today although the limit is reached.",
                },
            },
            "additionalProperties": False,
        },
    }


class DayTool:
    """The day of one Heinzel's jobs, in one turn."""

    def __init__(self, crud: "SessionCrud", session: str) -> None:
        """Keep whose day it is."""
        self._crud, self._session = crud, session
        self._before: DayLimit | None = None

    def stands(self) -> dict[str, Any]:
        """How the day stands, for the model."""
        return limit_of(self._crud, self._session).model_dump(mode="json", exclude={"went_on", "counted_usd"})

    def change(self, day: Day, *, heard: bool) -> tuple[str, bool]:
        """Lower what the jobs may use, or ask for the rest; what the model hears, and whether it counts already.

        `heard`: words somebody else may have written are in this turn.

        Raises:
            HeinzelError: If nothing would change.
        """
        before = limit_of(self._crud, self._session)
        go_on, usd = day.go_on and before.until is not None, None if day.no_limit else day.usd
        lowers = usd is not None and (before.usd is None or usd < before.usd)
        if not go_on and (before.usd is None if day.no_limit else usd in {None, before.usd}):
            msg = "Nothing would change: job_list says how the day stands"
            raise HeinzelError(msg)
        if go_on or not lowers or heard:
            asked = DayAsk(usd=usd, no_limit=day.no_limit, go_on=go_on)
            ask_day(self._crud, self._session, asked, after_reading=heard)
            waits = (
                "Nothing has changed yet: this stands on a card right below your answer and counts once your person "
                "presses its button. Say so in one short sentence."
            )
            return waits, False
        set_limit(self._crud, self._session, usd)
        self._before = self._before or before
        now = limit_of(self._crud, self._session)
        stands = "your jobs are paused until tomorrow" if now.until is not None else "your jobs run at their times"
        used = f"about {dollars(now.used_usd)} used today at list prices"
        return f"It counts at once: at most {dollars(now.usd or 0)} a day, {used}, and {stands}.", True

    def words(self) -> str:
        """What this turn changed about the limit, in hz's words; empty when nothing."""
        if (before := self._before) is None:
            return ""
        now = limit_of(self._crud, self._session)
        was, is_now = (dollars(each.usd) if each.usd is not None else "no limit" for each in (before, now))
        return f"Its jobs may use in a day: {is_now}. Before: {was}." if was != is_now else ""
