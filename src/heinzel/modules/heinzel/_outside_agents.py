"""Which outside agents work with the Heinzels, and what the person decided about each (ADR 0247).

What they decided stands in a journal beside the tasks: which kind of their data an agent may hear of, for the AI
company it named then, and whether it was sent away. When each was here last is only a small file; if it is lost,
nothing changes.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._outside_agent_models",
]

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, cast

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._outside_agent_models import Decided, LastSeen, OutsideAgent, SeenAgent
from heinzel.services.core._durable_state import load
from heinzel.services.core._private_control import private_lock, private_write
from heinzel.services.session._outside_names import as_now
from heinzel.services.session._outside_tasks import Agent

if TYPE_CHECKING:
    from collections.abc import Iterable

    from pydantic import JsonValue

    from heinzel.modules.heinzel._outside_journal import OutsideJournal
    from heinzel.spec._private_data import DataKind

HEARS: Final = "agent.hears"
"""The person said whether this agent may hear of a kind of their data."""
AWAY: Final = "agent.away"
"""They sent it away: none of its calls counts, and what it might hear is forgotten."""
BACK: Final = "agent.back"
"""They let it in again; it may hear of nothing until they say so anew."""
_JOURNAL: Final = "agents"
_MOST: Final = 100
"""So many agents are remembered with their last call; a program can give itself any name."""
_AGAIN: Final = timedelta(minutes=5)
"""So long after its last call another one is written down."""


@dataclass(slots=True)
class Told:
    """What the person decided about one agent."""

    name: str = ""
    away: bool = False
    hears: "dict[tuple[str, str], Decided]" = field(default_factory=lambda: dict[tuple[str, str], Decided]())  # noqa: PLW0108 - `dict` alone has no types
    """Their answer for a kind of data and an AI company."""


class OutsideAgents:
    """Reads and writes what is known of the agents."""

    def __init__(self, tasks: "OutsideJournal") -> None:
        """They stand in the same store as the tasks."""
        self._tasks = tasks

    # What the person decided ------------------------------------------------------------------------------------------

    def decided(self) -> dict[str, Told]:
        """Everything they decided, by the agent.

        Raises:
            HeinzelError: If the record is damaged: then no agent is let in, for it may have been sent away.
        """
        found = dict[str, Told]()
        try:
            read = self._tasks.store.read(_JOURNAL)
        except FileNotFoundError:
            return found
        if read.problem:
            msg = f"What you decided about outside agents can't be read: their journal {_JOURNAL} is damaged"
            raise HeinzelError(msg)
        for event in read.events:
            _apply(found, event)
        return found

    def of(self, agent: Agent) -> Told:
        """What they decided about this one."""
        return self.decided().get(agent.key, Told())

    def decide(self, agent: Agent, kinds: "Iterable[DataKind]", *, yes: bool) -> None:
        """Keep the person's answer for these kinds, and for the AI company that stood on the card."""
        with self._tasks.store.writer(_JOURNAL, wait=True) as writer:
            for kind in kinds:
                data: dict[str, JsonValue] = {
                    "agent": agent.key,
                    "name": agent.name,
                    "company": agent.company,
                    "kind": kind,
                    "yes": yes,
                }
                writer.append(HEARS, data=data)

    def send_away(self, key: str, name: str) -> None:
        """No call of it counts from now on."""
        self._switch(AWAY, key, name)

    def let_in(self, key: str, name: str) -> None:
        """Its calls count again."""
        self._switch(BACK, key, name)

    def _switch(self, kind: str, key: str, name: str) -> None:
        with self._tasks.store.writer(_JOURNAL, wait=True) as writer:
            if self.decided().get(key, Told()).away != (kind == AWAY):
                writer.append(kind, data={"agent": key, "name": name})

    def require_let_in(self, agent: Agent) -> None:
        """Go on only for an agent that the person did not send away.

        Raises:
            HeinzelError: If they did.
        """
        if self.of(agent).away:
            msg = (
                "The person has taken away your access to their Heinzels; only they can give it back, in hz's Settings"
            )
            raise HeinzelError(msg)

    # When it was here -------------------------------------------------------------------------------------------------

    @property
    def _file(self) -> Path:
        return self._tasks.store.root / "last-seen.json"

    def seen(self) -> dict[str, SeenAgent]:
        """Each agent that ever called, with its last call."""
        kept = load(self._file, "the list of outside agents", LastSeen.model_validate_json, LastSeen).agents
        found = dict[str, SeenAgent]()
        for before, each in sorted(kept.items(), key=lambda one: one[1].at):  # the last call of a name counts
            key, name = as_now(before, each.name)
            found[key] = each.model_copy(update={"name": name})
        return found

    def note(self, agent: Agent, now: datetime) -> None:
        """Write down that it is here; a call right after the last one is no news."""
        before = self.seen().get(agent.key)
        if before is not None and before.client == agent.client and now - before.at < _AGAIN:
            return
        with private_lock(self._file.with_suffix(".lock")):
            seen = self.seen() | {agent.key: SeenAgent(name=agent.name, client=agent.client, at=now)}
            newest = sorted(seen.items(), key=lambda each: each[1].at, reverse=True)[:_MOST]
            private_write(self._file, LastSeen(agents=dict(newest)).model_dump_json())

    # The list ---------------------------------------------------------------------------------------------------------

    def all(self) -> list[OutsideAgent]:
        """Every agent with what it may hear of, how much it does, and its last use; the newest first."""
        told, seen, tasks = self.decided(), self.seen(), [*self._tasks.all().values()]
        found = list[OutsideAgent]()
        for key in dict.fromkeys([*seen, *told, *(each.agent for each in tasks)]):
            mine = [each for each in tasks if each.agent == key]
            here, says = seen.get(key), told.get(key, Told())
            agent = Agent(key, here.name if here else says.name, here.client if here else "")
            calls = [*(each.given.ts for each in mine), *([here.at] if here else [])]
            found.append(
                OutsideAgent(
                    agent=key,
                    name=agent.name or next(each.agent_name for each in mine),
                    company=agent.company or None,
                    token=key.startswith("token:"),
                    last_used=max(calls) if calls else None,
                    tasks=len(mine),
                    open=sum(each.goes_on for each in mine),
                    hears=sorted(
                        {each.kind for each in says.hears.values() if each.yes and each.company == agent.company}
                    ),
                    away=says.away,
                )
            )
        return sorted(found, key=lambda each: each.last_used.timestamp() if each.last_used else 0.0, reverse=True)


def _apply(found: dict[str, Told], event: SessionEvent) -> None:
    """Let one more decision count; one of a later hz is passed over."""
    data = cast("dict[str, Any]", event.data)
    key, name = as_now(str(data.get("agent", "")), str(data.get("name") or ""))
    told = found.setdefault(key, Told())
    told.name = name or told.name
    if event.kind == HEARS:
        kind, company = str(data["kind"]), str(data["company"])
        told.hears[kind, company] = Decided(
            kind=cast("Any", kind), company=company, yes=data["yes"] is True, at=event.ts
        )
    elif event.kind in {AWAY, BACK}:
        told.away = event.kind == AWAY
        told.hears.clear()


__all__ = ["OutsideAgents", "Told"]
