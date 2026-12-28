"""Another name, another look, other words for what a Heinzel is there for, or a job that comes or goes, on a card.

At a word of the person these count at once (ADR 0220). Once a stranger's words are in the chat hz can't tell whose wish
"wear a red hat" is, so it stands on a card with one press, as a job and the role do. The card shows how the Heinzel is
today and how it would be; what somebody changed in between stays. A file of its own, which no published hz has loaded
(ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._change_models",
    "heinzel.modules.heinzel._changes",
    "heinzel.modules.heinzel._crew_words",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._personal_profile",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._session_crud",
]

from typing import TYPE_CHECKING, Any, cast

from heinzel import HeinzelError
from heinzel.modules.heinzel._change_models import Author
from heinzel.modules.heinzel._changes import PROFILE, Changes
from heinzel.modules.heinzel._crew_words import look_words
from heinzel.modules.heinzel._job_journal import MAX_JOBS, JobJournal, digest_of
from heinzel.modules.heinzel._job_records import REMOVED
from heinzel.modules.heinzel._other_models import NewSelf, OtherHeinzel
from heinzel.modules.heinzel._personal_profile import PersonalProfile
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import is_retired
from heinzel.modules.heinzel._session_models import HeinzelAppearance

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from pydantic import JsonValue

    from heinzel.modules.heinzel._job_models import HeinzelAsk, HeinzelJob
    from heinzel.modules.heinzel._other_heinzels import Living

SO_ALREADY = "It is so already, nothing is different. Say so"


class SoAlreadyError(HeinzelError):
    """Nothing would be different; the text is for the model."""


def _alike(one: str, other: str) -> bool:
    return " ".join(one.split()).casefold() == " ".join(other.split()).casefold()


def _worn(today: HeinzelAppearance, new: NewSelf | None) -> HeinzelAppearance:
    """How it would look: today's look with the parts that `new` wants to be different."""
    if new is None or new.look is None or new.was_look is None:
        return today
    was, wanted = new.was_look.model_dump(), new.look.model_dump()
    # A part that nobody chose is not in the dump, so what is taken off again is looked for on both sides.
    parts = {part: wanted.get(part) for part in was | wanted if was.get(part) != wanted.get(part)}
    return HeinzelAppearance.model_validate(today.model_dump() | parts)


def ask_itself(  # noqa: PLR0913 - who asks, whom it is about, and the three things that may be different
    journal: JobJournal,
    session: str,
    one: "Living",
    *,
    name: str | None,
    look: "Mapping[str, JsonValue]",
    role: str | None,
    after_reading: bool,
    unseen: str = "",
) -> "HeinzelAsk":
    """Put another name, look or role of `one` on a card in the chat of `session`.

    `unseen`: what of the wished look nobody could see, and why, to say when nothing else is left of the wish.

    What a card about it already waits with comes along: "a red hat" and then "and a scarf" make one card with both.

    Raises:
        SoAlreadyError: If nothing would be different.
    """
    waits = next(
        (
            ask
            for ask in journal.standing(session).asks
            if ask.other is not None and ask.other.session_id == one.session and ask.other.itself is not None
        ),
        None,
    )
    begun = waits.other.itself if waits is not None and waits.other is not None else None
    today, now = one.profile.appearance, journal.role(one.session, one.events)
    wears = HeinzelAppearance.model_validate(_worn(today, begun).model_dump() | dict(look))
    called = name or (begun.name if begun is not None else None)
    does = role.strip() if role else begun.role if begun is not None else None
    called, does = (None if called == one.name else called), (None if does == now else does)
    if called is None and does is None and wears == today:
        raise SoAlreadyError(unseen or SO_ALREADY)
    new = (
        NewSelf(name=called, role=does)
        if wears == today
        else NewSelf(name=called, role=does, look=wears, was_look=today)
    )
    other = OtherHeinzel(session_id=one.session, name=one.name, itself=new)
    after_reading = after_reading or (waits is not None and waits.after_reading)
    return journal.ask(session, other, by="heinzel", after_reading=after_reading)


def ask_job(
    journal: JobJournal, session: str, one: "Living", job: "HeinzelJob | str", *, after_reading: bool
) -> "HeinzelAsk":
    """Put one more `job` of `one` on a card in the chat of `session`, or the end of the one with this id."""
    about: dict[str, Any] = (
        {"job_is": "gone", "job_id": job}
        if isinstance(job, str)
        else {"job_is": "new", "job_id": job.job_id, "job": job}
    )
    other = OtherHeinzel(session_id=one.session, name=one.name, several=len(one.jobs) > 1, **about)
    return journal.ask(session, other, by="heinzel", after_reading=after_reading)


def stands(
    journal: JobJournal, ask: "HeinzelAsk", other: OtherHeinzel, one: "Living", names: "Iterable[str]"
) -> dict[str, Any]:
    """What the card shows beside the question today. `names`: what the others are called."""
    said: dict[str, Any] = {"look": one.profile.appearance}
    other = other.model_copy(update={"name": one.name, "several": len(one.jobs) > 1})
    new = other.itself
    if new is None:
        has = any(each.job.job_id == other.job_id for each in one.jobs)
        if has or len(one.jobs) >= MAX_JOBS:
            why = "has a job with this name already" if has else f"has {MAX_JOBS} jobs already, and no more fit"
            said["problem"] = f"{one.name} {why}."
        return said | {"other": other, "digest": digest_of([ask.digest, one.name, has])}
    today, now = one.profile.appearance, journal.role(one.session, one.events)
    wears = _worn(today, new)
    if new.look is not None:
        new = new.model_copy(update={"look": wears, "was_look": today, "looks": look_words(wears, beside=today)})
    was, wanted = today.model_dump(mode="json"), wears.model_dump(mode="json")
    parts = {part: was.get(part) for part in sorted(was | wanted) if was.get(part) != wanted.get(part)}
    if not parts and new.name in {None, one.name} and new.role in {None, now}:
        said["problem"] = f"{one.name} is like this already, so nothing would change."
    elif new.name is not None and any(_alike(new.name, name) for name in names):
        said["problem"] = f"Somebody else is called {new.name} by now."
    beside = cast("JsonValue", [ask.digest, one.name, parts, now if new.role is not None else None])
    return said | {
        "other": other.model_copy(update={"itself": new}),
        "was_role": now if new.role is not None else "",
        "digest": digest_of(beside),
    }


def restyle(
    journal: JobJournal, session: str, name: str | None, look: HeinzelAppearance | None, author: Author
) -> None:
    """Give one another name or look; the rest of its profile stays.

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
            appearance=before.appearance if look is None else look,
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


def do(journal: JobJournal, ask: "HeinzelAsk", other: OtherHeinzel) -> list[str]:
    """What the card says, after a yes; the changes it made."""
    session, author = other.session_id, Author(asked=True, after_reading=ask.after_reading)
    before = journal.crud.repository.control_read(session).events[-1].seq
    if other.itself is not None:
        new = other.itself
        if new.name is not None or new.look is not None:
            restyle(journal, session, new.name, new.look, author)
        if new.role is not None:
            journal.set_role(session, new.role, author, saw=ask.was_role)
    elif other.job is not None:
        journal.save(session, other.job, author)
    elif other.job_id is not None:
        journal.change(session, other.job_id, REMOVED, author)
    made = Changes(journal.crud, session).seen(limit=3).changes
    return [each.change_id for each in made if int(each.change_id.removeprefix("change-")) > before]


__all__ = ["SO_ALREADY", "SoAlreadyError", "ask_itself", "ask_job", "do", "restyle", "stands"]
