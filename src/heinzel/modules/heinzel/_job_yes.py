"""Whether a change that a run prepared may still be made when the person presses its card, days later (ADR 0197).

The press is a yes to what stands on the card. It is no new yes to the place: when the person has taken that back since,
or another program stands behind its name, the card is from before and nothing is done.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_answers",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_look_again",
    "heinzel.modules.heinzel._job_models",
    "heinzel.modules.heinzel._job_place_models",
    "heinzel.modules.heinzel._job_places",
    "heinzel.modules.heinzel._job_yes_ended",
]

from collections.abc import Mapping
from datetime import datetime
from typing import Any, Final, override

from heinzel import HeinzelError, Kernel
from heinzel.modules.heinzel._job_answers import MAIL, answers_mail
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_look_again import look_again
from heinzel.modules.heinzel._job_models import Access
from heinzel.modules.heinzel._job_place_models import MayTools
from heinzel.modules.heinzel._job_places import stamp_of
from heinzel.modules.heinzel._job_yes_ended import yes_ended
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.spec._run_changes import RunYes
from heinzel.spec._text import display_name

_THEN: Final = "Nothing was done. If it is still wanted, its next run prepares it anew."
_NO_ANSWERS: Final = "Your yes to its answers was taken back or changed since this was written. Nothing was sent."


class JobYes(RunYes):
    """The person's yes to a place, as it stands at the press."""

    def __init__(self, kernel: Kernel, sessions: SessionCrud) -> None:
        """Read what each Heinzel may use through `sessions`."""
        self._kernel, self._journal = kernel, JobJournal(sessions)

    @override
    def refusal(self, session: str, place: str, stamp: str, yes: int) -> str | None:
        """Why the change is not made now; None when the yes it was prepared under still stands."""
        name = display_name(place.partition(":")[2] or place)
        access = self._journal.access(session).may
        if place == MAIL:
            held = answers_mail(Access(may=access)) and yes > 0 and self.standing(session).get((MAIL, "")) == yes
            return None if held else _NO_ANSWERS
        may = next((each for each in access if isinstance(each, MayTools) and each.place == place), None)
        if may is None or may.changes is not True:
            return f"This Heinzel may not prepare changes in {name} any more. {_THEN}"
        try:
            stands = stamp_of(self._kernel, place)
        except HeinzelError:
            return f"{name} is switched off, or not there any more. {_THEN}"
        if not may.stamp == stamp == stands:
            return f"Another program or address stands behind {name} than when this was prepared. {_THEN}"
        if not yes or self.standing(session).get((place, stamp)) != yes:
            return f"What this Heinzel may do in {name} was taken back or changed since this was prepared. {_THEN}"
        return None

    @override
    def look(self, session: str, place: str, stamp: str, tool: str, arguments: Mapping[str, Any]) -> str | None:
        """What the same look-up answers now, as a sign; the yes, the program and the tool are looked at anew."""
        may = self._journal.access(session).may
        if not any(isinstance(each, MayTools) and (each.place, each.stamp) == (place, stamp) for each in may):
            return None
        return look_again(self._kernel, session, lambda: self._journal.access(session), place, (tool, arguments))

    @override
    def standing(self, session: str) -> Mapping[tuple[str, str], int]:
        """Where the Heinzel may prepare changes now, and the number of the yes."""
        return self._journal.yes_to_changes(session)

    @override
    def ended(self, session: str, place: str, stamp: str, yes: int) -> datetime | None:
        """When that yes stopped to hold: the moment of the record that ended it."""
        return yes_ended(self._journal.crud, session, (place, stamp), yes)


__all__ = ["JobYes"]
