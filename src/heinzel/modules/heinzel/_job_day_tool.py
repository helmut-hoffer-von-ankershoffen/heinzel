"""What a Heinzel can do in a chat about what its jobs use: how hard one thinks, and the day of them all (ADR 0203).

Of the day it says how it stands, lowers it and asks for more. Less counts at once. More, no limit or going on today is
a question, and so is all of it once the turn heard words that somebody else may have written: only the person's press
on the card is a yes.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_limit",
    "heinzel.modules.heinzel._job_unread",
    "heinzel.modules.heinzel._said_changes",
]

from typing import TYPE_CHECKING, Annotated, Any, Final, get_args

from pydantic import ConfigDict, Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._job_day import DayAsk, DayLimit, Thinking
from heinzel.modules.heinzel._job_limit import LEAST, ask_day, dollars, limit_of, set_limit
from heinzel.modules.heinzel._job_unread import unmarked
from heinzel.modules.heinzel._said_changes import SAID, one_press
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import JsonValue

    from heinzel.modules.heinzel._session_crud import SessionCrud


THINKING: "Final[JsonValue]" = {
    "type": "string",
    "enum": list(get_args(Thinking)),
    "description": "How hard it thinks in each run. Leave it out unless your person spoke of that, like “use the "
    "thorough one” or “the cheap one will do”; hz chooses by what the job needs.",
}
NEW_THINKING: "Final[JsonValue]" = {
    "type": "string",
    "enum": [*get_args(Thinking), "auto"],
    "description": "How hard it thinks in each run, only if they spoke of that. auto: hz chooses by what it needs.",
}


def named_fields(said: "Mapping[str, JsonValue]", *names: str) -> dict[str, Any]:
    """What `said` names of a job; `auto` is no level, so that hz chooses again."""
    fields = {name: said[name] for name in names if name in said}
    return fields | ({"thinking": None} if fields.get("thinking") == "auto" else {})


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
        self.words = ""
        """What this turn changed, in hz's words; made with the change, for the end of an answer must not fail."""

    def stands(self) -> dict[str, Any]:
        """How the day stands, for the model."""
        return limit_of(self._crud, self._session).model_dump(mode="json", exclude={"went_on", "counted_usd"})

    def change(self, day: Day, name: str, *, heard: bool) -> tuple[str, bool]:
        """Lower what the jobs may use, or ask for the rest; what the model hears, and whether it counts already.

        `name`: of the Heinzel. `heard`: words somebody else may have written are in this turn.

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
            then = "had no limit" if day.no_limit else f"could use {dollars(usd)} a day" if usd is not None else ""
            will_be = " and ".join(filter(None, [then, "would go on today" if go_on else ""]))
            return f"This stands on a card right below your answer. {one_press(f'My jobs {will_be}')}", False
        set_limit(self._crud, self._session, usd)
        self._before = self._before or before
        now = limit_of(self._crud, self._session)
        self.words = _line(name, self._before, now)
        used = f"About {dollars(now.used_usd)} of it is used today, at list prices."
        return f"Done, and it counts at once. {self.words} {used} {SAID}", True


def _line(name: str, before: DayLimit, now: DayLimit) -> str:
    """What is different about the limit of the Heinzel called `name`, in hz's words; empty when nothing is."""
    was, is_now = (dollars(each.usd) if each.usd is not None else "no limit" for each in (before, now))
    if was == is_now:
        return ""
    paused = " They are paused until tomorrow." if now.until is not None else ""
    return f"The jobs of {unmarked(name)} may use {is_now} a day now. Before: {was}.{paused}"
