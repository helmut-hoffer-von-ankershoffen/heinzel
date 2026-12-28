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

__lazy_modules__ = ["heinzel.modules.heinzel._asked_for"]

import re
from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._asked_for import wishes

if TYPE_CHECKING:
    from collections.abc import Iterable

    from heinzel.kernel import Effort

_EFFORTS: Final[dict[str, str]] = {
    "low": r"low(?:er|est)?|niedrig\w*|gering\w*|wenig\w*",
    "medium": r"medium|middle|mittel\w*|mittler\w*",
    "high": r"(?<!extra\s)(?<!very\s)(?<!sehr\s)(?:high(?:er)?|hoch|hohe\w*)",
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
    r"^\W*(?:(?:do|have) (?:you|they|we|i)|(?:should|shall|can|could|would) (?:we|i)"
    r"|(?:did|does|has|had|are|is|was|were) \w+|hast|habt|hat|war)\b"
    r"|\b(?:says?|said|told|asked|thinks|wants|sagt\w*|meint\w*|findet)\b"
    r"|\b(?:went|wrote|lief|ging|schrieb|yesterday|last (?:time|week|night|month)|gestern|neulich|letzte\w*)\b",
    re.IGNORECASE,
)
"""A question without its sign, what was, or what somebody else says: none of them wishes for anything."""
_FOR_ELSE: Final = re.compile(
    r"\b(?:tell|remind|ask|write|sag|frag\w*|schreib\w*|erinner\w*|how|what|wie|was|if|unless|falls|wenn|about|über"
    r"|meetings?|calls?|appointments?|termin\w*|treffen)\b",
    re.IGNORECASE,
)
"""Before the name: then somebody else is to do it, only maybe, or it is what the job is about."""
_TAKES: Final = (
    r"(?:(?:with|use|take|try|mit|nimm|nehme?|nutze?|benutze?|verwende?)"
    r"|(?:(?:switch|run|wechs\w+|soll\w*)\b[^,;]*"
    r"|(?:change|set|move|put|stell\w*|setz\w*)\b(?:[^,;]*\b(?:jobs?|tasks?|auftr[aä]g\w*|aufgaben?)\b"
    r"|(?:\s+(?:it|this|that|them|these|one|over|back|now|please|es|das|dies\w*|ihn|sie|bitte|jetzt))+))"
    r"\s+(?:on|onto|to|auf|zu))\s+"
    r"(?:(?:dafür|hier|da|bitte)\s+)?(?:(?:the|das|dem) (?:model|modell)\s+)?(?:claude\s+)?"
)
"""“To” and “on” take a model only behind a word that changes the job: lists are sent to somebody, notes put on them."""
_NUMBER: Final = r"(?:\s+\d+(?:\.\d+)*)?"
_GOES_ON: Final = (
    r"(?=\s*(?:$|[,;.!?)]|(?:for|and|with|at|on|from|now|again|please|instead|here|today|every|each|in|high|low|medium|"
    r"max|extra|für|und|mit|ab|jetzt|wieder|bitte|hier|heute|jede\w*|im|laufen|machen|erledigen|nehmen|nutzen)\b))"
)
"""What may follow the name of a model: “use fable style” is about something else."""
_AND_MORE: Final = (
    rf"(?!\s+(?:and|und)\s+(?!(?:with|at|mit|auf)\b|(?:{'|'.join(_EFFORTS.values())})\b))"
    r"(?!\s+(?:for|für)\s+(?!(?:this|that|it|das|dies\w*|(?:the|your|den|die|deinen?)\s+(?:jobs?|tasks?|auftrag|aufgabe))\b))"
)
"""Behind the dearest, “and” leads only to an effort and “for” to the job: “take fable and song from the library” and
“take fable for the children” are about books."""
_ENOUGH: Final = r"\s+(?:is enough|is fine|will do|does it|reicht|genügt)\b"
_EFFORT: Final = r"(?:effort|thinking|(?:denk)?aufwand)"
_OF_A_JOB: Final = (
    r"\b(?:jobs?|auftr[aä]g\w*|aufgaben?|think\w*|denk\w*|nachdenk\w*)\b"
    r"|\b(?:run|do|make|mach\w*|erledig\w*)\s+(?:this|that|it|das|dies\w*|es)\b"
    r"|\b(?:use|take|set|nimm|nehme?|nutze?|benutze?|verwende?|setz\w*|stell\w*)\s+(?:(?:the|a|den|einen)\s+)?"
    rf"(?:(?:{'|'.join(_EFFORTS.values())})\s+)?{_EFFORT}\b"
)
"""An effort is one of a job only where the piece says so: “bike tours with maximum effort” are something else."""
_LONG: Final = 300
"""A message longer than this is read by hand for the dearest: hz can't tell whose words all of it are."""


def _theirs(message: str) -> str:
    return _PASSED_ON.sub(" ", _NOT_THEIRS.sub(" | ", message))


def _wish(message: str, *forms: str, about: str = "") -> bool:
    found, of_it = re.compile("|".join(forms), re.IGNORECASE), re.compile(about, re.IGNORECASE)
    pieces = [each for each in wishes(_theirs(message)) if _WISHES.search(each) or re.search(_ENOUGH, each)]
    return any(
        not _FOR_ELSE.search(each, 0, hit.start()) and of_it.search(each, 0, hit.end())
        for each in pieces
        if not _TELLS.search(each)
        for hit in found.finditer(each)
    )


def _one_of(words: "Iterable[str]") -> str:
    return f"(?:{'|'.join(map(re.escape, words)) or '(?!)'})"


def _kept(message: str, name: str) -> str:
    return re.sub(rf"\b{_WITHOUT}{name}\b", " ", message, flags=re.IGNORECASE)


def names_model(message: str, words: "Iterable[str]", *, dearest: bool = False) -> bool:
    """Whether the person wishes for this model, by one of the `words` that tell it from the others."""
    name = _one_of(words)
    ends = f"{_NUMBER}{_AND_MORE if dearest else ''}{_GOES_ON}"
    return _wish(_kept(message, name), rf"\b{_TAKES}{name}\b{ends}", rf"\b{name}{_NUMBER}{_ENOUGH}")


def names_effort(message: str, effort: "Effort", words: "Iterable[str]" = ()) -> bool:
    """Whether the person wishes for this effort; `words`: of the model that goes with it, as in “Opus, high”."""
    much, name = f"(?:{_EFFORTS[effort]})", _one_of(words)
    return _wish(
        _kept(message, much),
        rf"\b{much}\s+{_EFFORT}\b(?!\s+(?:into|in)\b)",
        rf"\b{_EFFORT}\s+(?:(?:level|to|on|at|of|is|auf|von)\s+)*{much}\b",
        rf"\b{name}{_NUMBER}\s*,?\s*(?:(?:at|on|and|mit|auf|und)\s+)?{much}(?=\s*(?:$|[,;.!?]|please|bitte))",
        about=rf"\b{name}\b|{_OF_A_JOB}",
    )


def mentions(message: str, word: str) -> bool:
    """Whether a word stands anywhere in the message: enough for a card, never for a yes."""
    return re.search(rf"\b(?:{_EFFORTS.get(word, re.escape(word))})\b", message, re.IGNORECASE) is not None


def is_long(message: str) -> bool:
    """Whether the message is too long to take a word in it for a wish for the dearest."""
    return len(message) > _LONG


__all__ = ["is_long", "mentions", "names_effort", "names_model"]
