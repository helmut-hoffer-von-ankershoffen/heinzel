"""Whether the person's own message names the model or the effort of a job (ADR 0227).

A Heinzel may think that a job needs more; what costs more than now is then a card. Where the person has said “do this
one with Opus, high effort” it is their word, and counts at once. hz looks for that word itself and does not take the
Heinzel's word for it.

The names of models and efforts are ordinary words: Max is a neighbour, a fable is read to children, the tide is high.
So a model counts only right behind a word that takes it (“with Opus”, “use Opus”) in a piece that wishes for something,
and an effort only beside the word effort or thinking, or right behind the model. What is quoted, passed on or told of
yesterday is no wish. Whatever hz is not sure of is a card, and a wrong guess costs one press.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._asked_for import wishes

if TYPE_CHECKING:
    from collections.abc import Iterable

    from heinzel.kernel import Effort

_EFFORTS: Final[dict[str, str]] = {
    "low": r"low(?:er|est)?|niedrig\w*|gering\w*|wenig\w*",
    "medium": r"medium|middle|mittel\w*|mittler\w*",
    "high": r"high(?:er)?|hoch|hohe\w*",
    "xhigh": r"xhigh|x-high|(?:extra|very) high|(?:extra|sehr) ho(?:ch|he\w*)",
    "max": r"max|maximum|maximal\w*|highest|höchste\w*",
}
_NOT_THEIRS: Final = re.compile(
    r"^[ \t]*>.*$|“[^”]*”|„[^“”]*[“”]|«[^»]*»|»[^«]*«|\"[^\"]*\"|`[^`]*`|(?<!\w)'[^'\n]*'(?!\w)", re.MULTILINE
)
"""Lines somebody else wrote, as a mail quotes them, and what stands between quotation marks."""
_PASSED_ON: Final = re.compile(r":(?=\s).*", re.DOTALL)
"""“Here is what Tom wrote: …”: from there on it may be Tom's."""
_WITHOUT: Final = r"(?:instead of|rather than|(?:an)?statt|without|ohne|than|als|but|not|nicht)\s+(?:\w+\s+)?"
_WISHES: Final = re.compile(
    r"\b(?:use|take|try|do|run|make|put|switch|change|set|move|let|have|give|want|like|should|shall|please|think|"
    r"nimm|nehme?|nutze?|benutze?|verwende?|mach\w*|lass\w*|stell\w*|setz\w*|wechs\w+|gib|soll\w*|möchte|will|bitte|denk\w*)\b",
    re.IGNORECASE,
)
_TELLS: Final = re.compile(
    r"^\W*(?:(?:do|have) (?:you|they|we|i)|(?:did|does|has|had|are|is|was|were) \w+|hast|habt|hat|war)\b"
    r"|\b(?:yesterday|last (?:time|week|night|month)|gestern|neulich|letzte\w*)\b",
    re.IGNORECASE,
)
"""A question without its sign, or what was: neither wishes for anything."""
_TAKES: Final = (
    r"(?:with|on|onto|to|use|take|try|mit|auf|zu|nimm|nehme?|nutze?|benutze?|verwende?)\s+"
    r"(?:(?:dafür|hier|da|bitte)\s+)?(?:(?:the|das|dem) (?:model|modell)\s+)?(?:claude\s+)?"
)
_NUMBER: Final = r"(?:\s+\d+(?:\.\d+)*)?"
_GOES_ON: Final = (
    r"(?=\s*(?:$|[,;.!?)]|(?:for|and|with|at|on|from|now|again|please|instead|here|today|every|each|in|high|low|medium|"
    r"max|extra|für|und|mit|ab|jetzt|wieder|bitte|hier|heute|jede\w*|im|laufen|machen|erledigen|nehmen|nutzen)\b))"
)
"""What may follow the name of a model: “use fable style” is about something else."""
_ENOUGH: Final = r"\s+(?:is enough|is fine|will do|does it|reicht|genügt)\b"
_EFFORT: Final = r"(?:effort|thinking|(?:denk)?aufwand)"
_LONG: Final = 300
"""A message longer than this is read by hand for the dearest: hz can't tell whose words all of it are."""


def _theirs(message: str) -> str:
    return _PASSED_ON.sub(" ", _NOT_THEIRS.sub(" | ", message))


def _wish(message: str, *forms: str) -> bool:
    found = re.compile("|".join(forms), re.IGNORECASE)
    pieces = [each for each in wishes(_theirs(message)) if not _TELLS.search(each)]
    return any(found.search(each) and (_WISHES.search(each) or re.search(_ENOUGH, each)) for each in pieces)


def names_model(message: str, words: "Iterable[str]") -> bool:
    """Whether the person wishes for this model, by one of the `words` that tell it from the others."""
    name = f"(?:{'|'.join(map(re.escape, words)) or '(?!)'})"
    message = re.sub(rf"\b{_WITHOUT}{name}\b", " ", message, flags=re.IGNORECASE)
    return _wish(message, rf"\b{_TAKES}{name}\b{_NUMBER}{_GOES_ON}", rf"\b{name}{_NUMBER}{_ENOUGH}")


def names_effort(message: str, effort: "Effort", words: "Iterable[str]" = ()) -> bool:
    """Whether the person wishes for this effort; `words`: of the model that goes with it, as in “Opus, high”."""
    much = f"(?:{_EFFORTS[effort]})"
    name = f"(?:{'|'.join(map(re.escape, words)) or '(?!)'})"
    return _wish(
        message,
        rf"\b{much}\s+{_EFFORT}\b(?!\s+(?:into|in)\b)",
        rf"\b{_EFFORT}\s+(?:(?:level|to|on|at|of|is|auf|von)\s+)*{much}\b",
        rf"\b{name}{_NUMBER}\s*,?\s*(?:(?:at|on|and|mit|auf|und)\s+)?{much}(?=\s*(?:$|[,;.!?]|please|bitte))",
    )


def mentions(message: str, word: str) -> bool:
    """Whether a word stands anywhere in the message: enough for a card, never for a yes."""
    return re.search(rf"\b(?:{_EFFORTS.get(word, re.escape(word))})\b", message, re.IGNORECASE) is not None


def is_long(message: str) -> bool:
    """Whether the message is too long to take a word in it for a wish for the dearest."""
    return len(message) > _LONG


__all__ = ["is_long", "mentions", "names_effort", "names_model"]
