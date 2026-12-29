"""Another name or look of a Heinzel, put on how it stands at the moment that hz writes it down.

Whoever wishes for a blue hat has decided about the hat. The person can press another shirt while the Heinzel is still
changing its hat: a whole look, made from what the Heinzel had read a moment before, took that shirt away again. So the
new look is made here, from the newest one, under the lock that every press waits for too.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._personal_profile",
    "heinzel.modules.heinzel._profile_back",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._session_crud",
]

from typing import TYPE_CHECKING, cast

from heinzel import HeinzelError
from heinzel.modules.heinzel._personal_profile import PersonalProfile
from heinzel.modules.heinzel._profile_back import PROFILE
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import is_retired

if TYPE_CHECKING:
    from collections.abc import Callable

    from pydantic import JsonValue

    from heinzel.modules.heinzel._change_models import Author
    from heinzel.modules.heinzel._job_journal import JobJournal
    from heinzel.modules.heinzel._session_models import HeinzelAppearance


def restyled(
    journal: "JobJournal",
    session: str,
    name: str | None,
    dress: "Callable[[HeinzelAppearance], HeinzelAppearance] | None",
    author: "Author",
) -> None:
    """Give one another name or look; the rest of its profile stays. `dress`: today's look with what is new in it.

    Raises:
        HeinzelError: If it is retired.
    """
    crud = journal.crud
    with crud.repository.control_writer(session) as writer:
        events = crud.repository.control_read(session).events
        if is_retired(events):
            msg = "This Heinzel is retired; restore it first"
            raise HeinzelError(msg)
        saved = next(event for event in reversed(events) if event.kind == PROFILE)
        before = PersonalProfile.model_validate(crud.read_body(session, saved), strict=False)
        now = PersonalProfile(
            name=before.name if name is None else name,
            appearance=before.appearance if dress is None else dress(before.appearance),
            intelligence=before.intelligence,
        )
        if now == before:
            return
        body = immutable_body(writer, "profile", now.model_dump(mode="json"), control=True)
        revision = cast("int", saved.data["revision"]) + 1
        data: dict[str, JsonValue] = {
            "revision": revision,
            **body.model_dump(mode="json"),
            **journal.marks(writer, author),
        }
        writer.append(PROFILE, key=f"profile-said-{revision}", turn=author.turn, data=data)


__all__ = ["restyled"]
