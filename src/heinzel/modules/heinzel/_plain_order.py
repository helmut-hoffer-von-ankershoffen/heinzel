"""Whether a chat's answer to a plain order only says that it is not done, and asks if it shall be done (ADR 0239).

“Remember that Nele is allergic to nuts.” “I haven't saved that yet. Shall I?” Its person has said it already, and has
to say it twice. hz knows the turn called nothing, so it gives such an answer back once: do it now. The words only
decide whether hz asks; what is missing, and what waits for a yes, the model may still ask for.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._answer_said"]

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final

from pydantic_ai import ModelRetry
from pydantic_ai.capabilities import AbstractCapability

from heinzel.modules.heinzel._answer_said import answer_of
from heinzel.modules.heinzel._engine import Outcome, TurnDeps

if TYPE_CHECKING:
    from pydantic_ai import RunContext
    from pydantic_ai.messages import ToolCallPart
    from pydantic_ai.tools import ToolDefinition

ASKED_AGAIN: Final = "order:again"
"""How the record of a turn calls that hz asked once more; no deed of the Heinzel's."""
_AGAIN: Final = (
    "Your person has not seen this answer. What they asked of you here is their yes already, and nothing was done for "
    "it. If one of your tools can do it, do it now, then say in a sentence what you did. Only if something is missing "
    "that you can't find out, such as whom they mean, ask for that one thing; whoever you tell something finds out the "
    "rest without you. If no tool can do it, say so. Leave your "
    "earlier answers alone. Keep to the language of the talk, never write the name of a tool, and never mention this "
    "note."
)
_NOBODY_ASKED: Final = (
    "Your person has not seen this answer. They told you to ask the others, and nobody was asked yet: the list is hz's "
    "record, no answer of theirs. Write to them with message_send now, then tell what each one answers. Never mention "
    "this note."
)
_OPENERS: Final = r"(?:please|bitte|and|und|then|dann|ok(?:ay)?|so|also|now|jetzt|oh|hey|hi|hello|hallo)"
_BEFORE: Final = (
    rf"(?:{_OPENERS}[,!]?\s+|(?!{_OPENERS}[,!])[A-ZÄÖÜ]\w+[,!]\s+|"
    r"(?:can|could|will|would)\s+you\s+|(?:kannst|könntest|würdest|magst)\s+du\s+)*"
)
"""What may stand before an order. Each word fits one of these only: with two ways to read it, every further one would
double the work."""
_ENGLISH: Final = (
    r"(?:remember|note|keep|save|store|record|write|put|tell|ask|let|inform|remind|wake|make|create|add|change|set|move|"
    r"take|fix|undo|replace|swap|cut|sort|shorten|edit|update|copy|crop|circle|rename|call|name|give|wear|pause|stop|resume|start|retire|follow|tag|link|draw|turn)"
)
_GERMAN: Final = (
    r"(?:merk|notier|schreib|speicher|halt|trag|sag|frag|bitte|informier|erinner|weck|mach|erstell|leg|änder|stell|"
    r"nimm|nehm|ersetz|tausch|kürz|sortier|kopier|korrigier|streich|verschieb|benenn|nenn|gib|setz|trag|zieh|pausier|stopp|starte|schick|folg|verknüpf|zeichne)(?:e|en)?"
)
_ORDER: Final = re.compile(rf"^\W*{_BEFORE}(?:{_ENGLISH}|{_GERMAN})\b", re.IGNORECASE)
_ORDER_AFTER: Final = re.compile(
    rf",\s*(?:and|und)\s+{_BEFORE}(?:{_ENGLISH}|{_GERMAN})\b(?!\s+(?:me|us|mir|uns|mal)\b)", re.IGNORECASE
)
"""“The water one only until 15:00, and give it a green hat”: the order comes second."""
_NONE_AFTER: Final = re.compile(
    r"\b(?:if|when|whether|unless|once|wait|(?:until|bis)(?!\s+(?:um\s+)?(?:\d|noon|midnight|mittag|mitternacht))|"
    r"wenn|falls|ob|sobald|warte|not|never|no|nicht|nie|kein\w*|I|we|he|she|they|ich|wir|er|sie)\b|n['\u2019]t\b",
    re.IGNORECASE,
)
"""Before the comma: a condition, a no, or somebody who does something; then what follows is no order of its own."""
_WANTS: Final = re.compile(
    rf"^\W*{_BEFORE}(?:I\s+(?:need|want)|I'd\s+like|ich\s+(?:brauche|will|möchte|hätte\s+gerne?))\s+(?:bitte\s+)?"
    r"(?:(?:noch\s+)?(?:two|three|four|five|\d+|zwei|drei|vier|fünf|weitere)|one\s+more|another|more|noch\s+(?:einen?|eins|mehr))\b",
    re.IGNORECASE,
)
"""“I need three more: one says good night.” It counts only beside an answer that offers just that."""
_WORDS_ONLY: Final = re.compile(
    rf"^\W*{_BEFORE}(?:tell|ask|give|make|write|let|sag|frag|gib|mach|schreib|erzähl)e?\s+(?:me|us|mir|uns|mal)\b",
    re.IGNORECASE,
)
"""What only wants an answer: “tell me a joke”."""
_ITS_QUESTION_IS_RIGHT: Final = re.compile(
    r"\b(?:e-?mails?|mails?|sms|post(?:e|en)?|publish|buy|order|book|pay|transfer|spend|delete|erase|wipe|remove|"
    r"send|money|geld|euros?|dollars?|everything|alles|"
    r"schick\w*(?!\s+(?:\S+\s+){1,4}?in\s+(?:den\s+)?(?:ruhestand|rente)\b)|"
    r"(?:all|every|alle[nrs]?)(?!\s+(?:\w+\s+)?(?:(?:other|second)\s+)?(?:\w+day|day|morning|noon|evening|night|week|month|year|"
    r"hour|minute|hours|minutes|days|weeks|minuten|stunden|tage|wochen|monate)\b)|"
    r"kauf\w*|bestell\w*|buch(?:e|en)?|bezahl\w*|überweis\w*|lösch\w*|entfern\w*|veröffentlich\w*|for\s+good|endgültig)\b|[€$]",
    re.IGNORECASE,
)
"""What spends, leaves this Mac, is gone for good or goes through all there is: there a question before it is right."""
_OFFER: Final = re.compile(
    r"\b(?:(?:shall|should)\s+I\b|(?:do|would)\s+you\s+(?:want|like)\s+me\s+to|(?:tell|ask)\s+me\s+(?:again\s+)?(?:to|and)|"
    r"(?:just\s+)?say\s+[\"'\u201c\u2018]?(?:save|yes|go|do)|soll\s+ich|(?:möchtest|willst)\s+du,?\s+dass\s+ich|"
    r"sag\s+(?:mir\s+)?(?:einfach\s+|kurz\s+)?(?:bescheid|ja|[\"'\u201e]))",
    re.IGNORECASE,
)
_UNDONE: Final = re.compile(
    r"\b(?:not|n't|never|nothing|nicht|noch\s+nicht|nichts|kein\w*)\b|n't\b|\b(?:first|before|zuerst|bevor)\b",
    re.IGNORECASE,
)
_PASSED_ON: Final = re.compile(
    rf"^\W*{_BEFORE}(?:tell|ask|let|inform|remind|sag|frag|informier|schreib|gib)e?\s+(?!me\b|us\b|mir\b|uns\b)",
    re.IGNORECASE,
)
"""Something for somebody else to hear: they find out themselves what is missing, so no question about it is right."""
_ASK_THEM: Final = re.compile(
    rf"^\W*{_BEFORE}(?:ask|frage?)\s+(?:everybody|everyone|them|all|the\s+others|alle|die\s+anderen|jeden)\b",
    re.IGNORECASE,
)
"""“Ask everybody how they are”: only a message to them does that."""
_WHOM: Final = re.compile(
    r"\b(?:whom?|wen|wem|(?:which|welche\w*)(?!\s+(?:time|day|hour|(?:uhr)?zeit|stunde|tag)\b))\b", re.IGNORECASE
)
_CHOICE: Final = re.compile(r"\b(?:or|oder|which|welche\w*|who|wen|wem)\b", re.IGNORECASE)
_SENTENCE: Final = re.compile(r"[^.!?\n]+[.!?]*")


def wants_a_yes(text: str) -> bool:
    """Whether what is asked for spends, leaves this Mac or is gone for good, so that a question before it is right."""
    return _ITS_QUESTION_IS_RIGHT.search(text) is not None


def _comes_second(sentence: str) -> bool:
    """Whether an order follows behind “, and” in a sentence that asks nothing, and sets no condition before it."""
    found = _ORDER_AFTER.search(sentence)
    asks = sentence.rstrip().endswith("?")
    return found is not None and not asks and not _NONE_AFTER.search(sentence[: found.start()])


def orders(text: str) -> bool:
    """Whether a person's message tells the Heinzel to do something that needs no second yes."""
    if wants_a_yes(text):
        return False
    return any(
        (_ORDER.search(each) and not _WORDS_ONLY.search(each)) or _WANTS.search(each) or _comes_second(each)
        for each in _SENTENCE.findall(text.strip())
    )


def leaves_it_undone(text: str, wish: str = "") -> bool:
    """Whether an answer says that nothing is done yet and offers to do it, without a choice its person has to make.

    When the `wish` is to tell somebody something, any question but whom to tell leaves it undone.
    """
    said = _SENTENCE.findall(plain := text.replace("\u2019", "'"))
    if _UNDONE.search(plain) is None:
        return False
    if any(_PASSED_ON.search(each) for each in _SENTENCE.findall(wish.strip())):
        asks = [each for each in said if each.rstrip().endswith("?")]
        return bool(asks) and not any(_WHOM.search(each) for each in asks)
    offer = next((each for each in said if _OFFER.search(each)), None)
    return offer is not None and not _CHOICE.search(offer)


@dataclass
class PlainOrder(AbstractCapability[TurnDeps]):
    """Gives an answer back once that leaves a plain order undone and asks whether to do it."""

    wish: str = ""
    """The person's own words; empty when somebody or something else wrote them."""
    stranger: Callable[[], bool] = lambda: False
    """Whether words somebody else may have written are in this turn: then nothing is pressed for."""
    again: Callable[[], None] = lambda: None
    """Records that hz asked once more."""
    _called: bool = field(default=False, init=False)
    _asked: bool = field(default=False, init=False)
    _tools: set[str] = field(default_factory=set[str], init=False)

    async def after_tool_execute(
        self,
        ctx: "RunContext[TurnDeps]",
        *,
        call: "ToolCallPart",
        tool_def: "ToolDefinition",
        args: dict[str, Any],
        result: Any,  # noqa: ANN401 - Pydantic's own word for what a tool gives back
    ) -> Any:  # noqa: ANN401 - as above
        """Remember that the turn called something: a card, a refusal or what it read may be why it asks."""
        del ctx, tool_def, args
        self._called = True
        self._tools.add(call.tool_name.rsplit("__", 1)[-1])
        return result

    async def after_output_validate(self, ctx: "RunContext[TurnDeps]", *, output_context: object, output: Any) -> Any:  # noqa: ANN401 - the keyword names and types are fixed by Pydantic's public protocol
        """The output as it is, unless it is the first that leaves a plain order undone.

        Raises:
            ModelRetry: If it does; the model hears that the order is a yes.
        """
        del output_context
        if ctx.partial_output or self._asked or ctx.retry or not isinstance(output, Outcome):
            return output
        if self._only_read_the_list() and not self.stranger():
            self._asked = True
            self.again()
            raise ModelRetry(_NOBODY_ASKED)
        if (
            not self._called
            and orders(self.wish)
            and leaves_it_undone(answer_of(dict(output)), self.wish)
            and not self.stranger()
        ):
            self._asked = True
            self.again()
            raise ModelRetry(_AGAIN)
        return output

    def _only_read_the_list(self) -> bool:
        """Whether the person had the others asked, and the turn read the list and wrote to nobody."""
        told = any(_ASK_THEM.search(each) for each in _SENTENCE.findall(self.wish.strip()))
        return told and "heinzel_list" in self._tools and "message_send" not in self._tools


__all__ = ["ASKED_AGAIN", "PlainOrder", "leaves_it_undone", "orders", "wants_a_yes"]
