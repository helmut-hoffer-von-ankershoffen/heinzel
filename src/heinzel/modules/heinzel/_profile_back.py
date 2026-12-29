"""An Undo of a name or a look: the profile is written once more, with the words of before in it (ADR 0194).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._personal_profile",
    "heinzel.modules.heinzel._session_bodies",
]

from typing import TYPE_CHECKING, Any, Final, cast

from heinzel import CurrentUser
from heinzel.modules.heinzel._personal_profile import PersonalProfile
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.services.core._heinzel_news import tell

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel import Kernel, SessionWriter
    from heinzel.modules.heinzel._change_models import What
    from heinzel.modules.heinzel._session_crud import SessionCrud

PROFILE: Final = "profile.updated"


def write_profile_back(  # noqa: PLR0913, PLR0917 - whose profile, and what of it is as before
    crud: "SessionCrud",
    session: str,
    writer: "SessionWriter",
    old: "dict[What, Any]",
    marks: "dict[str, JsonValue]",
    turn: str | None,
    kernel: "Kernel | None" = None,
) -> None:
    """Write the newest profile with the `old` name or look in it. `kernel`: whose windows hear of it."""
    events = crud.repository.control_read(session).events
    saved = next(event for event in reversed(events) if event.kind == PROFILE)
    profile = PersonalProfile.model_validate(crud.read_body(session, saved), strict=False)
    names = {"look": "appearance", "name": "name"}
    profile = profile.model_copy(update={names[what]: value for what, value in old.items()})
    body = immutable_body(writer, "profile", profile.model_dump(mode="json"), control=True)
    revision = cast("int", saved.data["revision"]) + 1
    data: dict[str, JsonValue] = {"revision": revision, **body.model_dump(mode="json"), **marks}
    writer.append(PROFILE, key=f"profile-undo-{revision}", turn=turn, data=data)
    # Its jobs say what came of an Undo button; for a new look alone the windows don't read them.
    if kernel is not None:
        tell(kernel.resolve(CurrentUser).directory.parent, session, "jobs")


__all__ = ["PROFILE", "write_profile_back"]
