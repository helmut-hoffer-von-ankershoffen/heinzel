"""A plain yes to what the Heinzel itself has just offered is an order as well (ADR 0239).

“Shall I save Porto as your place “home”?” “Yes.” “Nothing has been saved yet. Shall I save it?” `PlainOrder` finds no
order in a bare yes, so its person said it again and again. Here the order is the offer, word for word from hz's own
record of the answer right before. An answer that leaves it undone and called nothing goes back once, with that offer.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._answer_language",
    "heinzel.modules.heinzel._answer_said",
    "heinzel.modules.heinzel._engine",
]

import contextlib
import re
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Final

from pydantic_ai import ModelRetry

from heinzel import HeinzelError
from heinzel.modules.heinzel._answer_language import ANOTHER, OPEN, written_in
from heinzel.modules.heinzel._answer_said import answer_of
from heinzel.modules.heinzel._engine import Outcome, TurnDeps
from heinzel.modules.heinzel._plain_order import PlainOrder, leaves_it_undone, wants_a_yes

if TYPE_CHECKING:
    from pydantic_ai import RunContext

    from heinzel import SessionEvent
    from heinzel.modules.heinzel._session_crud import SessionCrud

_AGAIN: Final = (
    "Your person has not seen this answer. You had offered them: «{offer}» They said yes to that, so it is an order "
    "now, and nothing was done for it yet. If one of your tools can do it, call it now, then say in a sentence what "
    "you did. Never ask again whether you shall. Only if something is missing that you can't find out, ask for that "
    "one thing. If no tool can do it, say so. {language}Never write the name of a tool, and never mention this note."
)
_LONGEST_YES: Final = 60
_LONGEST_OFFER: Final = 400
_YES: Final = (
    r"(?:yes|yeah|yep|yup|ok|okay|sure|of course|certainly|absolutely|definitely|gladly|please(?: do)?|"
    r"do (?:it|that|so)|go ahead|go for it|save it|exactly|correct|right|"
    r"ja|jo|jep|klar|na klar|gerne?|bitte|natürlich|sicher|unbedingt|genau|richtig|passt|einverstanden|in ordnung|"
    r"(?:mach|tu) (?:das|es)|mach|leg los|speicher(?:e|s)?(?: (?:das|es|ihn|sie))?|👍)"
)
_ONLY_YES: Final = re.compile(rf"{_YES}(?: (?:{_YES}|mal|doch|now|jetzt|thanks|thank you|danke))*")
"""All of a message, in small letters and without its marks. “Thanks” alone may be a no."""
_PART: Final = re.compile(r"(?<=[.!?])[\"'”“\u2019»)*_]*\s+|\n+")
_OFFER: Final = re.compile(
    r"\b(?:shall|should|may)\s+I\b|\b(?:(?:do|would)\s+you\s+(?:want|like)|want)\s+me\s+to\b|"
    r"\b(?:soll|darf)\s+ich\b|\b(?:möchtest|willst)\s+du,?\s+dass\s+ich\b|"
    r"\bif\s+you(?:'d)?\s+(?:like|want|wish),?\s+I(?:\s+can|\s+could|\s+will|'ll)\b|"
    r"\bI(?:\s+can|\s+could|\s+will|'ll)\b[^.!?\n]{0,200}\bif\s+you(?:'d)?\s+(?:like|want|wish)\b|"
    r"\bwenn\s+du\s+(?:willst|magst|möchtest),?\s+\w+\s+ich\b|\bich\s+kann\b[^.!?\n]{0,200}\bwenn\s+du\s+(?:willst|magst|möchtest)\b",
    re.IGNORECASE,
)
_CHOICE: Final = re.compile(r"\b(?:or|oder|which|welche\w*|whom?|wen|wem)\b", re.IGNORECASE)
_WORDS_ONLY: Final = re.compile(
    r"\b(?:tell|show|give|read)\s+you\b|\b(?:explain|describe|elaborate|continue|go\s+on|summari[sz]e|translate|suggest|"
    r"compare|erklär\w*|beschreib\w*|erzähl\w*|zeigen|vorlesen|weitermachen|fortfahren|zusammenfassen|übersetz\w*|"
    r"vorschlagen|vergleichen)\b",
    re.IGNORECASE,
)
"""What only an answer does: no tool is missing there."""
_VAGUE: Final = re.compile(
    r"\bI\s+(?:do|go|start|begin|proceed)\b|\bme\s+to\s+(?:do|go|start|begin|proceed)\b|"
    r"\bich\s+(?:das|es|so|damit|jetzt)?\s*(?:tun|machen|loslegen|anfangen|beginnen|weiter)\b",
    re.IGNORECASE,
)
"""“Shall I do that?”: what it is stands before it, and so may what it costs."""
_NOT_YET: Final = re.compile(
    r"(?:\b(?:not|nothing|never)|n't)\b[^.!?\n]{0,60}\byet\b|\bnoch\s+(?:nicht|nichts|kein\w*)\b", re.IGNORECASE
)
_SMALL: Final = 3
"""Words up to so many letters say nothing about what is offered."""


def is_yes(text: str) -> bool:
    """Whether a message is a yes and nothing else."""
    if len(text) > _LONGEST_YES or "?" in text:
        return False
    return _ONLY_YES.fullmatch(" ".join(re.findall(r"[^\W_]+|👍", text.casefold()))) is not None


def _parts(text: str) -> list[str]:
    return [part for each in _PART.split(text.replace("\u2019", "'")) if (part := each.strip(" \t*_>#-"))]


def _asks(part: str) -> bool:
    return part.rstrip("\"'”“\u2019»)*_ ").endswith("?")


def the_offer(text: str) -> str:
    """The one thing an answer offers to do, in its own words; empty when there is none, or its person has to choose.

    Empty too when it spends, leaves this Mac or is gone for good, and when it is only about more words.
    """
    parts = _parts(text)
    offers = [each for each in parts if _OFFER.search(each)]
    if len(offers) != 1 or any(_asks(each) and each != offers[0] for each in parts):
        return ""
    offer = offers[0]
    if len(offer) > _LONGEST_OFFER or _CHOICE.search(offer) or _WORDS_ONLY.search(offer):
        return ""
    return "" if wants_a_yes(text if _VAGUE.search(offer) else offer) else offer


def _words(text: str) -> set[str]:
    return {each for each in re.findall(r"[^\W_]+", text.casefold()) if len(each) > _SMALL and each != "shall"}


def _names_a_tool(answer: str, tools: Collection[str]) -> bool:
    """Whether the raw name of a tool stands in it; a name of one word, such as “run”, may be a word."""
    return any("_" in each and re.search(rf"(?<!\w){re.escape(each)}(?!\w)", answer) for each in tools)


def left_undone(answer: str, offer: str, tools: Collection[str] = ()) -> bool:
    """Whether an answer to that yes, whose turn called nothing, leaves what was offered undone.

    A question of another kind is right: something may be missing.
    """
    parts = _parts(answer)
    if any(_asks(each) and (not _OFFER.search(each) or _CHOICE.search(each)) for each in parts):
        return False
    wanted = _words(offer)
    again = any(2 * len(wanted & _words(each)) >= len(wanted) > 0 for each in parts if _OFFER.search(each))
    return again or leaves_it_undone(answer) or _NOT_YET.search(answer) is not None or _names_a_tool(answer, tools)


def said_right_before(
    crud: "SessionCrud",
    session: str,
    events: Iterable["SessionEvent"],
    accepted: "SessionEvent",
    before: Sequence["SessionEvent"],
) -> str:
    """The Heinzel's answer that stood right before this message, from hz's record; empty when there is none.

    `before`: the last exchange this turn may hear of, a message with its answer.
    """
    talk = [each for each in events if each.kind in {"message.accepted", "message.replied"} and each.seq < accepted.seq]
    if not talk or not before or talk[-1].kind != "message.replied" or talk[-1].key != before[-1].key:
        return ""  # another message came between, or the answer was still being written
    with contextlib.suppress(HeinzelError, OSError, ValueError):
        said = crud.read_message(session, talk[-1])
        return said.text if said.status == "completed" else ""
    return ""


@dataclass
class YesOrder(PlainOrder):
    """Gives an answer back once that leaves undone what its person has just said yes to."""

    offer: str = ""
    """What the Heinzel had offered, in its own words."""
    tools: Collection[str] = ()

    async def after_output_validate(self, ctx: "RunContext[TurnDeps]", *, output_context: object, output: Any) -> Any:  # noqa: ANN401 - the keyword names and types are fixed by Pydantic's public protocol
        """The output as it is, unless it is the first that leaves the offer undone.

        Also after another look has asked, such as `DeedCheck`: that one may be why it says now that nothing is done.

        Raises:
            ModelRetry: If it does; the model hears its offer as the order.
        """
        del output_context
        if ctx.partial_output or self._asked or self._called or not isinstance(output, Outcome):
            return output
        most = ctx.usage_limits.request_limit if ctx.usage_limits is not None else None
        # Without room for another try this answer is worth more than none.
        if ctx.retry >= ctx.max_retries or (most is not None and ctx.usage.requests >= most):
            return output
        if left_undone(answer_of(dict(output)), self.offer, self.tools) and not self.stranger():
            self._asked = True
            self.again()
            raise ModelRetry(_AGAIN.format(offer=self.offer, language=self._language()))
        return output

    def _language(self) -> str:
        told = next((each for each in map(written_in, (self.wish, self.offer)) if each not in {"", OPEN, ANOTHER}), "")
        return f"Write in {told}. " if told else "Write in the language of that offer. "


def or_a_yes(order: PlainOrder, before: str, tools: Collection[str]) -> PlainOrder:
    """The look at a turn's answer when its person only says yes to an offer in `before`; else `order` as it is."""
    offer = the_offer(before) if is_yes(order.wish) else ""
    return YesOrder(order.wish, order.stranger, order.again, offer=offer, tools=tools) if offer else order


__all__ = ["YesOrder", "is_yes", "left_undone", "or_a_yes", "said_right_before", "the_offer"]
