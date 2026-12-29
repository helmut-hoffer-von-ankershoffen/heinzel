"""What the person's own message wants of a skill, read from fixed words, English and German (ADR 0237).

A wish that is found opens every door: neither the switch in Settings nor what the person wrote in a skill themselves is
asked after it. So only a whole message of a few plain ones is a wish (`asked`, see `_skill_plain`). Any other message
that speaks of making or changing a skill may be one (`maybe`), and that is a card, never more: the many words here only
find out whether there is a card. All of it is read here, without the AI.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._alert_word",
    "heinzel.modules.heinzel._asked_for",
    "heinzel.modules.heinzel._skill_plain",
    "heinzel.modules.heinzel._skill_words",
]

import re
from typing import Final, Literal

from heinzel.modules.heinzel._alert_word import (
    _OTHERS,  # pyright: ignore[reportPrivateUsage] - one rule for what a person's own words are
)
from heinzel.modules.heinzel._asked_for import (
    _ASKS,  # pyright: ignore[reportPrivateUsage] - one rule for a wish
    _NO,  # pyright: ignore[reportPrivateUsage] - as above
    split,
)
from heinzel.modules.heinzel._skill_plain import asks_plainly
from heinzel.modules.heinzel._skill_words import holds, only_theirs

_SKILL: Final = re.compile(r"\bskills?\b", re.IGNORECASE)
_SKILL_FILE: Final = re.compile(r"\bskills?\.(?:md|markdown|txt|py|json|ya?ml|html?|pdf|zip)\b", re.IGNORECASE)
"""The name of a file: “save it as skill.md” asks for no skill."""
_MOST: Final = 2_000
"""In a longer message only the word is looked for: if it speaks of a skill at all, that may be a wish."""
_PLEASE: Final = re.compile(r"\s*,?\s*\b(?:please|bitte)\b\s*,?\s*", re.IGNORECASE)
_CLAUSE: Final = re.compile(
    r"[,:\n()]+|\s[-–—]\s|\b(?:and|then|und|dann|sowie)\b",  # noqa: RUF001 - the dashes people write
    re.IGNORECASE,
)
"""Where another thought begins: “make this shorter, and leave the skill alone”."""

_NAME: Final = (
    r"(?:(?!(?:skills?|the|an?|this|that|these|those|it|them|me|us|you|my|your|our|his|her|their|its|and|or|of|for|from|to|in"
    r"|into|on|at|as|by|with|without|like|than|per|about|over|under|via|after|before|so|if|when|who|which|what|how|not|no"
    r"|using|use|uses|used|follow\w*|match\w*|fit|fits|need|needs|learn\w*|de[rnms]|die|das|ein\w*|dies\w*|mein\w*|dein\w*"
    r"|unser\w*|und|oder|von|vom|für|zu|zum|zur|im|ins|an|am|auf|aus|bei|beim|mit|nach|laut|wie|als|über|unter|gemäß|kein\w*"
    r"|nicht|ohne|folg\w*)\b)[\w'’-]+\s+){0,3}"  # noqa: RUF001 - the apostrophe people write
)
"""What the skill is called, in up to three words: “the weekly report skill”; no word that begins something else."""
_NEW: Final = (
    r"(?:an?\s+|another\s+|one\s+|ein(?:en)?\s+|noch\s+einen\s+)(?:(?:new|separate|own|neue[nr]|eigene[nr])\s+)?"
)
_THAT_ONE: Final = r"(?:the|this|that|your|den|diesen|deinen)\s+"
_DONE: Final = (
    r"(?:do|does|did|done|doing|make|makes|made|making|go|goes|went|work\w*|write|wrote|handle\w*|solve\w*|built|build|set\s+up"
    r"|fix\w*|ran|run|proceed\w*|mach\w*|gemacht|geh\w*|gegangen|ging|läuft|lief|funktionier\w*|schreib\w*|geschrieben"
    r"|erledig\w*|vorgeh\w*|vorgegangen|gelöst|lösen|bau\w*|gebaut)\b"
)
_ONLY_THAT: Final = re.compile(
    rf"^\W*(?:please\W+|bitte\W+)?(?:{_NEW})?(?:neue[nr]\s+)?skill"
    r"(?:\W+(?:of|from|out\s+of|for|aus|für)\W+(?:this|that|it|these|dies\w*|das)|\W+(?:daraus|draus|davon|dafür))?"
    r"(?:\W+(?:please|bitte))?\W*$"
    r"|^\W*(?:new|neue[nr])\s+skill\s*:",
    re.IGNORECASE,
)
"""“Skill please!”, “Bitte einen Skill daraus.”: only what it is of, or a word of asking, stands there, too.

Or it begins with “New skill: ...”."""
_OF_IT: Final = re.compile(r"\b(?:please|bitte|of|from|daraus|draus|davon|dafür)\b", re.IGNORECASE)
_DO_YOU_KNOW: Final = re.compile(
    r"\b(?:(?:can|could|do|did|still)\s+(?:you|we)|i|you|we|he|she|they)\s+(?:still\s+)?remember\b", re.IGNORECASE
)
"""“Can you remember how we did this?”, “I remember how we did this”: nothing is to be written down."""

# What may be a wish ---------------------------------------------------------------------------------------------------

_ONE: Final = (
    r"(?:(?!that\s+(?:the|an?|this)\b)(?:an?|one|another|the|this|that|your|my|our|new|separate|own|small|short|little|ein|eine[nm]?|den|dem|diese[nm]?"
    r"|deine[nm]?|meine[nm]?|unsere[nm]?|neue[nmr]?|eigene[nmr]?|kleine[nmr]?|kurze[nmr]?)\s+)"
)
_ANY: Final = (
    r"(?:(?!(?:about|over|on|at|um|like|than|with|without|by|per|using|for|of|from|what|which|who|how|where|when|whether|if|because"
    r"|so|until|sure|certain|but|except|every|each|über|wie|mit|ohne|nach|laut|für|von|vom|bei|beim|zum|was|welche\w*|ob"
    r"|weil|damit|dass|außer|jeden|jeder|as(?!\s+(?:an?|another|one|your|my|new)\b)|that\s+(?:the|an?|this)|learn|match|fit|zu(?!\s+eine))\b)"
    r"[\w'’-]+\s+)"  # noqa: RUF001 - the apostrophe people write
)
"""A word that begins nothing the skill only stands beside."""
_THIS_SKILL: Final = rf"{_ONE}{{1,3}}{_ANY}{{0,3}}?skill\b"
"""“a skill”, “the new weekly report skill”: one that is a thing, and no skill somebody has."""
_SOME_SKILLS: Final = (
    r"(?:(?:two|three|new|separate|some|zwei|drei|neue|mehrere)\s+){0,2}skills\b(?=\s*$|\s+(?:of|from|out\s+of|aus|für)\s+"
    r"(?:this|that|these|those|it|them|all|dies\w*|allem?)\b|\s+(?:daraus|draus|davon|dafür))"
)
_CHANGE: Final = (
    r"(?:make|create|write|build|add|change|update|fix|rename|adjust|correct|extend|improve|shorten|edit|mach(?:e|t|en)?"
    r"|erstell(?:e|t|en)?|schreib(?:e|t|en)?|änder(?:e|t|n)?|ergänz(?:e|t|en)?|bau(?:e|t|en)?|korrigier(?:e|t|en)?"
    r"|verbesser(?:e|t|n)?|leg(?:e|t|en)?|pass(?:e|t|en)?|kürz(?:e|t|en)?|überarbeit(?:e|et|en)?"
    r"|aktualisier(?:e|t|en)?)"
)
_KEEP: Final = (
    r"(?:save|keep|store|turn|put|remember|note|learn|take|pack|get|nimm|nehmt|nehmen|merk(?:e|t|en)?|halt(?:e|et|en)?"
    r"|speicher(?:e|t|n)?|notier(?:e|t|en)?|pack(?:e|t|en)?|steck(?:e|t|en)?|halte|übernimm|übernehmt|übernehmen|trag(?:e|t)?"
    r"|setz(?:e|t)?|füg(?:e|t)?)"
)
_INTO: Final = r"(?:as|into|in|to|als|zu|zum|im)"
_BETWEEN: Final = rf"{_ANY}{{0,6}}?"
_VERB_LAST: Final = (
    r"(?:machen|mache|machst|anlegen|anlege|anlegst|schreiben|schreibst|erstellen|erstellst|bauen|baust|ändern|änderst"
    r"|anpassen|anpasst|ergänzen|ergänzt|korrigieren|korrigierst|speichern|speicherst|aufschreiben|aufnehmen|festhalten"
    r"|merken|verbessern|kürzen|umbenennen|packen|made|written|changed|updated)"
)
_MAYBE: Final = tuple(
    re.compile(each, re.IGNORECASE)
    for each in (
        rf"\b{_CHANGE}\s+{_BETWEEN}(?:{_THIS_SKILL}|{_SOME_SKILLS})",
        rf"\b{_KEEP}\s+{_BETWEEN}{_INTO}\s+(?:{_THIS_SKILL}|{_SOME_SKILLS})",
        rf"\b(?:{_CHANGE}|{_KEEP})\s+{_BETWEEN}(?:als|as)\s+(?:neue[nr]\s+|new\s+)?skill\b",
        rf"\b(?:remove|delete|drop|cut|strike|streich\w*|entfern\w*|lösch\w*)\s+{_BETWEEN}(?:from|out\s+of|in|aus)\s+{_THIS_SKILL}",
        rf"\bnimm\s+{_BETWEEN}aus\s+{_THIS_SKILL}\s+(?:he)?raus\b",
        rf"\b{_CHANGE}\s+{_BETWEEN}im\s+skill\b",
        (
            rf"\b{_THAT_ONE}{_NAME}skill\s+(?:should|shall|must|has\s+to|needs\s+to|soll|sollte|muss)\s+[^\n]{{0,80}}?"
            r"\b(?:say|have|get|become|contain|include|begin|start|end|haben|sagen|werden|enthalten|bekommen)\b"
        ),
        rf"\b(?:als|as)\s+(?:neue[nr]\s+)?skill\s+{_VERB_LAST}\b",
        rf"\b{_THIS_SKILL}\s+(?:(?!wie\b|mit\b|nach\b)\w+\s+){{0,4}}?{_VERB_LAST}\b",
        (
            r"\b(?:want|need|(?:would|['’]d)\s+like|will|möchte|brauch(?:e|en)?|hätte|hätten)\s+"  # noqa: RUF001 - as above
            r"(?:(?:an?|one|another|new|to\s+have|gern\w*|ein(?:en)?|neuen|eigenen|dafür|daraus|davon|hieraus|das\s+als"
            r"|this\s+as|that\s+as|it\s+as)\s+){1,5}skill\b"
        ),
        (
            r"\b(?:this|that|it|these|those)\s+(?:should|shall|must|could|can|has\s+to|needs\s+to)\s+(?:be|become)\s+"
            rf"{_THIS_SKILL}"
        ),
        (
            r"\b(?:das|dies\w*|es|daraus|hieraus)\s+(?:soll|sollte|muss|müsste|kann|könnte|darf)\s+"
            rf"(?:(?!nicht\b|kein)\w+\s+){{0,2}}?{_THIS_SKILL}\s+(?:werden|sein)\b"
        ),
    )
)
_MAY_WE: Final = re.compile(
    r"^\W*(?:can|could|may|shall|können|könnten|wollen)\s+(?:we|wir|i|ich)\s+(?:have|get|make|(?:dafür|daraus)\s+)?\s*"
    r"(?:an?|another|einen)\s+(?:new\s+|neuen\s+)?skill\b",
    re.IGNORECASE,
)
"""“Can we have a skill for this?”"""
_REMEMBER_HOW: Final = re.compile(
    rf"\b(?:remember|(?:write|note)\s+down)\s+(?:how|the\s+way)\s+(?:(?:we|i|you|this|that|it|one)\b[^.!?\n]{{0,60}}?\b{_DONE}"
    rf"|to\s+{_DONE})"
    r"|(?:\bmerk\w*\s+(?:dir|euch)\b|\b(?:schreib|notier)\w*\s+(?:dir\s+)?(?:bitte\s+)?(?:das\s+)?auf\b)[^.!?]{0,40}?\bwie\s+"
    rf"(?:wir|ich|du|man|das|dies|es|so)\b[^.!?\n]{{0,60}}?\b{_DONE}",
    re.IGNORECASE,
)
"""How something is done, and not how somebody is called or likes their tea."""

# What the skill only stands beside ------------------------------------------------------------------------------------

_BESIDE: Final = re.compile(
    # “write the report with the skill”, “follow the skill”, “gemäß dem Skill”
    r"\b(?:with|without|by|per|like|than|use|uses|using|follow\w*|obey\w*|match\w*|respect\w*|fits?|suits?|under|via|mit|ohne"
    r"|nach|laut|gemäß|gemaess|entsprechend|anhand|bei|beim|befolg\w*|folg\w*)\s+"
    rf"{_ONE}{{1,3}}{_NAME}skill\b"
    # “adjust the report to the skill”, “pass den Bericht an den Skill an”
    r"|\b(?:change|make|adjust|adapt|correct|write|update|fix|edit|improve|extend|shorten)\b[^\n]{0,200}?\bto\s+(?:the|this|that|your)\s+"
    rf"{_NAME}skill\b"
    rf"|\bpass\w*\s[^\n]{{0,200}}?\ban\s+(?:den|diesen|einen)\s+{_NAME}skill\b"
    # “keep to the skill”
    rf"|\b(?:keep|stick|turn|halt\w*)\s+(?:dich\s+)?(?:to|an)\s+(?:the|this|that|your|den|diesen)\s+{_NAME}skill\b"
    # “create the table this skill describes”
    r"|\b(?:the|an?|my|your|our)\s+(?!(?:into|in|to|as|from|of|for)\b)[\w-]+\s+(?:the|this|that)\s+skill\b"
    # “write me the skill”: they want to read it
    r"|\b(?:write|make|create|build|give|schreib\w*|mach\w*|erstell\w*|gib)\s+(?:me|us|mir|uns)\s+(?:the|this|that|your|den|diesen|deinen)\s+"
    rf"{_NAME}skill\b"
    # “add the skill Excel to the table”
    rf"|\badd\s+{_THIS_SKILL}[^\n]{{0,200}}?\bto\b"
    # “mach den Skill an”
    r"|\b(?:mach|schalt|stell|dreh)\w*\s+(?:den|diesen|deinen)\s[^\n]{0,60}?\bskill\b(?:\s+\w+){0,3}?\s+(?:an|aus|ein|ab|auf|zu)\W*$"
    r"|\bmake\s+(?:the|this|that|your)\s[^\n]{0,60}?\bskill\s+(?:active|inactive|available|visible)\b"
    # “improve my writing skill”
    rf"|\b(?:improve|train|verbesser\w*|trainier\w*)\s+(?:my|our|his|her|their|meinen?|unseren?)\s+{_NAME}skill\b"
    # “if you make a skill”, “I write a skill”
    r"|\b(?:if|when|whenever|whether|before|after|once|while|until|wenn|falls|ob|bevor|nachdem|sobald)\s+"
    r"(?:you|we|i|he|she|they|somebody|du|wir|ich|man|er|sie)\b"
    rf"|\b(?:i|he|she|they|ich|er|sie|will)\s+(?:(?:often|always|also|oft|immer|auch)\s+)?{_CHANGE}\s",
    re.IGNORECASE,
)
_NOT_THAT_ONE: Final = re.compile(
    r"^\s+(?:says?|said|tells?|told|does|did|shows?|has|had|sets?|describes?|defines?|asks?|wants|needs|requires|names|uses"
    r"|gives|contains?|holds|means|demands|levels?|assessments?|folders?|ordner|lists?|gaps?|pages?|profiles?|tables?|overview|matrix|tree|trainer|coach"
    r"|tests?|format|style|sagt|zeigt|macht|vorgibt|vorschreibt|beschreibt|verlangt|nennt|enthält|steht)\b|^-\w|^['’]s?\b",  # noqa: RUF001 - as above
    re.IGNORECASE,
)
"""“as the skill says”, “the skill level”, “in the skill's style”."""
_LEFT_ALONE: Final = re.compile(
    r"\b(?:leave|leaves|leaving|stays?|remains?|untouched|unchanged|alone|nothing|nichts|lass|lasst|lassen|bleib\w*|unverändert|unberührt"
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
_WHAT_FIRST: Final = re.compile(
    r"^\W*(?:(?:and|but|so|und|aber|also)\W+)?(?:what|when|where|who|why|how|which|was|wann|wo|wer|warum|wie|welche\w*)\b",
    re.IGNORECASE,
)
_WHAT_IT_SAYS: Final = re.compile(
    r"[,;:\n]|\b(?:so|that|which|because|since|about|called|named|how|where|damit|sodass|weil|wie|wo|über)\b",
    re.IGNORECASE,
)
"""Behind the skill, what it shall say begins: “fix the skill so it doesn't use the old list” says no to nothing."""


def _is_only_that(piece: str) -> bool:
    """Whether a piece is little more than the word, and a word of asking."""
    return _ONLY_THAT.search(piece) is not None and (_OF_IT.search(piece) is not None or ":" in piece)


def _is_question(piece: str) -> bool:
    """Whether a piece asks something and wants nothing done."""
    return piece.rstrip().endswith("?") and (_WHAT_FIRST.search(piece) is not None or not _ASKS.search(piece))


def _is_a_wish(piece: str) -> bool:
    return not _is_question(piece) and not _NO.search(piece) and not _NO_SKILL.search(piece)


def _wishes_one(clause: str) -> bool:
    """Whether a skill is what this clause may want made or changed."""
    if (named := _SKILL.search(clause)) is None or _BESIDE.search(clause):
        return False
    ends = _WHAT_IT_SAYS.search(clause, named.end())
    head = clause[: ends.start()] if ends is not None else clause
    if _NO.search(head) or _LEFT_ALONE.search(head) or _TOLD.search(head):
        return False
    found = (form.search(clause) for form in _MAYBE)
    return any(each is not None and not _NOT_THAT_ONE.search(clause[each.end() :]) for each in found)


def _may_ask(piece: str) -> bool:
    """Whether a piece speaks of making or changing a skill, and does not surely mean something else."""
    if (found := _REMEMBER_HOW.search(piece)) is not None:
        return _is_a_wish(piece) and not _OTHERS.search(piece[: found.start()]) and not _DO_YOU_KNOW.search(piece)
    if (named := _SKILL.search(piece)) is None or _AT_WORK.search(piece):
        return False
    before = piece[: named.start()]
    if _OTHERS.search(before) or _NO.search(before) or _NO_SKILL.search(piece):
        return False
    if _MAY_WE.search(piece):
        return True
    return not _is_question(piece) and any(_wishes_one(each) for each in _CLAUSE.split(_PLEASE.sub(" ", piece)))


def speaks_of_one(message: str) -> bool:
    """Whether the word stands anywhere in the message, also where it is not the person's own."""
    return _SKILL.search(message) is not None


def wish(message: str, called: str = "") -> Literal["asked", "maybe", "holds", ""]:
    """What the person's own message wants; `called`: what the Heinzel is called.

    `asked`: a skill, and the whole message is that wish. `maybe`: it speaks of making or changing one, and hz is not
    sure. `holds`: something shall be so from now on. A no is none of the first two.
    """
    if asks_plainly(message, called):
        return "asked"
    theirs = _SKILL_FILE.sub("file", only_theirs(message))
    if len(theirs) > _MOST:
        may = speaks_of_one(theirs)
    else:
        may = any(_may_ask(each) or _is_only_that(each) for each in split(theirs))
    if may:
        return "maybe"
    return "holds" if holds(message) else ""


__all__ = ["speaks_of_one", "wish"]
