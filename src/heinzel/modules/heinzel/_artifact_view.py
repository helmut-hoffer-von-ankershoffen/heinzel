"""What the app draws of the things Heinzels made (ADR 0238).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._alert_models",
    "heinzel.modules.heinzel._alerts",
    "heinzel.modules.heinzel._artifact_journal",
    "heinzel.modules.heinzel._artifact_pages",
    "heinzel.modules.heinzel._artifact_refresh",
    "heinzel.modules.heinzel._job_reader",
    "heinzel.modules.heinzel._native_repeat",
    "heinzel.modules.heinzel._session_crud",
]

import contextlib
from datetime import UTC, datetime

from pydantic import AwareDatetime, Field, ValidationError

from heinzel import CurrentUser, HeinzelError, HeinzelLook
from heinzel.modules.heinzel._alert_models import AlertRight
from heinzel.modules.heinzel._alerts import standing_rights
from heinzel.modules.heinzel._artifact_journal import ArtifactJournal
from heinzel.modules.heinzel._artifact_models import Artifact, Countdown, Page, RandomNumber
from heinzel.modules.heinzel._artifact_pages import calls_of, goes_on, waiting
from heinzel.modules.heinzel._artifact_refresh import rule_key
from heinzel.modules.heinzel._job_reader import is_the_owner
from heinzel.modules.heinzel._native_repeat import while_off
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import SessionId
from heinzel.spec._model import BaseModel


class ArtifactCard(BaseModel):
    """One artifact with who made it, for the app to draw."""

    artifact: Artifact = Field(description="The artifact.")
    session_id: SessionId = Field(description="The Heinzel that made it.")
    name: str = Field(description="Its name.")
    look: HeinzelLook = Field(description="How it looks.")
    version: int = Field(ge=1, description="How often it was made anew.")
    saved_at: AwareDatetime = Field(description="When this version was made.")
    after_reading: bool = Field(
        default=False, description="Whether its words were written after reading, so they may be somebody else's."
    )
    shown_in: str | None = Field(default=None, description="Of a page: the turn whose answer it stands below.")
    turns: list[str] = Field(default_factory=list[str], description="The turns that made or changed it.")
    goes_on: str = Field(default="", description="Of a page: what hz does for it by itself, in one line.")
    calls: list[str] = Field(
        default_factory=list[str], description="Of a page: every call hz makes for it by itself, with its arguments."
    )
    asks: list[str] = Field(
        default_factory=list[str], description="Of a page: what waits for your press, each call with its arguments."
    )
    awake_until: AwareDatetime | None = Field(
        default=None, description="Of a page with an alert: until then it comes up at any hour."
    )
    makes_itself: bool = Field(default=False, description="Whether the app makes the value, so nothing has to be read.")


class Artifacts(BaseModel):
    """Everything your Heinzels made for you."""

    artifacts: list[ArtifactCard] = Field(default_factory=list[ArtifactCard], description="Each one, by its place.")


def person_only(current: CurrentUser) -> None:
    """Keep the list from agents: a card may show private data, or words a stranger wrote.

    Raises:
        HeinzelError: If anybody but the person asks.
    """
    if not is_the_owner(current):
        msg = "Only you see what your Heinzels made, in the app or at a terminal"
        raise HeinzelError(msg)


def _without_script(artifact: Artifact) -> Artifact:
    """The list is read again and again; what a page is made of comes once, with the value."""
    if not isinstance(artifact.shows, Page):
        return artifact
    return artifact.model_copy(update={"shows": artifact.shows.model_copy(update={"html": "", "script": "//"})})


def _page(artifact: Artifact) -> Page | None:
    return artifact.shows if isinstance(artifact.shows, Page) else None


def _awake_until(crud: SessionCrud, session: str, artifact: Artifact, page: Page | None) -> datetime | None:
    """Until when an alert of this page comes up at any hour; None when the quiet hours count for it."""
    rules = page.rules if page else ()
    keys = {rule_key(artifact, rule) for rule in rules if rule.do == "alert" and not rule.asks}
    if not keys:
        return None
    found, now = list[datetime](), datetime.now(UTC)
    for event in standing_rights(crud.repository.control_read(session).events).values():
        with contextlib.suppress(HeinzelError, OSError, ValidationError):
            right = AlertRight.model_validate(crud.read_body(session, event))
            if right.key in keys and right.awake_until is not None and right.awake_until > now:
                found.append(right.awake_until)
    return max(found, default=None)


def artifacts_of(crud: SessionCrud, only: str | None = None) -> Artifacts:
    """Everything all Heinzels made, or `only` one, in the order of Today; one with a damaged journal has none."""
    journal, found = ArtifactJournal(crud), list[ArtifactCard]()
    for head in crud.repository.heads():
        if head.problem or only not in {None, head.session}:
            continue
        with contextlib.suppress(HeinzelError, OSError):
            if not (kept := journal.kept(head.session)):
                continue
            who = crud.snapshot(head.session, limit=1)
            look = HeinzelLook.model_validate(who.appearance.model_dump(include=set(HeinzelLook.model_fields)))
            found += [
                ArtifactCard(
                    artifact=_without_script(each.artifact),
                    session_id=head.session,
                    name=who.name,
                    look=look,
                    version=each.version,
                    saved_at=each.event.ts,
                    makes_itself=isinstance(each.artifact.shows, RandomNumber | Countdown),
                    after_reading=each.repeats,
                    shown_in=each.shown_in,
                    turns=list(each.turns),
                    goes_on=goes_on(now) if (now := _page(while_off(each.artifact))) is not None else "",
                    calls=calls_of(page) if (page := _page(each.artifact)) is not None else [],
                    asks=waiting(page) if page is not None else [],
                    awake_until=_awake_until(crud, head.session, each.artifact, page),
                )
                for each in kept
            ]
    return Artifacts(
        artifacts=sorted(found, key=lambda each: (each.artifact.order, -each.artifact.made_at.timestamp()))
    )
