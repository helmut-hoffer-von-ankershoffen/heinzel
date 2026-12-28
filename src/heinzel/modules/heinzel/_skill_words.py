"""What the person's own message says about skills, read from fixed words, English and German (ADR 0237).

A mail that somebody puts into the chat is none of their words, nor are quotes, code and links. Whether they ask for a
skill, whether something shall hold, and whether skills may come by themselves again hz reads here, without the AI:
what the model says about it never counts. Where a sentence can mean something else it is no wish, for a wish that is
found opens every door, and one that is missed is still a card or an idea of the Heinzel's own.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._alert_word",
    "heinzel.modules.heinzel._asked_for",
]

import re
from typing import Final, Literal

from heinzel.modules.heinzel._alert_word import (
    _LINK,  # pyright: ignore[reportPrivateUsage] - one rule for what a person's own words are
    _OTHERS,  # pyright: ignore[reportPrivateUsage] - as above
    _PASSED_ON,  # pyright: ignore[reportPrivateUsage] - as above
    _QUOTED,  # pyright: ignore[reportPrivateUsage] - as above
)
from heinzel.modules.heinzel._asked_for import (
    _ASKS,  # pyright: ignore[reportPrivateUsage] - one rule for a wish
    _NO,  # pyright: ignore[reportPrivateUsage] - as above
    split,
)

# A mail that was put into the message ---------------------------------------------------------------------------------

_NEXT: Final = r"[^\n]{0,200}(?:\n[^\n]{0,200}){0,2}?"
"""The rest of a line, and up to two more: mail programs break the head of a mail wherever a line is full."""
_MAIL_BELOW: Final = re.compile(
    # “---- Original Message ----”, “Begin forwarded message:”
    r"^[^\w\n]*(?:original(?:e|nachricht)?|forwarded|urspr(?:ü|ue)ngliche|weitergeleitete)\s*(?:message|mail|nachricht)?"
    r"[ \t]*[-_:*][^\w\n]*$"
    r"|^[^\w\n]*(?:begin\s+forwarded\s+message|(?:anfang|beginn)\s+der\s+weitergeleiteten\s+(?:nachricht|e-?mail))\b"
    # “On Monday, Ada Example <ada@example.com> wrote:”, also broken into two or three lines
    rf"|^[^\w\n]*(?:on|am)\b{_NEXT}\b(?<!\bi )(?:wrote|schrieb)\b(?!\s+ich\b){_NEXT}:[ \t*]*$"
    # “Ada Example wrote: ...”, “Ada Example schrieb am Montag:”
    r"|^[^\n.!?;]{0,160}\b(?<!\bi )(?<!\bich )(?:wrote|schrieb)\b(?!\s+ich\b)[^\n!?;]{0,160}:(?=\s|$)"
    # In any language: a line with an address in <> that ends with a colon, or that begins as a line of a head does
    r"|^[^\n]{0,200}<\s*(?:mailto:)?[^<>\s@]+@[^<>\s]+>[^\n]{0,80}:[ \t*]*$"
    r"|^[^\w\n]*[^\W\d_]{1,12}[*_ \t]*:[^\n]{0,200}<\s*(?:mailto:)?[^<>\s@]+@[^<>\s]+>",
    re.IGNORECASE | re.MULTILINE,
)
_HEAD: Final = re.compile(
    r"^[^\w\n]*(from|von|sent|gesendet|date|datum|to|an|cc|kopie|subject|betreff|reply-to|antwort\s+an)[*_ \t]*:",
    re.IGNORECASE | re.MULTILINE,
)
"""One line of the head as Outlook and Apple Mail write it."""
_EMPTY: Final = re.compile(r"\n(?:[ \t\r]*\n){2,}")
_WRITER: Final = frozenset({"from", "von"})
_TOGETHER: Final = 4
"""Two such lines with no more lines between them are a head, whichever comes first."""


def _cut(message: str) -> str:
    """The message up to where a mail begins that was put into it."""
    message = _EMPTY.sub("\n\n", message)
    places = [found.start() for form in (_PASSED_ON, _MAIL_BELOW) if (found := form.search(message)) is not None]
    heads = list(_HEAD.finditer(message))
    for at, head in enumerate(heads):
        after = heads[at + 1] if at + 1 < len(heads) else None
        near = after is not None and message.count("\n", head.start(1), after.start(1)) <= _TOGETHER
        if head[1].casefold() in _WRITER or (near and after is not None and after[1].casefold() != head[1].casefold()):
            places.append(head.start())
            break
    return message[: min(places)] if places else message


def with_their_links(message: str) -> str:
    """What the person wrote in a message themselves, with the links and addresses that stand in it."""
    return _QUOTED.sub(" ", _cut(message))


def only_theirs(message: str) -> str:
    """A message without what stands in quotes, in code or in a link, and without a mail that was put into it."""
    return _QUOTED.sub(" ", _LINK.sub(" ", _cut(message)))


# A skill they ask for -------------------------------------------------------------------------------------------------

_SKILL: Final = re.compile(r"\bskills?\b", re.IGNORECASE)
_PLEASE: Final = re.compile(r"\s*,?\s*\b(?:please|bitte)\b\s*,?\s*", re.IGNORECASE)
_CLAUSE: Final = re.compile(
    r"[,:\n()]+|\s[-–—]\s|\b(?:and|then|und|dann|sowie)\b",  # noqa: RUF001 - the dashes people write
    re.IGNORECASE,
)
"""Where another thought begins: “make this shorter, and leave the skill alone”."""
_ONE: Final = (
    r"(?:(?!that\s+(?:the|an?|this)\b)(?:an?|one|another|the|this|that|your|my|our|new|separate|own|small|short|little|ein|eine[nm]?|den|dem|diese[nm]?"
    r"|deine[nm]?|meine[nm]?|unsere[nm]?|neue[nmr]?|eigene[nmr]?|kleine[nmr]?|kurze[nmr]?)\s+)"
)
_PLAIN: Final = (
    r"(?:(?!(?:about|over|like|than|with|without|by|per|using|for|of|from|what|which|who|how|where|when|whether|if|because"
    r"|so|until|sure|certain|but|except|every|each|über|wie|mit|ohne|nach|laut|für|von|vom|bei|beim|zum|was|welche\w*|ob"
    r"|weil|damit|dass|außer|jeden|jeder|as(?!\s+(?:an?|another|one|your|my|new)\b)|that\s+(?:the|an?|this)|learn|match|fit|zu(?!\s+eine))\b)"
    r"[\w'’-]+\s+)"  # noqa: RUF001 - the apostrophe people write
)
"""A word that begins nothing the skill only stands beside."""
_THIS_SKILL: Final = rf"{_ONE}{{1,3}}{_PLAIN}{{0,3}}?skill\b"
"""“a skill”, “the new weekly report skill”: one that is a thing, and no skill somebody has."""
_SOME_SKILLS: Final = (
    r"(?:(?:two|three|new|separate|some|zwei|drei|neue|mehrere)\s+){0,2}skills\b(?=\s*$|\s+(?:of|from|out\s+of|aus|für)\s+"
    r"(?:this|that|these|those|it|them|all|dies\w*|allem?)\b|\s+(?:daraus|draus|davon|dafür))"
)
_CHANGE: Final = (
    r"(?:make|create|write|build|add|change|update|fix|rename|adjust|correct|extend|improve|shorten|edit|mach(?:e|t|en)?"
    r"|erstell(?:e|t|en)?|schreib(?:e|t|en)?|änder(?:e|t|n)?|ergänz(?:e|t|en)?|bau(?:e|t|en)?|korrigier(?:e|t|en)?"
    r"|verbesser(?:e|t|n)?|leg(?:e|t|en)?|pass(?:e|t|en)?|kürz(?:e|t|en)?)"
)
_KEEP: Final = (
    r"(?:save|keep|store|turn|put|remember|note|learn|take|pack|get|nimm|nehmt|nehmen|merk(?:e|t|en)?|halt(?:e|et|en)?"
    r"|speicher(?:e|t|n)?|notier(?:e|t|en)?|pack(?:e|t|en)?|steck(?:e|t|en)?|halte)"
)
_INTO: Final = r"(?:as|into|in|to|als|zu|zum|im)"
_BETWEEN: Final = rf"{_PLAIN}{{0,6}}?"
_VERB_LAST: Final = (
    r"(?:machen|mache|machst|anlegen|anlege|anlegst|schreiben|schreibst|erstellen|erstellst|bauen|baust|ändern|änderst"
    r"|anpassen|anpasst|ergänzen|ergänzt|korrigieren|korrigierst|speichern|speicherst|aufschreiben|aufnehmen|festhalten"
    r"|merken|verbessern|kürzen|umbenennen|packen|made|written|changed|updated)"
)
_MADE_OF_IT: Final = (
    rf"\b{_CHANGE}\s+{_BETWEEN}(?:{_THIS_SKILL}|{_SOME_SKILLS})",
    rf"\b{_KEEP}\s+{_BETWEEN}{_INTO}\s+(?:{_THIS_SKILL}|{_SOME_SKILLS})",
    rf"\b(?:{_CHANGE}|{_KEEP})\s+{_BETWEEN}(?:als|as)\s+(?:neue[nr]\s+|new\s+)?skill\b",
    rf"\b(?:als|as)\s+(?:neue[nr]\s+)?skill\s+{_VERB_LAST}\b",
    rf"\b{_THIS_SKILL}\s+(?:(?!wie\b|mit\b|nach\b)\w+\s+){{0,4}}?{_VERB_LAST}\b",
    (
        r"\b(?:want|need|(?:would|['’]d)\s+like|will|möchte|brauch(?:e|en)?|hätte|hätten)\s+"  # noqa: RUF001 - as above
        r"(?:(?:an?|one|another|new|to\s+have|gern\w*|ein(?:en)?|neuen|eigenen|dafür|daraus|davon|hieraus|das\s+als|this\s+as"
        r"|that\s+as|it\s+as)\s+){1,5}skill\b"
    ),
    (
        r"\b(?:this|that|it|these|those)\s+(?:should|shall|must|could|can|has\s+to|needs\s+to)\s+(?:be|become)\s+"
        rf"{_THIS_SKILL}"
    ),
    (
        r"\b(?:das|dies\w*|es|daraus|hieraus)\s+(?:soll|sollte|muss|müsste|kann|könnte|darf)\s+(?:(?!nicht\b|kein)\w+\s+){0,2}?"
        rf"{_THIS_SKILL}\s+(?:werden|sein)\b"
    ),
)
_WISHES: Final = tuple(re.compile(each, re.IGNORECASE) for each in _MADE_OF_IT)
_ONLY_THAT: Final = re.compile(
    rf"^\W*(?:please\W+|bitte\W+)?{_ONE}{{0,2}}skill"
    r"(?:\W+(?:of|from|out\s+of|for|aus|für)\W+(?:this|that|it|these|dies\w*|das)|\W+(?:daraus|draus|davon|dafür))?"
    r"(?:\W+(?:please|bitte))?\W*$"
    r"|^\W*(?:new|neue[nr])\s+skill\s*:",
    re.IGNORECASE,
)
"""“Skill please!”, “Bitte einen Skill daraus.”: only what it is of, or a word of asking, stands there, too.

Or it begins with “New skill: ...”."""
_OF_IT: Final = re.compile(r"\b(?:please|bitte|of|from|daraus|draus|davon|dafür)\b", re.IGNORECASE)
_NOT_THAT_ONE: Final = re.compile(
    r"^\s+(?:says?|said|tells?|told|does|did|shows?|has|had|sets?|levels?|lists?|gaps?|pages?|profiles?|tables?|overview|matrix|tree|trainer|coach"
    r"|tests?|sagt|zeigt|macht|vorgibt|vorschreibt|beschreibt|steht)\b|^-\w",
    re.IGNORECASE,
)
"""“as the skill says”, “the skill level”."""
_LEFT_ALONE: Final = re.compile(
    r"\b(?:leave|leaves|leaving|stays?|remains?|untouched|unchanged|alone|lass|lasst|lassen|bleib\w*|unverändert|unberührt"
    r"|in\s+ruhe)\b",
    re.IGNORECASE,
)
_AT_WORK: Final = re.compile(
    r"\b(?:cv|résumé|resume|lebenslauf|bewerbung\w*|linkedin|job\s+ad|stellenanzeige)\b", re.IGNORECASE
)
"""There a skill is what a person can do."""
_TOLD: Final = re.compile(
    r"^\W*(?:when|whenever|if|once|before|after|while|how|why|wenn|falls|sobald|bevor|nachdem|während|wie|warum)\b"
    r"|\b(?:how|wie)\s+(?:to|do|does|did|can|you|i|we|man|du|ich|wir)\b",
    re.IGNORECASE,
)
_NO_SKILL: Final = re.compile(r"\b(?:no|without|ohne)\s+(?:\w+\s+)?skills?\b", re.IGNORECASE)
_DONE: Final = (
    r"(?:do|does|did|done|doing|make|makes|made|making|go|goes|went|work\w*|write|wrote|handle\w*|solve\w*|built|build|set\s+up"
    r"|fix\w*|ran|run|proceed\w*|mach\w*|gemacht|geh\w*|gegangen|ging|läuft|lief|funktionier\w*|schreib\w*|geschrieben"
    r"|erledig\w*|vorgeh\w*|vorgegangen|gelöst|lösen|bau\w*|gebaut)\b"
)
_REMEMBER_HOW: Final = re.compile(
    rf"\b(?:remember|(?:write|note)\s+down)\s+(?:how|the\s+way)\s+(?:(?:we|i|you|this|that|it|one)\b[^.!?\n]{{0,60}}?\b{_DONE}"
    rf"|to\s+{_DONE})"
    r"|(?:\bmerk\w*\s+(?:dir|euch)\b|\b(?:schreib|notier)\w*\s+(?:dir\s+)?(?:bitte\s+)?(?:das\s+)?auf\b)[^.!?]{0,40}?\bwie\s+"
    rf"(?:wir|ich|du|man|das|dies|es|so)\b[^.!?\n]{{0,60}}?\b{_DONE}",
    re.IGNORECASE,
)
"""How something is done, and not how somebody is called or likes their tea."""
_WHAT_FIRST: Final = re.compile(
    r"^\W*(?:(?:and|but|so|und|aber|also)\W+)?(?:what|when|where|who|why|how|which|was|wann|wo|wer|warum|wie|welche\w*)\b",
    re.IGNORECASE,
)


def _is_a_wish(piece: str) -> bool:
    if piece.rstrip().endswith("?") and (_WHAT_FIRST.search(piece) or not _ASKS.search(piece)):
        return False
    return not _NO.search(piece) and not _NO_SKILL.search(piece)


def _wishes_one(clause: str) -> bool:
    """Whether a skill is what this clause wants made or changed."""
    if _SKILL.search(clause) is None or _LEFT_ALONE.search(clause) or _TOLD.search(clause):
        return False
    found = (form.search(clause) for form in _WISHES)
    return any(each is not None and not _NOT_THAT_ONE.search(clause[each.end() :]) for each in found)


def _asks_for_a_skill(piece: str) -> bool:
    if (found := _REMEMBER_HOW.search(piece)) is not None:
        return not _OTHERS.search(piece[: found.start()])
    if (named := _SKILL.search(piece)) is None or _OTHERS.search(piece[: named.start()]) or _AT_WORK.search(piece):
        return False
    if _ONLY_THAT.search(piece) and (_OF_IT.search(piece) or ":" in piece):
        return True
    return any(_wishes_one(each) for each in _CLAUSE.split(_PLEASE.sub(" ", piece)))


# What shall hold ------------------------------------------------------------------------------------------------------

_HOLDS: Final = re.compile(
    r"\bfrom\s+now\s+on\b|\b(?:the\s+)?next\s+time\b|\balways\b|\bin\s+(?:the\s+)?future\b|\bab\s+(?:jetzt|sofort)\b"
    r"|\b(?:zu)?künftig\b|\bin\s+zukunft\b|\bnächstes\s+mal\b|\bimmer\b",
    re.IGNORECASE,
)
_HOLDS_NOT: Final = re.compile(
    r"\b(?:as|like|not|almost|nearly|wie|nicht|fast|beinahe)\s+(?:always|immer)\b|\bimmer\s+(?:noch|wieder|mehr)\b",
    re.IGNORECASE,
)


def holds(message: str) -> bool:
    """Whether this message says that something shall be so from now on."""
    pieces = [_HOLDS_NOT.sub(" ", each) for each in split(only_theirs(message))]
    return any(
        (found := _HOLDS.search(each)) is not None
        and not (each.rstrip().endswith("?") and not _ASKS.search(each))
        and not _OTHERS.search(each[: found.start()])
        for each in pieces
    )


def wish(message: str) -> Literal["asked", "holds", ""]:
    """What the person's own message wants: a skill, or that something holds from now on; a no is never `asked`."""
    pieces = split(only_theirs(message))
    if any(_is_a_wish(each) and _asks_for_a_skill(each) for each in pieces):
        return "asked"
    return "holds" if holds(message) else ""


# A no they take back --------------------------------------------------------------------------------------------------

_BY_THEMSELVES: Final = re.compile(
    r"\b(?:yoursel(?:f|ves)|themselves|by\s+itself|on\s+(?:your|their)\s+own|without\s+(?:asking|being\s+asked)|selbst|selber"
    r"|selbstständig|von\s+(?:dir|euch|sich)\s+aus|von\s+allein\w*|ohne\s+(?:zu\s+fragen|gefragt|nachfrage))\b",
    re.IGNORECASE,
)
_MAKING: Final = re.compile(
    r"\b(?:make|making|write|writing|create|creating|learn\w*|come|mach\w*|schreib\w*|erstell\w*|anleg\w*|lernen|entsteh\w*)\b",
    re.IGNORECASE,
)
_MAY: Final = re.compile(
    r"\b(?:may|can|allow\w*|start|should|fine|okay|ok|darfst|dürf\w*|kannst|könnt|erlaub\w*|sollst|gern\w*)\b",
    re.IGNORECASE,
)
_ALLOW: Final = re.compile(r"\b(?:allow\w*|erlaub\w*)\b", re.IGNORECASE)
_AGAIN: Final = re.compile(r"\b(?:again|wieder)\b", re.IGNORECASE)
_USE: Final = re.compile(
    r"\b(?:use|using|go\s+by|switch\w*|turn|nutz\w*|benutz\w*|verwend\w*|nimm|schalt\w*|einschalt\w*|arbeite\w*|again|wieder)\b",
    re.IGNORECASE,
)


def _own_wishes(message: str) -> list[str]:
    """The pieces of a message that say no to nothing and tell nothing that somebody else wants."""
    return [each for each in split(only_theirs(message)) if _is_a_wish(each) and not _OTHERS.search(each)]


def allows_again(message: str) -> bool:
    """Whether the person says here that skills may come by themselves again, after they said never."""
    return any(
        _SKILL.search(each) is not None
        and (
            (_BY_THEMSELVES.search(each) and _MAKING.search(each) and (_MAY.search(each) or _AGAIN.search(each)))
            or (_MAY.search(each) and _MAKING.search(each) and _AGAIN.search(each))
            or _ALLOW.search(each)
        )
        for each in _own_wishes(message)
    )


def wants_it_used(message: str) -> bool:
    """Whether the person says here that a skill shall be used, after they switched it off for a Heinzel."""
    return any(_USE.search(each) for each in _own_wishes(message))


# Places and numbers ---------------------------------------------------------------------------------------------------

_A_FILE: Final = (
    r"(?:md|markdown|txt|csv|tsv|pdf|docx?|xlsx?|pptx?|odt|ods|png|jpe?g|gif|svg|webp|heic|json|ya?ml|toml|xml|html?|ics|py"
    r"|js|ts|sh|zip|numbers|pages|key|mp3|mp4|m4a|wav|mov)"
)
_DATE: Final = r"(?:\d{1,2}[./]\s?\d{1,2}[./]\s?\d{2,4}|\d{4}-\d{1,2}-\d{1,2})(?!\d)"
_PLACE: Final = re.compile(
    r"\b[a-z][a-z0-9+.-]{0,30}://[^\s<>()\"'“”„`]+|\b(?:mailto|tel|sms|facetime|skype):[^\s<>()\"'“”„`]+"
    r"|\bwww\.[^\s<>()\"'“”„`]+|[\w.+-]{1,64}@[\w-]+(?:\.[\w-]+)+"
    rf"|(?<![\w-])(?:[\w-]{{1,63}}\.){{1,8}}(?!{_A_FILE}\b(?!/))(?:xn--[\w-]+|[^\W\d_]{{2,}})\b(?:/[^\s<>()\"'“”„`]*)?"
    r"|\b\d{1,3}(?:\.\d{1,3}){3}\b(?:[:/][^\s<>()\"'“”„`]*)?",
    re.IGNORECASE,
)
"""A link, an address of a mail or of a machine, with whichever ending; a file's name is none."""
_NUMBER: Final = re.compile(
    rf"(?<![\w.,])(?!{_DATE})(?:[a-z]{{2}}\d{{2}}(?:[ \u00a0-]?[a-z0-9]{{4}}){{2,7}}(?:[ \u00a0-]?[a-z0-9]{{1,4}})?\b"
    r"|\+?\(?\d(?:[ \u00a0()/.-]{0,3}\d){6,})",
    re.IGNORECASE,
)
"""A number to call or to pay to: seven digits or more, or an account with its country before it."""
_SCHEME: Final = re.compile(r"^(?:https?://|mailto:|tel:)?(?:www\.)?")


def places(text: str) -> set[str]:
    """The links, addresses and long numbers in a text, each as it is written shortest."""
    text = text.casefold()
    found = {_SCHEME.sub("", each.rstrip(".,;:!?/*_")) for each in _PLACE.findall(text)}
    numbers = {re.sub(r"[\W_]", "", each) for each in _NUMBER.findall(_PLACE.sub(" ", text))}
    return {each for each in found | numbers if each}


def is_among(place: str, known: set[str]) -> bool:
    """Whether a place is one of these, or the site one of them is on."""
    return place in known or any(each.startswith(f"{place}/") for each in known)


__all__ = ["allows_again", "holds", "is_among", "only_theirs", "places", "wants_it_used", "wish", "with_their_links"]
