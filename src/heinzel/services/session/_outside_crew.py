"""How a head asks the Heinzels for an outside agent, and the line that brings a small server's calls here (ADR 0247).

`hz system serve mcp --crew` is a process of its own that starts in a moment and knows nothing. It sends each call over
an owner-only socket to the web service of hz, which runs for days and has the Heinzels. The trust is the one of every
such socket: whoever may open it is this person's own user on this computer. So the name the small server gives tells
agents apart and proves nothing.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import json
import re
import socket
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, override

from pydantic import BaseModel, JsonValue, ValidationError

from heinzel.services.core._browser_relay import CONNECTIONS, RECORD, REQUEST_LIMIT, BrowserRelay, relay
from heinzel.services.core._private_control import private_write
from heinzel.services.session._outside_tasks import Agent, Find, Found, Give, Look, Say, Stop, Task, Tasks
from heinzel.spec._errors import HeinzelError

_FOLDER: Final = "outside-agents"
_KIND: Final = "crew"
_LOOK_SECONDS: Final = 5.0
"""How often the line looks whether it was closed; a call is answered at once, whatever this says."""
WAITING: Final = CONNECTIONS // 2
"""So many looks may wait at once; one more is answered right away, so that a place is left for whoever has work."""
NOT_THERE: Final = (
    "No Heinzel is there: hz does not run on this computer now, still runs as an older version, or its person has "
    "switched off that agents work with their Heinzels. Ask them to open hz, then try again"
)
NO_ANSWER: Final = (
    "hz did not answer: it starts again, or too many ask at once. What you asked may have been done all the same: see "
    "with task_look before you give a task again, or send the same `request` once more"
)
_ENVELOPE: Final = 1024
"""What stands around the arguments on the line, at most."""


class NoAnswerError(HeinzelError):
    """hz is not there now, or did not answer: asked again in a moment it may be."""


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

    def close(self) -> None:
        """Stop answering them, because this process ends or is replaced."""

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

    @override
    def _look(self) -> None:
        """Another hz with the same folder that came and went took the way here with it; then it is shown again."""
        record = self._directory / RECORD
        if not record.exists() and not self._closed.is_set():
            with contextlib.suppress(HeinzelError, OSError):  # the next look tries again
                private_write(record, self._record)

    @override
    def close(self) -> None:
        """Stop at once: a call wakes the line, which else looks only every few seconds whether it was closed."""
        self._closed.set()
        with contextlib.suppress(OSError), socket.socket(socket.AF_UNIX) as wakes:
            wakes.settimeout(1.0)
            wakes.connect(str(self.path))
        super().close()


def _folder(state_dir: Path) -> Path:
    return state_dir / _FOLDER


def open_line(state_dir: Path, crew: OutsideCrew) -> BrowserRelay:
    """Answer the small servers of this person from now on.

    Raises:
        HeinzelError: If the socket's folder is unsafe.
        OSError: If the socket can't be bound.
    """
    waiting = threading.BoundedSemaphore(WAITING)

    def answered(agent: Agent, tool: str, given: dict[str, Any]) -> dict[str, JsonValue]:
        if not given.get("wait"):
            return checked(crew, agent, tool, given)
        if not waiting.acquire(blocking=False):
            return checked(crew, agent, tool, {**given, "wait": 0})
        try:
            return checked(crew, agent, tool, given)
        finally:
            waiting.release()

    def handle(kind: str, session: str, tool: str, arguments: dict[str, JsonValue]) -> dict[str, JsonValue]:
        if kind != _KIND:
            return {"refused": "This line is for outside agents only"}
        given, client = arguments.get("arguments"), arguments.get("client")
        if not isinstance(given, dict) or not isinstance(client, str):
            return {"refused": "Start this small server again: hz was updated meanwhile"}
        try:
            return {"result": answered(here(session, client), tool, given)}
        except HeinzelError as exc:
            return {"refused": str(exc)}
        except Exception:  # noqa: BLE001 - the agent hears that it failed, and the log of hz has why
            return {"refused": "Something in hz broke; its log has more"}

    return _Line(_folder(state_dir), handle)


def here(name: str, client: str = "") -> Agent:
    """An agent on this computer, by the name its settings give it; `client` is what its program calls itself.

    Raises:
        HeinzelError: If it is no name.
    """
    return Agent(f"here:{called(name)}", called(name), program(client))


def called(name: str) -> str:
    """The name on one line, without quotation marks: it stands between them in what hz says, and must not end them.

    Raises:
        HeinzelError: If nothing readable is left, or it is too long.
    """
    plain = " ".join("".join(each if each.isprintable() else " " for each in _QUOTES.sub("", name)).split())
    if not 0 < len(plain) <= _LONGEST:
        msg = f"Give the agent a name of 1 to {_LONGEST} letters, such as “Claude on the Pro”"
        raise HeinzelError(msg)
    return plain


def program(client: str) -> str:
    """What a program calls itself, on one line."""
    return "".join(each for each in client if each.isprintable())[:_LONGEST]


_LONGEST: Final = 60
_QUOTES: Final = re.compile(
    '["\u00ab\u00bb\u02ba\u02dd\u02ee\u201c-\u201f\u2033\u2036\u2039\u203a\u275d\u275e\u300c-\u300f\u301d-\u301f\uff02]'
    "|['`\u00b4\u02b9-\u02bd\u2018-\u201b\u2032\u2035\uff07]{2,}"
)
"""Every double quotation mark, and simple ones in a row, which look like one; an apostrophe stays."""


def ask(state_dir: Path, name: str, tool: str, arguments: dict[str, Any], client: str = "") -> dict[str, JsonValue]:
    """Bring one call of the agent `name`, whose program calls itself `client`, to the hz that runs here.

    Raises:
        HeinzelError: If it refuses.
        NoAnswerError: If none runs, or none answers.
    """
    if len(json.dumps(arguments)) > REQUEST_LIMIT - _ENVELOPE:
        msg = "This is too long to pass on; say it in fewer words"
        raise HeinzelError(msg)
    answer = relay(_folder(state_dir), _KIND, called(name), tool, {"arguments": arguments, "client": client})
    if answer is None:
        raise NoAnswerError(NOT_THERE)
    if isinstance(result := answer.get("result"), dict):
        return result
    if refused := answer.get("refused"):
        raise HeinzelError(str(refused))
    raise NoAnswerError(NO_ANSWER)  # the line's own words are made for a browser


__all__ = [
    "NOT_THERE",
    "NO_ANSWER",
    "TOOLS",
    "CrewTool",
    "NoAnswerError",
    "OutsideCrew",
    "ask",
    "called",
    "checked",
    "here",
    "open_line",
    "program",
]
