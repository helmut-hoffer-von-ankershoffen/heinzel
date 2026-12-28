"""Registers what outside agents ask of the Heinzels: the desk, the line, and who picks up what was left (ADR 0247).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._outside_agents",
    "heinzel.modules.heinzel._outside_ask",
    "heinzel.modules.heinzel._outside_desk",
    "heinzel.modules.heinzel._outside_journal",
    "heinzel.modules.heinzel._outside_runs",
    "heinzel.modules.heinzel._outside_switch",
]

from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from pydantic import BaseModel, JsonValue

from heinzel import CurrentUser, HeinzelError, Kernel, Module, NothingDue
from heinzel.modules.heinzel._job_operations import HEADS, owner_only, press_only
from heinzel.modules.heinzel._outside_agent_models import AgentKey, OutsideAgent, OutsideAgentList
from heinzel.modules.heinzel._outside_agents import OutsideAgents
from heinzel.modules.heinzel._outside_ask import take_away
from heinzel.modules.heinzel._outside_desk import OutsideDesk
from heinzel.modules.heinzel._outside_journal import OutsideJournal
from heinzel.modules.heinzel._outside_runs import OutsideTasks
from heinzel.modules.heinzel._outside_switch import lets_in
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.services.core import _jobs_changed
from heinzel.services.session._outside_crew import NOT_THERE, OutsideCrew, open_line
from heinzel.services.session._outside_tasks import Agent, Find, Give, Look, Say, Stop

if TYPE_CHECKING:
    from rich.console import RenderableType

    from heinzel.services.core._browser_relay import BrowserRelay


class Crew(OutsideCrew):
    """The Heinzels of this hz, for outside agents."""

    def __init__(self, desk: OutsideDesk, state_dir: Path) -> None:
        self._desk, self._state_dir = desk, state_dir
        self._line: BrowserRelay | None = None

    @property
    def is_on(self) -> bool:
        """Whether the person's own settings let outside agents in; a project's can't."""
        return lets_in()

    @property
    def tokens_too(self) -> bool:
        """Whether they also let in the agents that come over HTTP with a token."""
        return lets_in(token=True)

    def share(self) -> None:
        """Answer the small servers of this person from now on, once; switched off, each call hears so."""
        if self._line is None:
            self._line = open_line(self._state_dir, self)

    def call(self, agent: Agent, tool: str, arguments: dict[str, Any]) -> dict[str, JsonValue]:
        """Do what the agent asks.

        Raises:
            HeinzelError: If it is refused; the text is for the agent.
        """
        if not lets_in(token=agent.by_token):  # the person may have switched it off since hz started
            raise HeinzelError(NOT_THERE)
        answer: BaseModel
        match tool:
            case "crew_find":
                answer = self._desk.find(agent, Find.model_validate(arguments))
            case "task_give":
                answer = self._desk.give(agent, Give.model_validate(arguments))
            case "task_look":
                answer = self._desk.look(agent, Look.model_validate(arguments))
            case "task_say":
                answer = self._desk.say(agent, Say.model_validate(arguments))
            case "task_stop":
                answer = self._desk.stop(agent, Stop.model_validate(arguments))
            case _:
                msg = "There is no such tool"
                raise HeinzelError(msg)
        return cast("dict[str, JsonValue]", answer.model_dump(mode="json", exclude_none=True))


def _render(result: OutsideAgentList) -> "RenderableType":
    from heinzel.modules.heinzel._outside_render import render_agents  # noqa: PLC0415 - only a terminal needs it

    return render_agents(result)


def _tasks(kernel: Kernel, crud: SessionCrud, chat: UserChatService) -> OutsideTasks:
    return OutsideTasks(kernel, crud, chat)


def _crew(kernel: Kernel, crud: SessionCrud, chat: UserChatService, tasks: OutsideTasks) -> OutsideCrew:
    return Crew(OutsideDesk(kernel, crud, chat, tasks), kernel.settings.state_dir)


def register_outside_operations(module: Module) -> None:
    """Declare who answers outside agents, and who picks up their tasks."""
    module.service(OutsideTasks, _tasks)
    module.service(OutsideCrew, _crew)

    def listed(service: SessionCrud) -> OutsideAgentList:
        return OutsideAgentList(
            on=lets_in(), tokens=lets_in(token=True), agents=OutsideAgents(OutsideJournal(service)).all()
        )

    def one(service: SessionCrud, key: str) -> OutsideAgent:
        """The agent of the list.

        Raises:
            HeinzelError: If there is none.
        """
        found = next((each for each in listed(service).agents if each.agent == key), None)
        if found is None:
            msg = "There is no such agent"
            raise HeinzelError(msg)
        return found

    @module.operation(private=True, heads=HEADS, audience="everyday", render=_render)
    def outside_agents(service: SessionCrud, current: CurrentUser) -> OutsideAgentList:
        """List the outside agents that give your Heinzels tasks, with their last use and what they may hear."""
        owner_only(current)
        return listed(service)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render)
    def take_away_agent(
        service: SessionCrud, kernel: Kernel, current: CurrentUser, agent: AgentKey
    ) -> OutsideAgentList:
        """Take an outside agent's access to your Heinzels away: its tasks stop, and it hears nothing more."""
        owner_only(current)
        take_away(service, one(service, agent))
        _jobs_changed.tell(kernel.settings.state_dir)
        return listed(service)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render)
    def let_agent_in(service: SessionCrud, current: CurrentUser, agent: AgentKey) -> OutsideAgentList:
        """Let an outside agent work with your Heinzels again; what it may hear is asked anew."""
        press_only(current)
        back = one(service, agent)
        OutsideAgents(OutsideJournal(service)).let_in(back.agent, back.name)
        return listed(service)

    @module.job(schedule="* * * * *", name="outside-left", timeout="30m")
    def outside_left(tasks: OutsideTasks) -> NothingDue | JsonValue:
        """Do the task of an outside agent that nobody began, because hz was closed or a limit held it back."""
        return tasks.left()


__all__ = ["Crew", "register_outside_operations"]
