"""How a head asks the Heinzels for an outside agent, and the line that brings a small server's calls here (ADR 0247).

`hz system serve mcp --crew` is a process of its own that starts in a moment and knows nothing. It sends each call over
an owner-only socket to the web service of hz, which runs for days and has the Heinzels. The trust is the one of every
such socket: whoever may open it is this person's own user on this computer. So the name the small server gives tells
agents apart and proves nothing.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final

from pydantic import BaseModel, JsonValue, ValidationError

from heinzel.services.core._browser_relay import BrowserRelay, relay
from heinzel.services.session._outside_tasks import Agent, Find, Found, Give, Look, Say, Stop, Task, Tasks
from heinzel.spec._errors import HeinzelError

_FOLDER: Final = "outside-agents"
_KIND: Final = "crew"
_LOOK_SECONDS: Final = 5.0
"""How often the line looks whether it was closed; a call is answered at once, whatever this says."""
NOT_THERE: Final = (
    "No Heinzel is there: hz does not run on this computer now, or its person has switched off that agents work with "
    "their Heinzels. Ask them to open hz, then try again"
)


@dataclass(frozen=True, slots=True)
class CrewTool:
    """One tool of an outside agent."""

    name: str
    takes: type[BaseModel]
    gives: type[BaseModel]
    looks: bool
    """Whether it changes nothing, so a token that only reads may use it."""

    @property
    def description(self) -> str:
        """What the agent reads about it."""
        return " ".join((self.takes.__doc__ or "").split())


TOOLS: Final = (
    CrewTool("crew_find", Find, Found, looks=True),
    CrewTool("task_give", Give, Task, looks=False),
    CrewTool("task_look", Look, Tasks, looks=True),
    CrewTool("task_say", Say, Task, looks=False),
    CrewTool("task_stop", Stop, Task, looks=False),
)


class OutsideCrew:
    """Bound by the module that has the Heinzels; a head asks for it by this type and imports no module."""

    @property
    def is_on(self) -> bool:
        """Whether the person lets outside agents in at all."""
        raise NotImplementedError

    @property
    def tokens_too(self) -> bool:
        """Whether they also let in the agents that come over HTTP with a token."""
        raise NotImplementedError

    def share(self) -> None:
        """Answer the small servers of this person from now on; only the process that runs for days does."""
        raise NotImplementedError

    def call(self, agent: Agent, tool: str, arguments: dict[str, Any]) -> dict[str, JsonValue]:
        """Do what the agent asks with one of `TOOLS`.

        Raises:
            HeinzelError: If it is refused; the text is for the agent.
        """
        raise NotImplementedError


def _said(problem: ValidationError) -> str:
    """What is wrong with the arguments, a line for each."""
    return "; ".join(f"{'.'.join(map(str, each['loc'])) or 'this'}: {each['msg']}" for each in problem.errors()[:5])


def checked(crew: OutsideCrew, agent: Agent, tool: str, arguments: dict[str, Any]) -> dict[str, JsonValue]:
    """The answer to one call.

    Raises:
        HeinzelError: If there is no such tool, the arguments are wrong, or it is refused.
    """
    if tool not in {each.name for each in TOOLS}:
        msg = "There is no such tool"
        raise HeinzelError(msg)
    try:
        return crew.call(agent, tool, arguments)
    except ValidationError as exc:
        raise HeinzelError(_said(exc)) from None


class _Line(BrowserRelay):
    """The end of the line in the web service."""

    def _run(self) -> None:
        self._socket.settimeout(_LOOK_SECONDS)  # a line that is open for days wakes nobody five times a second
        super()._run()


def _folder(state_dir: Path) -> Path:
    return state_dir / _FOLDER


def open_line(state_dir: Path, crew: OutsideCrew) -> BrowserRelay:
    """Answer the small servers of this person from now on.

    Raises:
        HeinzelError: If the socket's folder is unsafe.
        OSError: If the socket can't be bound.
    """

    def handle(kind: str, session: str, tool: str, arguments: dict[str, JsonValue]) -> dict[str, JsonValue]:
        if kind != _KIND:
            return {"error": "This line is for outside agents only"}
        given, client = arguments.get("arguments"), arguments.get("client")
        if not isinstance(given, dict) or not isinstance(client, str):
            return {"error": "Start this small server again: hz was updated meanwhile"}
        try:
            return {"result": checked(crew, here(session, client), tool, given)}
        except HeinzelError as exc:
            return {"error": str(exc)}
        except Exception:  # noqa: BLE001 - the agent hears that it failed, and the log of hz has why
            return {"error": "Something in hz broke; its log has more"}

    return _Line(_folder(state_dir), handle)


def here(name: str, client: str = "") -> Agent:
    """An agent on this computer, by the name its settings give it; `client` is what its program calls itself.

    Raises:
        HeinzelError: If it is no name.
    """
    return Agent(f"here:{called(name)}", called(name), program(client))


def called(name: str) -> str:
    """The name on one line.

    Raises:
        HeinzelError: If nothing readable is left, or it is too long.
    """
    plain = " ".join("".join(each if each.isprintable() else " " for each in name).split())
    if not 0 < len(plain) <= _LONGEST:
        msg = f"Give the agent a name of 1 to {_LONGEST} letters, such as “Claude on the Pro”"
        raise HeinzelError(msg)
    return plain


def program(client: str) -> str:
    """What a program calls itself, on one line."""
    return "".join(each for each in client if each.isprintable())[:_LONGEST]


_LONGEST: Final = 60


def ask(state_dir: Path, name: str, tool: str, arguments: dict[str, Any], client: str = "") -> dict[str, JsonValue]:
    """Bring one call of the agent `name`, whose program calls itself `client`, to the hz that runs here.

    Raises:
        HeinzelError: If none runs, or it refuses.
    """
    answer = relay(_folder(state_dir), _KIND, called(name), tool, {"arguments": arguments, "client": client})
    if answer is None:
        raise HeinzelError(NOT_THERE)
    if isinstance(result := answer.get("result"), dict):
        return result
    raise HeinzelError(str(answer.get("error") or "There came no answer from hz; try again"))


__all__ = [
    "NOT_THERE",
    "TOOLS",
    "CrewTool",
    "OutsideCrew",
    "ask",
    "called",
    "checked",
    "here",
    "open_line",
    "program",
]
