"""What the person allowed a Heinzel where it lived before, to give again at its new home with one press (ADR 0225).

A yes holds only in the workspace it was pressed in. So the new home begins with none and shows them all in one list:
what can be given here stands with one button, and what is missing here says what it needs.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._alert_models",
    "heinzel.modules.heinzel._alerts",
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._move_marks",
    "heinzel.modules.heinzel._thing_journal",
]

import contextlib
from collections.abc import Sequence
from typing import TYPE_CHECKING, Final, cast

from pydantic import ConfigDict, Field, ValidationError

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._alert_models import AlertRight
from heinzel.modules.heinzel._alerts import standing_rights
from heinzel.modules.heinzel._data_journal import always_since
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_models import Access
from heinzel.modules.heinzel._move_marks import MOVED
from heinzel.modules.heinzel._thing_journal import ThingJournal
from heinzel.spec._model import BaseModel
from heinzel.spec._private_data import DataKind

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.modules.heinzel._session_crud import SessionCrud

DECIDED: Final = "heinzel.moved-decided"
"""The person answered the one list of what it was allowed before; its key is the move."""


class GaveFolder(BaseModel):
    """A folder it was given in its chat."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    path: str = Field(max_length=4096, description="Where it was on that computer.")
    name: str = Field(max_length=300, description="What it is called.")
    change: bool = Field(default=False, description="Whether it could change what is in it.")


class Gave(BaseModel):
    """What it was allowed where it lived before."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    access: Access = Field(default_factory=Access, description="What its jobs could use.")
    always: list[DataKind] = Field(default_factory=list[DataKind], description="What it could always read in a chat.")
    folders: list[GaveFolder] = Field(default_factory=list[GaveFolder], description="The folders it was given.")
    alerts: list[str] = Field(default_factory=list[str], description="What it could bring up on the screen.")

    def __bool__(self) -> bool:
        """Whether there was anything."""
        return bool(self.access.may or self.always or self.folders or self.alerts)


def waits(events: Sequence[SessionEvent]) -> tuple[str, Gave] | None:
    """The move whose list the person has not answered yet, with what it was; None when nothing waits."""
    moved = next((each for each in reversed(events) if each.kind == MOVED and each.key), None)
    if moved is None or moved.key is None or any(each.kind == DECIDED and each.key == moved.key for each in events):
        return None
    try:
        gave = Gave.model_validate(moved.data.get("gave") or {})
    except ValidationError:  # of a newer hz: then the person gives each thing where they always do
        return None
    return (moved.key, gave) if gave else None


def gave(crud: "SessionCrud", heinzel: str, events: Sequence[SessionEvent]) -> "JsonValue":
    """What it was allowed when it left, with what still waited there for an answer from the move before."""
    try:
        access = JobJournal(crud).access(heinzel)
    except (HeinzelError, OSError, ValidationError):
        access = Access()
    before = waits(events)
    given = [
        GaveFolder(path=each.path, name=each.name[:300], change=each.change)
        for each in ThingJournal(crud, heinzel).folders()
    ]
    always = dict.fromkeys(always_since(events))
    alerts = dict.fromkeys(_alerts_of(crud, heinzel, events))
    if before is not None:
        access = access if access.may else before[1].access
        always |= dict.fromkeys(before[1].always)
        alerts |= dict.fromkeys(before[1].alerts)
        given.extend(each for each in before[1].folders if each.path not in {one.path for one in given})
    was = Gave(access=access, always=[*always], folders=given, alerts=[*alerts])
    return cast("JsonValue", was.model_dump(mode="json"))


def _alerts_of(crud: "SessionCrud", heinzel: str, events: Sequence[SessionEvent]) -> list[str]:
    """What it could bring up, in the words its person reads in the list."""
    found = list[str]()
    for event in standing_rights(events).values():
        with contextlib.suppress(HeinzelError, OSError, ValidationError):
            found.append(AlertRight.model_validate(crud.read_body(heinzel, event)).what)
    return found


__all__ = ["DECIDED", "Gave", "GaveFolder", "gave", "waits"]
