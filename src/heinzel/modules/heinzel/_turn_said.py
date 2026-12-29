"""The words a Heinzel says between two steps are kept, so that every window shows them, also after a reload (ADR 0252).

An AI may write a sentence beside the call of a tool. hz carries out the call; the sentence is no answer, and it was
dropped. In a chat hz now writes it down when the AI's request has ended, before the step begins: its place in the
journal is its place in the answer. Its text lies in a body like the answer's, and what looks like a key is taken out
first. Nothing is kept of a job's run, and a text that is JSON is no sentence.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._answer_said",
    "heinzel.modules.heinzel._done_hidden",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._step_kinds",
]

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import ModelResponse, TextPart, ToolCallPart

from heinzel import HeinzelError
from heinzel.kernel._logging import log_event
from heinzel.modules.heinzel._answer_said import is_stray
from heinzel.modules.heinzel._done_hidden import hidden
from heinzel.modules.heinzel._engine import TurnDeps
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._step_kinds import SAID, is_data, switched_on

if TYPE_CHECKING:
    from pydantic_ai.models import ModelRequestContext

    from heinzel.modules.heinzel._job_turn import JobTurn
    from heinzel.modules.heinzel._session_crud import SessionCrud

MOST_LETTERS: Final = 2_000
"""One short sentence is asked for; whatever is longer is cut here."""

logger = logging.getLogger(__name__)


def words_beside(response: ModelResponse, outputs: "frozenset[str]") -> str:
    """What the AI wrote beside the call of a tool; empty when it calls none, or only delivers its answer."""
    if not any(isinstance(part, ToolCallPart) and part.tool_name not in outputs for part in response.parts):
        return ""
    texts = [part.content.strip() for part in response.parts if isinstance(part, TextPart)]
    return "\n\n".join(text for text in texts if not is_stray(text) and not is_data(text))


@dataclass
class KeepsWords(AbstractCapability[TurnDeps]):
    """Writes down what a Heinzel says before a step of its answer."""

    crud: "SessionCrud"
    session: str
    turn: str

    async def after_model_request(
        self, ctx: RunContext[TurnDeps], *, request_context: "ModelRequestContext", response: ModelResponse
    ) -> ModelResponse:
        """The response as it is; its words are in the journal then."""
        del ctx
        outputs = frozenset(tool.name for tool in request_context.model_request_parameters.output_tools)
        if said := words_beside(response, outputs):
            try:
                self._keep(said)
            except (
                HeinzelError,
                OSError,
                ValueError,
            ) as exc:  # the answer is worth more than a sentence on the way to it
                log_event(logger, "heinzel.said.failed", level=logging.WARNING, error=type(exc).__name__)
        return response

    def _keep(self, said: str) -> None:
        said = hidden(said)
        said = said if len(said) <= MOST_LETTERS else f"{said[: MOST_LETTERS - 1].rstrip()}…"
        repository = self.crud.repository
        with repository.control_writer(self.session) as writer:
            events = repository.control_read(self.session).events
            number = 1 + sum(event.kind == SAID and event.turn == self.turn for event in events)
            body = immutable_body(writer, "said", said, control=True)
            writer.append(SAID, key=f"{self.turn}-said-{number}", turn=self.turn, data=body.model_dump(mode="json"))


def keeps_words(
    crud: "SessionCrud", session: str, turn: str, job: "JobTurn | None"
) -> Sequence[AbstractCapability[TurnDeps]]:
    """What a turn needs for that: nothing in the run of a job, or where its person switched it off."""
    return [KeepsWords(crud, session, turn)] if job is None and switched_on() else []


__all__ = ["MOST_LETTERS", "KeepsWords", "keeps_words", "words_beside"]
