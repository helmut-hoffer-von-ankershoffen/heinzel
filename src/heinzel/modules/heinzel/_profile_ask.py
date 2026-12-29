"""What a Heinzel would write into the profile of its person and may not at once, and the press on it (ADR 0218).

The profile goes into every answer of every Heinzel, so words that may be somebody else's never get into it unseen: the
whole text as it would be stands on a card, beside the one of today, and the press writes exactly that. A file of its
own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._note_book",
    "heinzel.modules.heinzel._note_models",
    "heinzel.modules.heinzel._older_in_memory",
    "heinzel.modules.heinzel._person_profile",
    "heinzel.modules.heinzel._session_bodies",
]

import secrets
from collections.abc import Iterable
from typing import TYPE_CHECKING, Final

from pydantic import JsonValue, ValidationError

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._job_journal import digest_of
from heinzel.modules.heinzel._job_models import HeinzelAsk
from heinzel.modules.heinzel._job_records import ANSWERED
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_models import NoteBy
from heinzel.modules.heinzel._older_in_memory import profile_of
from heinzel.modules.heinzel._person_profile import person_profile, write_profile
from heinzel.modules.heinzel._session_bodies import immutable_body

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._profile_models import ProfileAsk
    from heinzel.modules.heinzel._session_crud import SessionCrud

ASKED: Final = "profile.asked"


def _open(events: Iterable[SessionEvent]) -> SessionEvent | None:
    """The question that waits: there is only one, for a newer one takes the place of the one before."""
    waiting: SessionEvent | None = None
    for event in events:
        if event.kind == ASKED and event.key:
            waiting = event
        elif event.kind == ANSWERED and waiting is not None and event.key == waiting.key:
            waiting = None
    return waiting


def ask_for_profile(
    crud: "SessionCrud", session: str, wanted: "ProfileAsk", *, after_reading: bool, turn: str | None
) -> None:
    """Store the question."""
    said = wanted.model_dump(mode="json")
    with crud.repository.control_writer(session) as writer:
        waiting = _open(crud.repository.control_read(session).events)
        if waiting is not None and waiting.data.get("digest") == digest_of(said):
            return
        body = immutable_body(writer, "profile-ask", {"profile": said}, control=True)
        data: dict[str, JsonValue] = {
            **body.model_dump(mode="json"),
            "digest": digest_of(said),
            "after_reading": after_reading,
            "owner": crud.repository.principal_id,
        }
        writer.append(ASKED, key=f"ask-{secrets.token_hex(16)}", turn=turn, data=data)


def _ask(crud: "SessionCrud", session: str, event: SessionEvent) -> HeinzelAsk:
    try:
        stored = crud.read_body(session, event)
        ask = HeinzelAsk.model_validate(
            {
                "ask_id": event.key,
                "session_id": session,
                "by": "heinzel",
                "profile": stored.get("profile") if isinstance(stored, dict) else None,
                "after_reading": event.data.get("after_reading") is not False,
                "digest": event.data.get("digest"),
                "asked_at": event.ts,
            }
        )
    except ValidationError:
        msg = "A saved question about your profile can't be read; say no to it and ask for it again"
        raise HeinzelError(msg) from None
    if ask.profile is None or digest_of(ask.profile.model_dump(mode="json")) != ask.digest:
        msg = "A saved question about your profile is not what was asked; say no to it and ask for it again"
        raise HeinzelError(msg)
    return ask


def open_profile_asks(crud: "SessionCrud", session: str) -> list[HeinzelAsk]:
    """The question about the profile that waits, as its card shows it."""
    event = _open(crud.repository.control_read(session).events)
    return [_ask(crud, session, event)] if event is not None else []


def answer_profile(  # noqa: PLR0913 - which question, what was seen, and the answer
    kernel: "Kernel", crud: "SessionCrud", session: str, ask_id: str, digest: str, *, yes: bool
) -> bool:
    """Keep the person's answer and write what stood on the card; False when this is no question about the profile.

    Raises:
        HeinzelError: If it is not open any more, the person saw another text, or the profile changed since.
    """
    events = crud.repository.control_read(session).events
    asked = next((event for event in events if (event.kind, event.key) == (ASKED, ask_id)), None)
    if asked is None:
        return False
    given: dict[str, JsonValue] = {"yes": yes, "digest": digest}
    if any((e.kind, e.key) == (ANSWERED, ask_id) and given.items() <= e.data.items() for e in events):
        return True  # the same press after a lost reply
    waiting = _open(events)
    if waiting is None or waiting.key != ask_id or asked.data.get("digest") != digest:
        msg = "This question is not open any more; look at the Heinzel again"
        raise HeinzelError(msg)
    if yes and (wanted := _ask(crud, session, asked).profile) is not None:
        now = person_profile(kernel)
        if now.version == wanted.saw or now.text != wanted.after:  # else hz ended between the two steps of this press
            by = NoteBy(heinzel=session, name=str(profile_of(crud, session, events).name), turn=asked.turn or "")
            write_profile(NoteBook(kernel), by, wanted.after, wanted.saw)
    who = {"owner": crud.repository.principal_id, "origin": crud.repository.authentication}
    with crud.repository.control_writer(session) as writer:
        writer.append(ANSWERED, key=ask_id, data={**given, **who})
    return True


__all__ = ["ASKED", "answer_profile", "ask_for_profile", "open_profile_asks"]
