"""The words of a Claude Code answer while it is being written, for the screen of the person who waits for it.

Claude Code can print its events as they come and not only what is whole. The words in them are shown at once and are
never more than that: what becomes the answer are the same whole lines that every other request prints, and hz checks
them as before. An answer that Claude Code or hz refuses leaves the screen, and nothing of it is kept. A turn
nobody watches, like a job, is not asked for them, and neither is a request that runs without `ReplyPieces`, like the
one in which hz has the older conversation summed up.

The flags are the ones of every request and one more. No tool, no settings and no server of this Mac
is any more open than there (`_claude_code`).

A file of its own, which no published hz has loaded: one that has replaced its files while it runs still holds the
older `_claude_code`.
"""

__lazy_modules__ = ["heinzel.modules.heinzel._answer_said"]

import json
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, Self, cast

from pydantic_core import from_json

from heinzel.kernel._claude_code import command_flags
from heinzel.modules.heinzel._answer_said import growing
from heinzel.modules.heinzel._reply_shown import ReplyShown

if TYPE_CHECKING:
    from collections.abc import Callable

    from pydantic_ai import RunContext
    from pydantic_ai.capabilities.abstract import WrapModelRequestHandler
    from pydantic_ai.messages import ModelResponse
    from pydantic_ai.models import ModelRequestContext

    from heinzel.kernel import Effort

MAX_PIECES: Final = 8 * 1024 * 1024
"""Bytes of all the events of one answer; the answer itself has the limit of every other one (`_claude_wire`)."""
PIECES_ENVIRONMENT: Final = {"CLAUDE_CODE_ENABLE_FINE_GRAINED_TOOL_STREAMING": "1"}
"""Without it the words come all at once when the last one is written: the API holds a field back until it is whole."""
_FORM: Final = ("stream-json", "--verbose", "--include-partial-messages")
_NEEDS: Final = frozenset(option for option in _FORM if option.startswith("-"))
_ANSWER: Final = "StructuredOutput"
"""What Claude Code calls the form in which it answers."""
_LISTED: Final = re.compile(r" {0,8}(-.*?)(?: {2,}|$)")
"""The options a line of the help defines; a description stands further right, or after two blanks."""
_MOST: Final = 16
_known: dict[tuple[str, str], bool] = {}
_known_lock = threading.Lock()


def pieces_flags(model: str | None, effort: "Effort | None" = None) -> tuple[str, ...]:
    """The flags of every request, and beside them the one that prints the events as they come."""
    flags = command_flags(model, effort) if effort is not None else command_flags(model)
    form = flags.index("--output-format") + 1
    # An hz that has replaced its files while it runs asks for one result in its older words, without `--verbose`.
    return (*flags[:form], *_FORM, *(flag for flag in flags[form + 1 :] if flag not in _FORM))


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


def _read(line: str) -> dict[str, object]:
    try:
        event: object = json.loads(line)
    except (ValueError, RecursionError):
        return {}
    return cast("dict[str, object]", event) if isinstance(event, dict) else {}


def _inside(event: dict[str, object], name: str) -> dict[str, object]:
    found = event.get(name)
    return cast("dict[str, object]", found) if isinstance(found, dict) else {}


def _written(form: str, *, whole: bool = False) -> dict[str, object]:
    """The form as far as it is written, or only what is `whole` in it; empty while nothing can be told of it."""
    # A piece may end between the two halves of one sign; the first half waits for the second.
    signs = form.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "ignore")
    try:
        value: object = from_json(signs, allow_partial=True if whole else "trailing-strings")
    except ValueError:
        return {}
    return cast("dict[str, object]", value) if isinstance(value, dict) else {}


def _acts(answer: dict[str, object], outputs: frozenset[str]) -> bool:
    """Whether this form calls a tool, or may still turn out to."""
    named = answer.get("name", "")
    return answer.get("kind") == "tool" and named not in outputs and not (named is None and len(outputs) == 1)


def words(form: str, outputs: frozenset[str]) -> str:
    """What a person would read of an answer that is written so far; nothing for the call of a tool.

    A text that is the JSON of an output is none for people: hz reads it as that output. Whose arguments they are must
    be known first: those of a tool are for hz alone.
    """
    answer = _written(form)
    if _acts(answer, outputs):
        return ""
    if answer.get("kind") == "tool":
        return growing(_inside(answer, "arguments"), _inside(_written(form, whole=True), "arguments"))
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
    _beside: bool = field(default=False, init=False)
    """The answer calls a tool in one of its forms: hz does that and drops the words beside it, for they were written
    before anything was done."""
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
        self._outputs, self._writing, self._beside = outputs, True, False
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
            self._beside = self._beside or _acts(_written(self._form), self._outputs)
            self._start(index)  # Claude Code asks for its form again when the first one did not fit
        elif kind == "message_start":
            self._block, self._form, self._beside = None, "", False  # the numbers of its blocks begin again
        elif kind == "content_block_delta" and index is not None and index == self._block:
            piece = _inside(event, "delta").get("partial_json")
            self._form += piece if isinstance(piece, str) else ""
            # A long one is read again only when it has grown by a part of itself; the whole answer comes in any case.
            if not self._beside and len(self._form) - self._read_at > len(self._form) >> 6:
                self._read_at = len(self._form)
                self.show(words(self._form, self._outputs))


__all__ = [
    "MAX_PIECES",
    "PIECES_ENVIRONMENT",
    "ReplyPieces",
    "offers_pieces",
    "pieces_flags",
    "remember_offer",
    "words",
]
