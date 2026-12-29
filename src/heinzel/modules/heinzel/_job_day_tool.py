"""What a Heinzel can do in a chat about what its jobs use: how hard one thinks, and the day of them all (ADR 0203).

Of the day it says how it stands, lowers it and asks for more. Less counts at once. More, no limit or going on today is
a question, and so is all of it once the turn heard words that somebody else may have written: only the person's press
on the card is a yes.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_limit",
    "heinzel.modules.heinzel._job_model",
    "heinzel.modules.heinzel._job_unread",
    "heinzel.modules.heinzel._said_changes",
    "heinzel.modules.heinzel._said_language",
]

from functools import partial
from typing import TYPE_CHECKING, Annotated, Any, Final, get_args

from pydantic import ConfigDict, Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._job_day import DayAsk, DayLimit, Thinking
from heinzel.modules.heinzel._job_limit import LEAST, ask_day, dollars, is_chosen, limit_of, set_limit
from heinzel.modules.heinzel._job_model import one_of_both
from heinzel.modules.heinzel._job_unread import unmarked
from heinzel.modules.heinzel._said_changes import SAID_FOR_GOOD, one_press, within
from heinzel.modules.heinzel._said_language import language_of, say, spoken_as, times
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from pydantic import JsonValue

    from heinzel.modules.heinzel._session_crud import SessionCrud


THINKING: Final["JsonValue"] = {
    "type": "string",
    "enum": list(get_args(Thinking)),
    "description": "How hard it thinks in each run. Leave it out unless your person spoke of that, like “use the "
    "thorough one” or “the cheap one will do”; hz chooses by what the job needs.",
}
NEW_THINKING: Final["JsonValue"] = {
    "type": "string",
    "enum": [*get_args(Thinking), "auto"],
    "description": "How hard it thinks in each run, only if they spoke of that. auto: hz chooses by what it needs.",
}


OF_A_JOB: Final = ("title", "task", "tell", "today", "with_sound", "thinking", "skill", "ask_first", "fixed")
"""What a wish says about a job, but for its times; the last two are one field of it (`_job_setup.with_setup`)."""


def named_fields(said: "Mapping[str, JsonValue]", *names: str) -> dict[str, Any]:
    """What `said` names of a job, or only these `names`; `auto` is no level, so hz chooses again; "" is no skill."""
    fields = {name: said[name] for name in names or OF_A_JOB if name in said}
    empty = {name: None for name, none in (("thinking", "auto"), ("skill", "")) if fields.get(name) == none}
    return one_of_both(fields | empty)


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
        "card your person presses. To use nothing at all, pause your jobs with heinzel_change. Every Heinzel has such "
        "a limit for its jobs, a new one too, and pauses when it is reached; only the run that reaches it may go a "
        "little over. So if your person wants a job to cost no more than a sum, never say that a limit can't be set: "
        "yours you set here, and for a new or another Heinzel they say the sum in its own chat, where it counts at "
        "once.",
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
        self._again: Callable[[str], str] | None = None
        self._called = ""
        self.words = ""
        """What this turn changed, in hz's words; made with the change, for the end of an answer must not fail."""

    def said(self, message: str) -> str:
        """`words` in the language of the answer, once that is there; `message`: of the person, with it."""
        return self._again(spoken_as(self._called, message)) if self._again is not None else self.words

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
        stays = usd == before.usd and is_chosen(self._crud, self._session)
        lower = usd if usd is not None and (before.usd is None or usd <= before.usd) and not stays else None
        if not go_on and (before.usd is None if day.no_limit else usd is None or stays):
            msg = "Nothing would change: heinzel_read says how the day stands"
            raise HeinzelError(msg)
        if go_on or lower is None or heard:
            asked = DayAsk(usd=usd, no_limit=day.no_limit, go_on=go_on)
            ask_day(self._crud, self._session, asked, after_reading=heard)
            then = "had no limit" if day.no_limit else f"could use {dollars(usd)} a day" if usd is not None else ""
            will_be = " and ".join(filter(None, [then, "would go on today" if go_on else ""]))
            return f"This stands on a card right below your answer. {one_press(f'My jobs {will_be}')}", False
        self._before = self._before or before
        # Made before it is saved and with nothing read after it: what counts already is never called not done.
        again = partial(_line, before=self._before, usd=lower, paused=before.counted_usd >= lower)
        words = again(name)
        set_limit(self._crud, self._session, lower)
        self.words, self._again, self._called = words, again, name
        used = f"Only you hear that about {dollars(before.used_usd)} is used today, at list prices."
        return f"Done, and it counts at once. {used} {words} {SAID_FOR_GOOD}", True


def _line(name: str, before: DayLimit, usd: float, *, paused: bool) -> str:
    """What is different about the limit of the Heinzel called `name`, which is `usd` now, in hz's words."""
    language = language_of(name)
    was = dollars(before.usd) if before.usd is not None else times(language, "no limit")
    who = unmarked(name) if language == "German" else within(unmarked(name))
    line = (
        "The jobs of {who} may use {usd} a day now. Before: {old}."
        if usd != before.usd
        else "The jobs of {who} may use {usd} a day from now on, also when the usual amount changes."
    )
    waits = f" {say(language, 'They are paused until tomorrow.')}" if paused else ""
    return f"{say(language, line, who=who, usd=dollars(usd), old=was)}{waits}"
