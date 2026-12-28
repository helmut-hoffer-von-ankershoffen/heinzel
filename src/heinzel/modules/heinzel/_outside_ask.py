"""The card on which the person says whether an outside agent may hear what a Heinzel read of their data (ADR 0247).

It names the agent, the AI company behind it, the task and the answer that waits. One yes holds for this agent, this
company and these kinds, whichever Heinzel answers, until the person takes it away. A no holds as long, so that an
agent can't ask until somebody gives in.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_models",
    "heinzel.modules.heinzel._job_reader",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._outside_agent_models",
    "heinzel.modules.heinzel._outside_agents",
    "heinzel.modules.heinzel._outside_journal",
    "heinzel.modules.heinzel._session_bodies",
]

import secrets
from collections.abc import Iterable, Mapping, Sequence
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Final, cast

from pydantic import ValidationError

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._data_journal import WORDS
from heinzel.modules.heinzel._job_journal import digest_of
from heinzel.modules.heinzel._job_models import HeinzelAsk
from heinzel.modules.heinzel._job_reader import is_the_person
from heinzel.modules.heinzel._job_records import ANSWERED
from heinzel.modules.heinzel._outside_agent_models import HearsAsk, OutsideAgent
from heinzel.modules.heinzel._outside_agents import OutsideAgents
from heinzel.modules.heinzel._outside_journal import Known, OutsideJournal
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.services.session._outside_names import as_now
from heinzel.services.session._outside_tasks import Agent

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.spec._private_data import DataKind

ASKED: Final = "outside.asked"
"""A Heinzel's answer waits for the person's yes; one about each agent, its company and the data that was read."""
WANTED: Final = "outside.wanted"
"""For which agent a card was made, by the id of its question."""
KIND_OF: Final[Mapping[str, "DataKind"]] = MappingProxyType({word: kind for kind, word in WORDS.items()})
"""The kind behind a word of the task's record; what hz can't name has none, and nobody can allow it."""


def note_wanted(crud: "SessionCrud", session: str, agent: str, ask_id: str) -> None:
    """Write down that this card came from a task of `agent`, so that it says so."""
    with crud.repository.control_writer(session) as writer:
        writer.append(WANTED, key=ask_id, data={"agent": agent})


def wanted_by(events: Iterable[SessionEvent]) -> dict[str, str]:
    """The outside agent behind each card that came from a task, by the id of the question."""
    return {event.key: str(event.data.get("agent")) for event in events if event.kind == WANTED and event.key}


def outside_asked(events: Iterable[SessionEvent]) -> dict[str, SessionEvent]:
    """The questions that wait, by their id; a newer one takes the place of those a yes to it answers as well.

    One about other data stays beside it, or the answer behind it would be held back and nobody asked.
    """
    open_ = dict[str, SessionEvent]()
    for event in events:
        if event.kind == ANSWERED:
            open_.pop(event.key or "", None)
        elif event.kind == ASKED and event.key:
            open_ = {
                key: each
                for key, each in open_.items()
                if _about(each) != _about(event) or not _kinds(each) <= _kinds(event)
            }
            open_[event.key] = event
    return open_


def _agent(event: SessionEvent, name: str = "") -> Agent:
    """The agent a question is about, under the name it has now."""
    return Agent(*as_now(str(event.data.get("agent")), name), str(event.data.get("client")))


def _about(event: SessionEvent) -> tuple[str, str]:
    agent = _agent(event)
    return agent.key, agent.company


def _kinds(event: SessionEvent) -> set[str]:
    return {str(each) for each in cast("list[str]", event.data.get("kinds") or [])}


def kept_here(kinds: Sequence[str], agents: OutsideAgents, agent: Agent) -> list[str]:
    """What of these kinds, in words, the agent may not hear; empty when an answer that repeats them may go out."""
    if not kinds:
        return []
    hears = agents.of(agent).hears
    allowed = {kind for (kind, company), said in hears.items() if company == agent.company and said.yes}
    return [word for word in kinds if KIND_OF.get(word) not in allowed]


def refused(words: Sequence[str], agents: OutsideAgents, agent: Agent) -> bool:
    """Whether the person has said no to one of these kinds for this agent."""
    hears = agents.of(agent).hears
    said = [hears.get((str(KIND_OF.get(word)), agent.company)) for word in words]
    return any(each is not None and not each.yes for each in said)


def ask_for_hearing(crud: "SessionCrud", known: Known, read: Sequence[str], task: str, answer: str) -> bool:
    """Put the question on a card in the Heinzel's chat; False when there is nothing the person could allow.

    `read`: what of the person's the answer may repeat, in words.
    """
    agents, agent = OutsideAgents(OutsideJournal(crud)), known.by
    words = kept_here(read, agents, agent)
    kinds: list[DataKind] = [KIND_OF[word] for word in words if word in KIND_OF]
    if not words or len(kinds) != len(words) or refused(words, agents, agent) or agents.of(agent).away:
        return False
    said = HearsAsk(
        agent=agent.name,
        company=agent.company or None,
        token=agent.key.startswith("token:"),
        kinds=kinds,
        task=task,
        answer=answer,
    )
    with crud.repository.control_writer(known.heinzel) as writer:
        body = said.model_dump(mode="json")
        data: dict[str, JsonValue] = {
            **immutable_body(writer, "outside-ask", body, control=True).model_dump(mode="json"),
            "agent": agent.key,
            "client": agent.client,
            "task": known.key,
            "kinds": cast("JsonValue", kinds),
            "digest": digest_of(body),
            "owner": crud.repository.principal_id,
        }
        writer.append(ASKED, key=f"ask-{secrets.token_hex(16)}", data=data)
    return True


def is_asked(crud: "SessionCrud", known: Known, agent: Agent, words: Sequence[str]) -> bool:
    """Whether a card stands that lets this agent hear all of it: only then may it be told that hz has asked."""
    kinds = {KIND_OF.get(word) for word in words}
    for event in outside_asked(crud.repository.control_read(known.heinzel).events).values():
        if _about(event) == (agent.key, agent.company) and kinds <= _kinds(event):
            return _asked(crud, known.heinzel, event) is not None
    return False


def open_outside_asks(crud: "SessionCrud", session: str) -> list[HeinzelAsk]:
    """The questions that wait, as their cards show them; one that can't be read any more is no question.

    Only the person reads the task and the answer: the agent itself may ask here, as a program at a terminal.
    """
    waiting = outside_asked(crud.repository.control_read(session).events).values()
    asked = [(event, _asked(crud, session, event)) for event in waiting]
    mine = is_the_person(crud.repository.authentication)
    return [
        HeinzelAsk(
            ask_id=event.key or "",
            session_id=session,
            by="heinzel",
            hears=said.model_copy(update=_beside(crud, event, said) if mine else {"task": "", "answer": ""}),
            digest=str(event.data.get("digest")),
            asked_at=event.ts,
        )
        for event, said in asked
        if said is not None
    ]


def _beside(crud: "SessionCrud", event: SessionEvent, said: HearsAsk) -> "dict[str, JsonValue]":
    """How many more answers for this agent a yes lets out at once, counted anew for each look."""
    journal, agent = OutsideJournal(crud), _agent(event, said.agent)
    agents, theirs = OutsideAgents(journal), set(said.kinds)
    kept = (
        kept_here(each.kinds, agents, agent) for key, each in journal.of(agent).items() if key != event.data.get("task")
    )
    return {"more": sum(bool(words) and {KIND_OF.get(word) for word in words} <= theirs for words in kept)}


def answer_outside(crud: "SessionCrud", session: str, ask_id: str, digest: str, *, yes: bool) -> bool:
    """Keep the person's answer; False when this is no question about an outside agent.

    Raises:
        HeinzelError: If the question is not open any more, or the person saw another text.
    """
    with crud.repository.control_writer(session) as writer:
        events = crud.repository.control_read(session).events
        if not any((event.kind, event.key) == (ASKED, ask_id) for event in events):
            return False
        given: dict[str, JsonValue] = {"yes": yes, "digest": digest}
        if any((e.kind, e.key) == (ANSWERED, ask_id) and given.items() <= e.data.items() for e in events):
            return True  # the same press after a lost reply
        event = outside_asked(events).get(ask_id)
        said = _asked(crud, session, event) if event is not None else None
        if event is None or said is None:
            msg = "This question is not open any more; look at the Heinzel again"
            raise HeinzelError(msg)
        if event.data.get("digest") != digest:
            msg = "This is not the text you saw; look at the question again before you answer"
            raise HeinzelError(msg)
        agent = _agent(event, said.agent)
        OutsideAgents(OutsideJournal(crud)).decide(agent, said.kinds, yes=yes)
        who = {"owner": crud.repository.principal_id, "origin": crud.repository.authentication}
        writer.append(ANSWERED, key=ask_id, data={**given, **who})
    settle(crud, agent.key)
    return True


def settle(crud: "SessionCrud", key: str) -> None:
    """Close what is still asked about this agent and decided by now: in another chat, or because it was sent away."""
    told = OutsideAgents(OutsideJournal(crud)).decided().get(key)
    for head in crud.repository.heads() if told is not None else ():
        if head.problem or told is None:
            continue
        with crud.repository.control_writer(head.session) as writer:
            for ask_id, event in outside_asked(crud.repository.control_read(head.session).events).items():
                if _agent(event).key != key:
                    continue
                said = _asked(crud, head.session, event)
                company = said.company or "" if said is not None else ""
                answers = [told.hears.get((kind, company)) for kind in said.kinds] if said is not None else []
                no = told.away or said is None or any(each is not None and not each.yes for each in answers)
                if no or all(answers):
                    who = {"owner": crud.repository.principal_id, "origin": crud.repository.authentication}
                    writer.append(ANSWERED, key=ask_id, data={"yes": not no, "digest": event.data.get("digest"), **who})


def take_away(crud: "SessionCrud", gone: OutsideAgent) -> None:
    """Send an agent away: no call of it counts, its open tasks stop, and nobody is asked about it any more."""
    journal, agent = OutsideJournal(crud), Agent(gone.agent, gone.name)
    OutsideAgents(journal).send_away(agent.key, agent.name)
    for task in journal.of(agent):
        journal.stop(agent, task)
    settle(crud, agent.key)


def _asked(crud: "SessionCrud", session: str, event: SessionEvent) -> HearsAsk | None:
    """The question of a record; None when its text is damaged or is not what was asked."""
    try:
        body: Any = crud.read_body(session, event)
        return HearsAsk.model_validate(body) if digest_of(body) == event.data.get("digest") else None
    except (HeinzelError, OSError, TypeError, ValidationError):
        return None


__all__ = [
    "ASKED",
    "answer_outside",
    "ask_for_hearing",
    "is_asked",
    "kept_here",
    "note_wanted",
    "open_outside_asks",
    "outside_asked",
    "refused",
    "settle",
    "take_away",
    "wanted_by",
]
