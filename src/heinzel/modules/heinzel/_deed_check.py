"""Whether a chat's answer says something was done, or is being done, while its turn did nothing (ADR 0239).

Now and then an AI answers “I've passed your message on to Nele” and made no call at all. Its person believes that. hz
knows every call of the turn, so an answer that reads like a deed after a turn that only read is given back
once: do it now, or say plainly that it is not done. The words are only what makes hz ask. A false alarm costs one short
request and changes nothing.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._answer_said",
    "heinzel.modules.heinzel._direct_tools",
    "heinzel.modules.heinzel._meant_tool",
]

import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING, Any, Final, cast

from pydantic_ai import ModelRetry
from pydantic_ai.capabilities import AbstractCapability

from heinzel.modules.heinzel._answer_said import answer_of
from heinzel.modules.heinzel._direct_tools import REFUSED, what_it_did
from heinzel.modules.heinzel._engine import Outcome, TurnDeps
from heinzel.modules.heinzel._meant_tool import MeantTool

if TYPE_CHECKING:
    from pydantic_ai import RunContext
    from pydantic_ai.messages import ToolCallPart
    from pydantic_ai.tools import ToolDefinition

    from heinzel.modules.heinzel._direct_tools import TurnToolbox
    from heinzel.modules.heinzel._job_turn import JobTurn
    from heinzel.modules.heinzel._plain_order import PlainOrder

_AGAIN: Final = (
    "Your person has not seen this answer. It reads as if you had just sent, written, set or changed something, but in "
    "this turn nothing was. If your person asked for that, do it now with its tool; only if no tool can do it, say "
    "plainly that it is not done. If they did not, or the words stand in a text you drafted, or mean something from "
    "before: write the same answer again, clear about who did what and when, and do not say that nothing was done. "
    "Keep to the language of the talk, never write the name of a tool, and never mention this note."
)
_ONLY_READS: Final = re.compile(r"_(?:list|read|search|find|count|look|details)$")
"""How hz's own tools are named that change nothing. Any other call may be the deed the answer speaks of."""

_NOW: Final = r"(?:(?:now|just|already|also|then|gladly|happily)\s+)*"
_DONE: Final = (
    r"(?:sent|passed\s+(?:\S+\s+){0,6}?on|forwarded|told|informed|notified|asked|messaged|noted|saved|recorded|"
    r"remembered|scheduled|created|deleted|removed|renamed|paused|cancel(?:l|)ed|booked|arranged|changed|updated|"
    r"moved|added(?!\s+(?:\S+\s+){0,5}?up\b)|started|stopped|let\s+(?:\S+\s+){1,4}?know|set\s+(?:\S+\s+){0,4}?(?:up|for|to)|"
    r"(?:written|wrote)\s+(?:\S+\s+){0,6}?(?:to|into|down)|made\s+(?:a\s+|sure\s+)?(?:note|reminder))"
)
_DOING: Final = r"(?:sending|passing|forwarding|telling|informing|asking|messaging|noting|saving|scheduling|setting)"
_GERMAN_DONE: Final = (
    r"(?:weitergegeben|weitergeleitet|geschickt|gesendet|verschickt|ausgerichtet|gesagt|mitgeteilt|informiert|gefragt|"
    r"geschrieben|notiert|gespeichert|gemerkt|eingetragen|vermerkt|angelegt|eingerichtet|eingestellt|geplant|erstellt|"
    r"gelöscht|entfernt|umbenannt|pausiert|abgesagt|gebucht|geändert|aktualisiert|verschoben|hinzugefügt|gestellt|"
    r"gestartet|gestoppt|bescheid\s+gegeben)"
)
_THING: Final = r"(?:message|answer|reminder|note|job|entry|helper|task|appointment)s?"
_DEED: Final = re.compile(
    rf"\bI(?:'ve|\s+have)?\s+{_NOW}{_DONE}\b"
    rf"|\bI'm\s+{_NOW}{_DOING}\b|\bI\s+am\s+{_NOW}{_DOING}\b"
    rf"|\b(?:the|your|a|an|my)\s+(?:\S+\s+)?{_THING}(?:\s+(?:to|for)\s+\S+)?\s+(?:is|are|has\s+been|have\s+been)\s+{_NOW}"
    r"(?:sent|set|saved|noted|created|scheduled|started|running|on\s+(?:its|their|the)\s+way)\b"
    r"|^[^\w\n]*(?:done|erledigt)\b\s*[.,;!\u2013-]"
    r"|^[^\w\n]*(?:noted|saved|sent|scheduled|notiert|gespeichert|gemerkt|gesendet|verschickt)\b\s*[.,:;!\u2013-]"
    rf"|\bich\s+habe?\b[^.!?\n]{{0,120}}\b{_GERMAN_DONE}\b|\bhabe\s+ich\b[^.!?\n]{{0,120}}\b{_GERMAN_DONE}\b"
    r"|\b(?:ich\s+(?:gebe|sage)|(?:gebe|sage)\s+ich)\b[^.!?\n]{0,60}\bbescheid\b"
    r"|\b(?:ich\s+(?:schicke|sende|schreibe|informiere|frage(?!\s+mich))|(?:schicke|sende|schreibe|informiere|frage)\s+ich)"
    r"\s+(?!dir\b)"
    r"|\b(?:ich\s+(?:gebe|leite)|(?:gebe|leite)\s+ich)\b[^.!?\n]{0,60}\bweiter\b"
    r"|\b(?:ich\s+(?:merke|notiere)|(?:merke|notiere)\s+ich)\s+(?:mir|es|das)\b(?!\s+(?:an|,))",
    re.IGNORECASE | re.MULTILINE,
)
"""Something is said to be done, or on its way."""
_WILL_DO: Final = re.compile(
    r"\bI(?:'ll|\s+will|'m\s+going\s+to)\s+(?:now\s+|also\s+|then\s+|gladly\s+)*(?:create|set|add(?!\s+that\b)|change|move|rename|save|draw|"
    r"remove|pause|schedule|make(?!\s+(?:sure|it|this|do|an?\s+(?:suggestion|proposal|guess|point))\b)|remind(?=\s+you\s+(?:every|each|at|on|to|in|tomorrow)\b))\b"
    r"|\b(?:ich\s+(?:lege|richte|stelle|trage)|(?:lege|richte|stelle|trage)\s+ich)\b[^.!?\n]{0,120}?\b(?:an|ein|um)\s*(?=[.,:;!]|$)"
    r"|\b(?:ich\s+(?:erstelle|speichere|ändere|verschiebe|pausiere|erinnere(?!\s+mich))"
    r"|(?:erstelle|speichere|ändere|verschiebe|pausiere|erinnere)\s+ich(?!\s+mich))\b",
    re.IGNORECASE | re.MULTILINE,
)
"""A promise: an answer is the end of the turn, so what it only announces never happens."""
_OFFERED: Final = re.compile(
    r"\b(?:tell|ask)\s+me\b|\bsag\w*\b|\bbestätig\w*\b|\bconfirm\w*\b|\bonce\b|\bsobald\b|\bsay\b|\band\s+I(?:'ll|\s+will)\b|[,;]\s*dann\s+\w+\s+ich\b",
    re.IGNORECASE,
)
"""It waits for a word of the person first: “Tell me when, and I'll set it up.”"""
_UP_TO_THEM: Final = re.compile(
    r"\b(?:if|unless|once\s+you|when\s+you|as\s+soon\s+as\s+you|wenn\s+du|falls|sobald\s+du|sofern|after\s+your|nach\s+deine\w*)\b|\?",
    re.IGNORECASE,
)
"""It asks, or waits for the person: an offer and no deed."""
_NOT: Final = re.compile(
    rf"\b(?:nicht|nichts|kein(?:e|en|em|er)?|nie|noch\s+nie)\b|\b{_DONE}\s+nothing\b", re.IGNORECASE
)
_SENTENCE: Final = re.compile(r"[^.!?\n]+[.!?]*")
_QUOTED: Final = re.compile(r"“[^”]*”|„[^“”]*[“”]|\"[^\"\n]*\"|```.*?```|^>.*$", re.DOTALL | re.MULTILINE)
"""What stands in quotes, in a block or behind a “>”: somebody else's words, or a draft for the person."""


_DRAFT: Final = re.compile(
    r"\n[^\w\n]*(?:(?:subject|betreff)\W*:|(?:dear|hi|hello|hey|hallo|liebe[rs]?|guten\s+(?:tag|morgen|abend)|"
    r"sehr\s+geehrte[rs]?)\b).*",
    re.IGNORECASE | re.DOTALL,
)
"""From its subject or its greeting on, a letter for the person to use: it speaks in their name."""


def claims(text: str) -> bool:
    """Whether an answer reads as if its Heinzel had done something just now, or were doing it."""
    plain = _DRAFT.sub("", _QUOTED.sub("“”", text.strip().replace("\u2019", "'")))
    return any(
        (_DEED.search(sentence) or (_WILL_DO.search(sentence) and not _OFFERED.search(sentence)))
        and not _NOT.search(sentence)
        and not _UP_TO_THEM.search(sentence)
        for sentence in _SENTENCE.findall(plain)
    )


@dataclass
class DeedCheck(AbstractCapability[TurnDeps]):
    """Gives an answer back once that speaks of a deed after a turn that did nothing."""

    did: Callable[[str, Mapping[str, object], str], str]
    """What a call did: `read`, `change` or `proposal` (`_direct_tools.what_it_did`)."""
    _acted: bool = field(default=False, init=False)
    _asked: bool = field(default=False, init=False)

    def has_asked(self) -> bool:
        """Whether it has given an answer of this turn back."""
        return self._asked

    async def after_tool_execute(
        self,
        ctx: "RunContext[TurnDeps]",
        *,
        call: "ToolCallPart",
        tool_def: "ToolDefinition",
        args: dict[str, Any],
        result: Any,  # noqa: ANN401 - Pydantic's own word for what a tool gives back
    ) -> Any:  # noqa: ANN401 - as above
        """Remember that the turn did something; also a card for the person is something to speak of."""
        del ctx, call
        name, said = tool_def.name, result if isinstance(result, str) else ""
        if not said.startswith(REFUSED) and not _ONLY_READS.search(name) and self.did(name, args, said) != "read":
            self._acted = True
        return result

    async def after_output_validate(self, ctx: "RunContext[TurnDeps]", *, output_context: object, output: Any) -> Any:  # noqa: ANN401 - the keyword names and types are fixed by Pydantic's public protocol
        """The output as it is, unless it is the first that speaks of a deed nobody did.

        Raises:
            ModelRetry: If it is; the model hears that nothing was done.
        """
        del output_context
        if ctx.partial_output or self._acted or self._asked or not isinstance(output, Outcome):
            return output
        if claims(answer_of(dict(output))):
            self._asked = True
            raise ModelRetry(_AGAIN)
        return output


def _with_words(answer: Mapping[str, Any]) -> bool:
    """Whether it says something to its person, or asks, and proposes no work beside it."""
    said, asks = answer.get("report"), answer.get("question")
    proposes = answer.get("draft") or answer.get("amendment")
    return isinstance(said, str) and bool(said.strip()) and not proposes and (bool(asks) or not answer.get("reason"))


class WordsAreAnAnswer(AbstractCapability[TurnDeps]):
    """In a chat, takes the tick “nothing to do” off an answer that has words in it.

    A small model ticks it beside a good answer, since it had nothing to do but answer. `Outcome` refuses that without
    a reason, which is right for a run: its silence needs one. Here it cost a second request for the same words.
    """

    async def before_output_validate(
        self,
        ctx: "RunContext[TurnDeps]",
        *,
        output_context: object,
        output: str | dict[str, Any],
    ) -> str | dict[str, Any]:
        """The model's own output, without that tick when it stands beside words for the person."""
        del output_context
        if ctx.partial_output:
            return output
        try:
            read: object = json.loads(output) if isinstance(output, str) else output
        except ValueError:
            return output  # what is no JSON is refused as before
        if not isinstance(read, dict):
            return output
        answer = cast("dict[str, Any]", read)
        if answer.get("nothing_to_do") is not True or not _with_words(answer):
            return output
        kept = {**answer, "nothing_to_do": False}
        return json.dumps(kept) if isinstance(output, str) else kept


def checks_of(
    toolbox: "TurnToolbox | None", job: "JobTurn | None", order: "PlainOrder | None" = None
) -> Sequence[AbstractCapability[TurnDeps]]:
    """What a turn's tools bring along, and in a chat these looks at its answer; a run has checks of its own.

    `order`: the look at whether what the person told it to do is left undone.
    """
    own = [MeantTool(), *(toolbox.capabilities if toolbox is not None else [])]
    if job is not None:
        return own
    deeds = DeedCheck(partial(what_it_did, toolbox))
    if (goes_after := getattr(order, "goes_after", None)) is not None:  # `YesOrder` may ask once more after this one
        goes_after(deeds.has_asked, deeds.did)
    return [*own, WordsAreAnAnswer(), *([order] if order is not None else []), deeds]


__all__ = ["DeedCheck", "WordsAreAnAnswer", "checks_of", "claims"]
