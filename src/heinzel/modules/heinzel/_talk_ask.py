"""What a Heinzel asks about the model or the effort of the talk, and the person's press on it (ADR 0227).

Extra high, Max and another model can cost many times as much, so only a press on the card is a yes. The newest question
counts, and a choice that is made in the meantime closes it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._change_models",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_models",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._one_answer",
]

import secrets
from collections.abc import Iterable
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._change_models import Author
from heinzel.modules.heinzel._job_journal import digest_of
from heinzel.modules.heinzel._job_models import HeinzelAsk
from heinzel.modules.heinzel._job_records import ANSWERED
from heinzel.modules.heinzel._one_answer import one_answer
from heinzel.modules.heinzel._talk_model import CHOSEN, Wanted, choose_for_talk, said, wanted_in

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.modules.heinzel._model_names import RanOn
    from heinzel.modules.heinzel._session_crud import SessionCrud

ASKED: Final = "talk.asked"
"""The Heinzel asks for another model or effort; the newest question counts, by its key."""


def talk_asked(events: Iterable[SessionEvent]) -> SessionEvent | None:
    """The question that waits; a choice for the talk closes it, whoever made it."""
    asked: SessionEvent | None = None
    for event in events:
        if event.kind == ASKED:
            asked = event
        elif event.kind == CHOSEN or (asked is not None and (event.kind, event.key) == (ANSWERED, asked.key)):
            asked = None
    return asked


def ask_for_talk(  # noqa: PLR0913, PLR0917 - what is asked, and how the card says it
    crud: "SessionCrud",
    session: str,
    wanted: Wanted,
    would: "RanOn",
    today: "RanOn | None",
    line: str,
    *,
    after_reading: bool,
) -> None:
    """Store the question; it takes the place of the one before, and the same one again changes nothing."""
    with crud.repository.control_writer(session) as writer:
        open_ = talk_asked(crud.repository.control_read(session).events)
        if open_ is not None and wanted_in(open_) == wanted and open_.data.get("after_reading") is after_reading:
            return
        words = said(wanted)
        data: dict[str, JsonValue] = {
            **words,
            "digest": digest_of(words),
            "would": would.model_dump(mode="json"),
            "today": today.model_dump(mode="json") if today is not None else None,
            "line": line,
            "after_reading": after_reading,
            "owner": crud.repository.principal_id,
        }
        writer.append(ASKED, key=f"ask-{secrets.token_hex(16)}", data=data)


def open_talk_ask(crud: "SessionCrud", session: str) -> HeinzelAsk | None:
    """The question that waits, as a card shows it."""
    event = talk_asked(crud.repository.control_read(session).events)
    if event is None:
        return None
    return HeinzelAsk.model_validate(
        {
            "ask_id": event.key,
            "session_id": session,
            "by": "heinzel",
            "talk": {name: event.data.get(name) for name in ("would", "today", "line")},
            "after_reading": event.data.get("after_reading") is not False,
            "digest": event.data.get("digest"),
            "asked_at": event.ts,
        }
    )


def answer_talk(crud: "SessionCrud", session: str, ask_id: str, digest: str, *, yes: bool) -> bool:
    """Keep the person's answer and do what it says; False when this is no question about the talk.

    Raises:
        HeinzelError: If the question is not open any more, or the person saw another text.
    """
    with one_answer(crud):
        return _answer(crud, session, ask_id, digest, yes=yes)


def _answer(crud: "SessionCrud", session: str, ask_id: str, digest: str, *, yes: bool) -> bool:
    events = crud.repository.control_read(session).events
    if not any((event.kind, event.key) == (ASKED, ask_id) for event in events):
        return False
    given: dict[str, JsonValue] = {"yes": yes, "digest": digest}
    if any((e.kind, e.key) == (ANSWERED, ask_id) and given.items() <= e.data.items() for e in events):
        return True  # the same press after a lost reply
    event = talk_asked(events)
    if event is None or (event.key, event.data.get("digest")) != (ask_id, digest):
        msg = "This question is not open any more; look at the Heinzel again"
        raise HeinzelError(msg)
    who = {"owner": crud.repository.principal_id, "origin": crud.repository.authentication}
    with crud.repository.control_writer(session) as writer:
        writer.append(ANSWERED, key=ask_id, data={**given, **who})
    if yes:
        author = Author("heinzel", asked=True, after_reading=event.data.get("after_reading") is not False)
        choose_for_talk(crud, session, wanted_in(event), ask_id, author)
    return True


__all__ = ["ASKED", "answer_talk", "ask_for_talk", "open_talk_ask", "talk_asked"]
