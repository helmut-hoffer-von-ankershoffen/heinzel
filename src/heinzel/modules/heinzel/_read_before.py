"""What earlier turns of a chat have read: the Heinzel may go by it, so a card doesn't call it a guess (ADR 0193).

Only what a tool that reads has answered counts, and the words of the files. What a suggestion answered holds the very
values the Heinzel made up, and its own earlier answers may as well.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._engine", "heinzel.modules.heinzel._turn_talk"]

import contextlib
from collections.abc import Iterator, Sequence
from itertools import islice
from typing import TYPE_CHECKING, Any, Final

from pydantic import ValidationError
from pydantic_ai.messages import ModelMessage, ToolCallPart, ToolReturnPart, UserPromptPart

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._direct_tools import TurnToolbox, what_it_did
from heinzel.modules.heinzel._engine import EngineCheckpoint
from heinzel.modules.heinzel._turn_talk import CONTENT_OF
from heinzel.services.session._guessed import without_echoes

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud

READS: Final = frozenset({"file_read", "file_find", "job_list"})
"""The tools about the chat's own files and jobs that only read."""
_ROOM: Final = 1_000_000
"""How many letters hz looks through, from the newest turn back."""


_TURNS: Final = 200
"""How many turns hz opens for that: in one that read nothing there is nothing to find."""


def read_before(
    crud: "SessionCrud", session: str, events: Sequence[SessionEvent], toolbox: TurnToolbox | None
) -> Iterator[str]:
    """What the turns in `events` have read, the newest first; `toolbox` knows which tools only read.

    Yields:
        One answer, or the words of one file.
    """
    last = {event.turn: event for event in events if event.kind == "interactive.checkpoint"}
    room = _ROOM
    for event in islice(reversed(last.values()), _TURNS):
        found = list[str]()
        with contextlib.suppress(HeinzelError, OSError, ValidationError):  # what is gone, nobody can look up
            saved = EngineCheckpoint.from_body(crud.read_body(session, event))
            found = list(_read_in(saved.conversation.messages, toolbox))
        yield from found
        room -= sum(map(len, found))
        if room < 0:
            return


def _read_in(messages: Sequence[ModelMessage], toolbox: TurnToolbox | None) -> Iterator[str]:
    asked = dict[str, dict[str, Any]]()
    for part in (part for message in messages for part in message.parts):
        if isinstance(part, ToolCallPart):
            with contextlib.suppress(ValueError, AssertionError):  # a call whose arguments were no JSON
                asked[part.tool_call_id] = part.args_as_dict()
        elif isinstance(part, ToolReturnPart):
            answer = part.model_response_str()
            did = what_it_did(toolbox, part.tool_name, asked.get(part.tool_call_id, {}), answer)
            if did == "read" or part.tool_name in READS:
                yield without_echoes(answer, asked.get(part.tool_call_id), ())
        elif isinstance(part, UserPromptPart):
            content = [part.content] if isinstance(part.content, str) else part.content
            lines = (line for each in content if isinstance(each, str) for line in each.split("\n"))
            yield from (line for line in lines if line.startswith(f'{{"{CONTENT_OF}": "'))
