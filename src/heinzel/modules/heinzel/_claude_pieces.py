"""The words of a Claude Code answer while it is being written, for the screen of the person who waits for it.

Claude Code can print its events as they come instead of one result at the end. The words in them are shown at once and
are never more than that: what becomes the answer is the last event, the same closed result the other form prints, and
hz checks it as before. An answer that Claude Code or hz refuses leaves the screen, and nothing of it is kept. A turn
nobody watches, like a job, is asked for one result, and so is every request that runs without `ReplyPieces`, like the
one in which hz has the older conversation summed up.

The flags are the ones of every request with another form of the output. No tool, no settings and no server of this Mac
is any more open than there (`_claude_code`).

A file of its own, which no published hz has loaded: one that has replaced its files while it runs still holds the
older `_claude_code`.
"""

import json
import re
import threading
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Self, cast

from pydantic_core import from_json

from heinzel.kernel import ProcessOutcome
from heinzel.kernel._claude_code import command_flags
from heinzel.modules.heinzel._reply_shown import ReplyShown

if TYPE_CHECKING:
    from collections.abc import Callable

    from pydantic_ai import RunContext
    from pydantic_ai.capabilities.abstract import WrapModelRequestHandler
    from pydantic_ai.messages import ModelResponse
    from pydantic_ai.models import ModelRequestContext

MAX_PIECES: Final = 8 * 1024 * 1024
"""Bytes of all the events of one answer; the answer itself has the limit of every other one."""
PIECES_ENVIRONMENT: Final = {"CLAUDE_CODE_ENABLE_FINE_GRAINED_TOOL_STREAMING": "1"}
"""Without it the words come all at once when the last one is written: the API holds a field back until it is whole."""
_FORM: Final = ("stream-json", "--verbose", "--include-partial-messages")
_NEEDS: Final = frozenset(option for option in _FORM if option.startswith("-"))
_ANSWER: Final = "StructuredOutput"
"""What Claude Code calls the form in which it answers."""
_FIELDS: Final = ("summary", "question", "report")
"""What people read of an output, in the order the final message picks it (`_interactive_turn`)."""
_LISTED: Final = re.compile(r" {0,8}(-.*?)(?: {2,}|$)")
"""The options a line of the help defines; a description stands further right, or after two blanks."""
_MOST: Final = 16
_known: dict[tuple[str, str], bool] = {}
_known_lock = threading.Lock()


def pieces_flags(model: str | None) -> tuple[str, ...]:
    """The flags of every request, with the events as they come for the form of the output."""
    flags = command_flags(model)
    form = flags.index("--output-format") + 1
    return (*flags[:form], *_FORM, *flags[form + 1 :])


def offers_pieces(executable: Path, digest: str) -> bool | None:
    """Whether this exact program lists the options for it; None while nobody has read its help."""
    with _known_lock:
        return _known.get((str(executable), digest))


def remember_offer(executable: Path, digest: str, helps: str) -> None:
    """Keep what the program's own help lists."""
    found = [match[1] for line in helps.splitlines() if (match := _LISTED.match(line))]
    listed = {word for options in found for word in re.findall(r"(?<![\w-])--?[A-Za-z][\w-]*", options)}
    with _known_lock:
        if len(_known) >= _MOST:
            _known.clear()
        _known[str(executable), digest] = listed >= _NEEDS


def closed_result(outcome: ProcessOutcome, limit: int) -> ProcessOutcome:
    """What the program printed as if it had been asked for one result: the one event that is it, and nothing else."""
    results = [
        line for line in outcome.stdout.split("\n") if '"result"' in line and _read(line).get("type") == "result"
    ]
    result = results[0] if len(results) == 1 else ""
    return replace(outcome, stdout=result, truncated=outcome.truncated or len(result.encode()) > limit)


def _read(line: str) -> dict[str, object]:
    try:
        event: object = json.loads(line)
    except (ValueError, RecursionError):
        return {}
    return cast("dict[str, object]", event) if isinstance(event, dict) else {}


def _inside(event: dict[str, object], name: str) -> dict[str, object]:
    found = event.get(name)
    return cast("dict[str, object]", found) if isinstance(found, dict) else {}


def words(form: str, outputs: frozenset[str]) -> str:
    """What a person would read of an answer that is written so far; nothing for the call of a tool.

    A text that is the JSON of an output is none for people: hz reads it as that output. Whose arguments they are must
    be known first: those of a tool are for hz alone.
    """
    # A piece may end between the two halves of one sign; the first half waits for the second.
    whole = form.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "ignore")
    try:
        value: object = from_json(whole, allow_partial="trailing-strings")
    except ValueError:
        return ""
    if not isinstance(value, dict):
        return ""
    answer = cast("dict[str, object]", value)
    if answer.get("kind") == "tool":
        named = answer.get("name", "")
        if named not in outputs and not (named is None and len(outputs) == 1):
            return ""
        fields = _inside(answer, "arguments")
        return next((text for name in _FIELDS if isinstance(text := fields.get(name), str) and text), "")
    text = answer.get("text")
    if answer.get("kind") != "text" or not isinstance(text, str) or text.lstrip().startswith("{"):
        return ""
    return text


@dataclass
class ReplyPieces(ReplyShown):
    """Shows the words of each answer of a turn while Claude Code writes it.

    The bridge has one listener at a time, and this is it only while a request runs that has this hook. So whatever else
    hz asks the same model in private is never shown, and never taken for an answer that was cut off.
    """

    listen: "Callable[[Self | None], None]" = lambda _pieces: None
    """Tells the bridge who hears the lines of its next request."""
    _outputs: frozenset[str] = field(default=frozenset(), init=False)
    _writing: bool = field(default=False, init=False)
    _block: object = field(default=None, init=False)
    _form: str = field(default="", init=False)
    _read_at: int = field(default=0, init=False)

    @property
    def text(self) -> str:
        """The words of an answer that was cut off while it was written; nothing of one that came to its end."""
        return self._sent if self._writing else ""

    async def wrap_model_request(
        self,
        ctx: "RunContext[Any]",
        *,
        request_context: "ModelRequestContext",
        handler: "WrapModelRequestHandler",
    ) -> "ModelResponse":
        """Listen to this one request."""
        del ctx
        self.listen(self)
        try:
            return await handler(request_context)
        finally:
            self.listen(None)

    def begins(self, outputs: frozenset[str]) -> None:
        """Another request is made: whatever stands on the screen was no answer."""
        self._outputs, self._writing = outputs, True
        self._start(None)

    def ends(self, *, refused: bool) -> None:
        """The answer has come whole, or it is `refused` and leaves the screen."""
        self._writing = False
        if refused:
            self.show("")

    def _start(self, block: object) -> None:
        self._block, self._form, self._read_at = block, "", 0
        self.show("")

    def hear(self, line: str) -> None:
        """Take one line the program printed, and show the words that are new in it."""
        if not self._writing or '"stream_event"' not in line:
            return
        event = _inside(_read(line), "event")
        kind, index = event.get("type"), event.get("index")
        if kind == "content_block_start" and _inside(event, "content_block").get("name") == _ANSWER:
            self._start(index)  # Claude Code asks for its form again when the first one did not fit
        elif kind == "message_start":
            self._block = None  # the numbers of its blocks begin again
        elif kind == "content_block_delta" and index is not None and index == self._block:
            piece = _inside(event, "delta").get("partial_json")
            self._form += piece if isinstance(piece, str) else ""
            # A long one is read again only when it has grown by a part of itself; the whole answer comes in any case.
            if len(self._form) - self._read_at > len(self._form) >> 6:
                self._read_at = len(self._form)
                self.show(words(self._form, self._outputs))


__all__ = [
    "MAX_PIECES",
    "PIECES_ENVIRONMENT",
    "ReplyPieces",
    "closed_result",
    "offers_pieces",
    "pieces_flags",
    "remember_offer",
    "words",
]
