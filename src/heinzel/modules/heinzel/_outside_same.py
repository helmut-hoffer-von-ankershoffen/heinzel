"""A change that a task has put on a card already is not put on a second one (ADR 0247).

An agent that says "yes, go ahead" makes its Heinzel suggest the same once more, mostly in other words. Two cards for
one reminder would ring twice after two presses. The times say what is the same; where only the words differ, the
Heinzel is asked back once, for two things at one time are possible.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._own_ask", "heinzel.modules.heinzel._own_tools"]

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

from pydantic import ValidationError

from heinzel import HeinzelError
from heinzel.modules.heinzel._own_ask import asked_entries
from heinzel.modules.heinzel._own_tools import Wake

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.modules.heinzel._own_models import OwnEntry, OwnWhen
    from heinzel.modules.heinzel._session_crud import SessionCrud

_WEEK: Final = 7
STANDS: Final = "It stands on a card in your chat already and still waits for your person: say so in your report."


@dataclass(slots=True)
class Suggested:
    """The cards of one task that wait, as far as they are about times."""

    crud: "SessionCrud"
    session: str
    before: Collection[str]
    """The cards earlier runs of this task left."""
    now: list[str] = field(default_factory=list[str])
    """The cards of this run."""
    _told: set[str] = field(default_factory=set[str])

    def stands(self, arguments: "Mapping[str, JsonValue]") -> bool:
        """Whether this new time stands on a card of the task already.

        Raises:
            HeinzelError: Once for each card that may be the same, so that the Heinzel says whether it is.
        """
        if arguments.get("do") != "add":
            return False
        try:
            wish = Wake.model_validate(dict(arguments))
            when = wish.when(None, datetime.now(UTC))
        except (HeinzelError, ValidationError):
            return False  # the tool itself says what is wrong with it
        what = wish.what or ""
        for ask_id, (entry, line) in self._waiting().items():
            if entry.what.casefold() == what.casefold():
                return False  # put right: the new card takes the place of this one
            same = when is not None and _times(entry.when) == _times(when)
            if same and _close(entry.what, what):
                return True
            if (same or ask_id in self.before) and ask_id not in self._told:
                self._told.add(ask_id)
                msg = (
                    f"A card of this task waits already: “{line}”. If you mean the same, it is enough: suggest "
                    f"nothing, and say in your report that it waits. To put it right, call this with what "
                    f"“{entry.what}”. If it is something else, call this once more just as you did"
                )
                raise HeinzelError(msg)
        return False

    def waits(self, open_: "Collection[str]") -> bool:
        """Whether a card of this task is among those that wait."""
        return not {*self.before, *self.now}.isdisjoint(open_)

    def _waiting(self) -> "dict[str, tuple[OwnEntry, str]]":
        mine = {*self.before, *self.now}
        return {each: said for each, said in asked_entries(self.crud, self.session).items() if each in mine}


def _times(when: "OwnWhen") -> "OwnWhen":
    """The same times in one spelling: all seven days are every day."""
    return when.model_copy(update={"days": []}) if len(when.days) == _WEEK else when


def _close(one: str, other: str) -> bool:
    """Whether one says the same as the other, and at most when besides."""
    first, second = _words(one), _words(other)
    return bool(first and second) and (first <= second or second <= first)


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.casefold()))


__all__ = ["STANDS", "Suggested"]
