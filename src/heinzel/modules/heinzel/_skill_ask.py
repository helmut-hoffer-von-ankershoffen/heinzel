"""What a Heinzel wants to do with a skill and may not do at once, and the person's press on it (ADR 0237).

In a run nobody watches, and in a chat that holds a stranger's words, a skill is only suggested: all of it stands on a
card, beside what stands there today. From 0.9.99rc88 on, an hz whose files are replaced beneath it may hold an older
one of this file in memory (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._older_in_memory",
    "heinzel.modules.heinzel._one_answer",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._skill_shelf",
]

import secrets
from collections.abc import Iterable
from typing import TYPE_CHECKING, Final

from pydantic import Field, JsonValue, ValidationError

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._job_journal import digest_of
from heinzel.modules.heinzel._job_models import HeinzelAsk
from heinzel.modules.heinzel._job_records import ANSWERED
from heinzel.modules.heinzel._note_models import NoteBy
from heinzel.modules.heinzel._older_in_memory import profile_of
from heinzel.modules.heinzel._one_answer import one_answer
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._skill_models import SkillAsk
from heinzel.modules.heinzel._skill_reason import MOST_SAID, NO_REASON, Reason, SkillHow, SkillSaid
from heinzel.modules.heinzel._skill_shelf import Known, SkillShelf
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._session_crud import SessionCrud

ASKED: Final = "skill.asked"
MAX_OPEN: Final = 10


class _Because(BaseModel):
    """What stands beside a skill on its card."""

    how: SkillHow = ""
    said: list[SkillSaid] = Field(default_factory=list[SkillSaid], max_length=MOST_SAID)


def _open(events: Iterable[SessionEvent]) -> list[SessionEvent]:
    """The questions about skills that wait, the oldest first."""
    waiting = dict[str, SessionEvent]()
    for event in events:
        if event.kind == ASKED and event.key:
            waiting = {key: each for key, each in waiting.items() if each.data.get("skill") != event.data.get("skill")}
            waiting[event.key] = event
        elif event.kind == ANSWERED and event.key:
            waiting.pop(event.key, None)
    return list(waiting.values())


def ask_for_skill(  # noqa: PLR0913 - what is asked, why and in which answer
    crud: "SessionCrud",
    session: str,
    wanted: SkillAsk,
    *,
    why: str = "",
    after_reading: bool,
    turn: str | None,
    reason: Reason = NO_REASON,
) -> None:
    """Store the question; it takes the place of the one before about the same skill.

    Raises:
        HeinzelError: If too many wait already.
    """
    said = wanted.model_dump(mode="json")
    with crud.repository.control_writer(session) as writer:
        waiting = _open(crud.repository.control_read(session).events)
        if any(each.data.get("digest") == digest_of(said) for each in waiting):
            return
        if sum(each.data.get("skill") != wanted.name for each in waiting) >= MAX_OPEN:
            msg = f"{MAX_OPEN} skills wait for your person's yes already; they answer those first"
            raise HeinzelError(msg)
        # Whose idea it was stands beside the skill: the digest is of what a yes does, and an open card stays valid.
        beside: dict[str, JsonValue] = {
            "why": "" if after_reading else why,
            "how": reason.how,
            "said": [each.model_dump(mode="json") for each in reason.said],
        }
        body = immutable_body(writer, "skill-ask", {"skill": said, **beside}, control=True)
        data: dict[str, JsonValue] = {
            **body.model_dump(mode="json"),
            "skill": wanted.name,
            "did": wanted.did,
            "digest": digest_of(said),
            "after_reading": after_reading,
            "owner": crud.repository.principal_id,
        }
        writer.append(ASKED, key=f"ask-{secrets.token_hex(16)}", turn=turn, data=data)


def _ask(crud: "SessionCrud", session: str, event: SessionEvent) -> HeinzelAsk:
    try:
        stored = crud.read_body(session, event)
        fields = stored if isinstance(stored, dict) else {}
        ask = HeinzelAsk.model_validate(
            {
                "ask_id": event.key,
                "session_id": session,
                "by": "heinzel",
                "why": fields.get("why", ""),
                "skill": fields.get("skill"),
                "after_reading": event.data.get("after_reading") is not False,
                "digest": event.data.get("digest"),
                "asked_at": event.ts,
            }
        )
    except ValidationError:
        msg = "A saved question about a skill can't be read; say no to it and ask for it again"
        raise HeinzelError(msg) from None
    if ask.skill is None or digest_of(ask.skill.model_dump(mode="json")) != ask.digest:
        msg = "A saved question about a skill is not what was asked; say no to it and ask for it again"
        raise HeinzelError(msg)
    return ask


def open_skill_asks(crud: "SessionCrud", session: str) -> list[HeinzelAsk]:
    """The questions about skills that wait, as their cards show them."""
    return [_ask(crud, session, event) for event in _open(crud.repository.control_read(session).events)]


def answer_skill(  # noqa: PLR0913 - which question, what was seen, and the answer
    kernel: "Kernel", crud: "SessionCrud", session: str, ask_id: str, digest: str, *, yes: bool
) -> bool:
    """Keep the person's answer and do what it says; False when this is no question about a skill.

    Raises:
        HeinzelError: If it is not open any more, the person saw another text, or the skill changed since.
    """
    with one_answer(crud):
        return _answer(kernel, crud, session, ask_id, digest, yes=yes)


def _answer(  # noqa: PLR0913 - as `answer_skill`
    kernel: "Kernel", crud: "SessionCrud", session: str, ask_id: str, digest: str, *, yes: bool
) -> bool:
    events = crud.repository.control_read(session).events
    asked = next((event for event in events if (event.kind, event.key) == (ASKED, ask_id)), None)
    if asked is None:
        return False
    given: dict[str, JsonValue] = {"yes": yes, "digest": digest}
    if any((e.kind, e.key) == (ANSWERED, ask_id) and given.items() <= e.data.items() for e in events):
        return True  # the same press after a lost reply
    if asked not in _open(events) or asked.data.get("digest") != digest:
        msg = "This question is not open any more; look at the Heinzel again"
        raise HeinzelError(msg)
    if yes and (wanted := _ask(crud, session, asked).skill) is not None:
        name = str(profile_of(crud, session, events).name)
        shelf, by = SkillShelf(kernel), NoteBy(heinzel=session, name=name, turn=asked.turn or "")
        if not _is_so(shelf, wanted):  # hz may have ended between the two steps of the same press
            marked = asked.data.get("after_reading") is not False
            why, reason = _because(crud, session, asked)
            carry_out(shelf, wanted, by, why, after_reading=marked, reason=reason)
    who = {"owner": crud.repository.principal_id, "origin": crud.repository.authentication}
    with crud.repository.control_writer(session) as writer:
        writer.append(ANSWERED, key=ask_id, data={**given, **who})
    return True


def _because(crud: "SessionCrud", session: str, asked: SessionEvent) -> tuple[str, Reason]:
    """The reason on a card, and whose idea it was; a card from before that was kept says nothing of it."""
    stored = crud.read_body(session, asked)
    fields = stored if isinstance(stored, dict) else {}
    why = fields.get("why")
    try:
        kept = _Because.model_validate({name: fields[name] for name in ("how", "said") if name in fields})
    except ValidationError:
        kept = _Because()
    return why if isinstance(why, str) else "", Reason(kept.how, yes=True, said=tuple(kept.said))


def _is_so(shelf: SkillShelf, wanted: SkillAsk) -> bool:
    """Whether a skill is already what was asked for."""
    name = wanted.new_name or wanted.name
    there = next((each for each in shelf.all() if each.name == name and each.state != "retired"), None)
    if wanted.did == "retire":
        gone = [each for each in shelf.all() if each.name == name and each.state == "retired"]
        return there is None and any(each.print == wanted.saw for each in gone)
    if there is None or there.state != "on":
        return False
    now = shelf.open(there)
    return (now.text.description, now.text.body.strip(), set(there.needs) >= set(wanted.needs)) == (
        *(" ".join(wanted.description.split()), wanted.text.strip(), True),
    ) and all(now.texts.get(path) == text for path, text in wanted.files.items())


def carry_out(  # noqa: PLR0913 - what was asked, by whom, why and after what
    shelf: SkillShelf,
    wanted: SkillAsk,
    by: NoteBy,
    why: str = "",
    *,
    after_reading: bool = False,
    reason: Reason = NO_REASON,
) -> Known:
    """Do with a skill what was asked, exactly as it stands there."""
    # A shelf from before an update in place, still in memory, keeps no reasons (ADR 0180).
    whose = {"reason": reason} if hasattr(SkillShelf, "first_and_last") else {}
    if wanted.did == "new":
        return shelf.make(
            by,
            wanted.name,
            wanted.description,
            wanted.text,
            wanted.files,
            needs=wanted.needs,
            why=why,
            after_reading=after_reading,
            **whose,
        )
    known = shelf.named(wanted.name)
    if wanted.did == "retire":
        return shelf.retire(by, known)
    return shelf.change(
        by,
        known,
        description=wanted.description,
        body=wanted.text,
        files=wanted.files,
        name=wanted.new_name,
        needs=wanted.needs,
        saw=wanted.saw,
        why=why,
        after_reading=after_reading,
        **whose,
    )


__all__ = ["ASKED", "answer_skill", "ask_for_skill", "carry_out", "open_skill_asks"]
