"""What the person's own message wants of a skill, read from fixed words, English and German (ADR 0237).

A wish that is found opens every door: neither the switch in Settings nor what the person wrote in a skill themselves is
asked after it. So only a few plain forms are a wish (`asked`), and such a form has to be the whole of its clause. Any
other message that speaks of making or changing a skill may be one (`maybe`), and that is a card. A no they said ends
the same way, only by a plain word of theirs. All of it is read here, without the AI.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._alert_word",
    "heinzel.modules.heinzel._asked_for",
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
from heinzel.modules.heinzel._skill_words import holds, only_theirs

_SKILL: Final = re.compile(r"\bskills?\b", re.IGNORECASE)
_SKILL_FILE: Final = re.compile(r"\bskills?\.(?:md|markdown|txt|py|json|ya?ml|html?|pdf|zip)\b", re.IGNORECASE)
"""The name of a file: “save it as skill.md” asks for no skill."""
_PLEASE: Final = re.compile(r"\s*,?\s*\b(?:please|bitte)\b\s*,?\s*", re.IGNORECASE)
_CLAUSE: Final = re.compile(
    r"[,:\n()]+|\s[-–—]\s|\b(?:and|then|und|dann|sowie)\b",  # noqa: RUF001 - the dashes people write
    re.IGNORECASE,
)
"""Where another thought begins: “make this shorter, and leave the skill alone”."""

# The plain forms ------------------------------------------------------------------------------------------------------

_LEAD: Final = re.compile(
    r"^\W*(?:(?:ok|okay|yes|yeah|ja|good|great|gut|super|now|jetzt|so|also|just|do|then|dann|mal|doch)\b\s*)*"
    r"(?:let['’]?s\s+|(?:can|could|would|will)\s+you\s+|(?:kannst|könntest|würdest)\s+du\s+)?"  # noqa: RUF001 - as above
    r"(?:(?:also|now|just|auch|jetzt|mal|dir|mir)\s+)*",
    re.IGNORECASE,
)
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
_IT: Final = r"(?:this|that|it|these|those|them|all\s+of\s+(?:this|that|it)|these\s+steps|the\s+steps)"
_ES: Final = r"(?:das|dies|es|alles|das\s+alles|die\s+schritte)"
_FROM_IT: Final = r"(?:daraus|hieraus|draus|davon|dafür|hierfür)"
_OF_WORD: Final = r"(?!(?:to|into|in|zu|zum|zur|skills?|not|no|if|when|wenn|falls)\b)[\w'’-]+"  # noqa: RUF001 - as above
_WHAT_OF: Final = rf"(?:of|from|out\s+of|for|aus|für)\s+{_OF_WORD}(?:\s+{_OF_WORD}){{0,5}}"
_OTHERWISE: Final = (
    r"(?:(?:a\s+(?:bit|little)|much|etwas|viel|ein\s+bisschen)\s+)?(?:shorter|longer|simpler|clearer|stricter|better|kürzer"
    r"|länger|einfacher|klarer|strenger|besser)"
)
_DONE: Final = (
    r"(?:do|does|did|done|doing|make|makes|made|making|go|goes|went|work\w*|write|wrote|handle\w*|solve\w*|built|build|set\s+up"
    r"|fix\w*|ran|run|proceed\w*|mach\w*|gemacht|geh\w*|gegangen|ging|läuft|lief|funktionier\w*|schreib\w*|geschrieben"
    r"|erledig\w*|vorgeh\w*|vorgegangen|gelöst|lösen|bau\w*|gebaut)\b"
)
_PLAIN: Final = tuple(
    re.compile(form, re.IGNORECASE)
    for form in (
        # “make a skill of that”, “write a report skill for the garden”, “make two skills of this”
        rf"(?:make|create|write|build)\s+{_NEW}{_NAME}skill(?:\s+{_WHAT_OF})?",
        rf"(?:make|create|write|build)\s+(?:(?:two|three|some|separate|new)\s+){{0,2}}skills\s+(?:of|from|out\s+of)\s+{_IT}",
        rf"make\s+{_IT}\s+(?:into\s+)?{_NEW}{_NAME}skill",
        # “save that as a skill”, “turn this into a new skill for the garden”, “add that to the skill”
        rf"(?:save|keep|store|write|note|put)\s+(?:{_IT}|(?:this|these)\s+\w+)\s+(?:down\s+)?as\s+(?:{_NEW})?skill(?:\s+{_WHAT_OF})?",
        rf"turn\s+{_IT}\s+into\s+{_NEW}{_NAME}skill(?:\s+{_WHAT_OF})?",
        rf"add\s+{_IT}\s+to\s+{_THAT_ONE}{_NAME}skill",
        # “change the skill: ...”, “make the skill shorter”
        rf"(?:change|update|fix|adjust|correct|extend|shorten|edit|rename)\s+{_THAT_ONE}{_NAME}skill(?:\s+accordingly)?",
        rf"make\s+{_THAT_ONE}{_NAME}skill\s+{_OTHERWISE}",
        # “I would like a skill for that”, “that should be a skill”
        rf"i(?:\s+(?:want|need|would\s+like)|['’]d\s+like)\s+(?:to\s+have\s+)?{_NEW}skill\s+(?:of|from|for)\s+{_IT}",  # noqa: RUF001 - as above
        rf"{_IT}\s+(?:should|shall|must)\s+(?:be|become)\s+{_NEW}skill",
        # “mach daraus einen Skill”, “leg dafür einen Skill an”
        rf"(?:mach|erstell|schreib|bau)e?\s+(?:(?:mir|{_FROM_IT})\s+){{0,2}}{_NEW}{_NAME}skill(?:\s+(?:{_FROM_IT}|{_WHAT_OF}))?",
        rf"lege?\s+(?:(?:mir|{_FROM_IT})\s+){{0,2}}{_NEW}{_NAME}skill\s+(?:{_FROM_IT}\s+)?an",
        rf"(?:speicher|merk|schreib|notier|halt)e?\s+(?:dir\s+)?{_ES}\s+als\s+(?:{_NEW}|neuen\s+)?skill(?:\s+(?:auf|fest|ab))?",
        rf"(?:nimm|pack|schreib)e?\s+{_ES}\s+(?:mit\s+)?in\s+{_THAT_ONE}{_NAME}skill(?:\s+(?:auf|rein))?",
        # “ändere den Skill: ...”, “pass den Skill an”, “mach den Skill kürzer”
        rf"(?:änder|korrigier|verbesser|kürz|ergänz|überarbeit|aktualisier)e?\s+{_THAT_ONE}{_NAME}skill(?:\s+entsprechend)?",
        rf"passe?\s+{_THAT_ONE}{_NAME}skill\s+(?:entsprechend\s+)?an",
        rf"mache?\s+{_THAT_ONE}{_NAME}skill\s+{_OTHERWISE}",
        # With the verb at the end: “kannst du daraus einen Skill machen”, “bitte als Skill speichern”
        rf"(?:{_FROM_IT}\s+)?{_NEW}{_NAME}skill\s+(?:(?:{_FROM_IT}|{_WHAT_OF})\s+)?(?:machen|erstellen|schreiben|anlegen|bauen)",
        rf"(?:{_ES}\s+)?als\s+(?:{_NEW}|neuen\s+)?skill\s+(?:speichern|merken|aufschreiben|festhalten|anlegen)",
        rf"{_THAT_ONE}{_NAME}skill\s+(?:entsprechend\s+)?(?:ändern|anpassen|korrigieren|kürzen|ergänzen|überarbeiten)",
        rf"{_THAT_ONE}{_NAME}skill\s+{_OTHERWISE}\s+machen",
        rf"ich\s+(?:hätte\s+gern|möchte|will|brauche)\s+(?:{_FROM_IT}\s+)?{_NEW}skill(?:\s+{_FROM_IT})?",
        rf"(?:{_ES}|daraus)\s+(?:soll|sollte|muss)\s+{_NEW}skill\s+(?:werden|sein)",
    )
)
"""Each has to be the whole of a clause, but for a word of asking before it."""
_PLAIN_HOW: Final = tuple(
    re.compile(form, re.IGNORECASE)
    for form in (
        rf"(?:remember|(?:write|note)\s+down)\s+(?:how|the\s+way)\s+(?:we|you|i)\s+(?:just\s+)?{_DONE}\s+{_IT}(?:\s+as\s+(?:a\s+)?skill)?",
        (
            r"(?:merke?\s+dir|schreibe?\s+(?:dir\s+)?auf|schreibe?\s+dir\s+das\s+auf)[\s,]+wie\s+(?:wir|ich|du|man)\s+"
            rf"{_ES}\s+{_DONE}(?:\s+(?:haben|hat|habe|hast))?(?:[\s,]+als\s+skill)?"
        ),
    )
)
"""“Remember how we did this”: here the whole sentence has to be it."""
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
_ONLY_IF: Final = re.compile(
    r"\b(?:if|unless|when|whenever|once|until|before|after|instead|wenn|falls|sobald|bevor|nachdem|solange|statt|sonst)\b",
    re.IGNORECASE,
)
_TOLD_OF: Final = re.compile(r"\b(?:i|we|he|she|they|you|ich|wir|er|sie|du|man)\b", re.IGNORECASE)
"""“I tried to save it and make a skill of it” tells something; “take these steps and make a skill of them” does not."""


def _is_plain(piece: str) -> bool:
    """Whether a piece asks for a skill in one of the plain forms."""
    if (named := _SKILL.search(piece)) is not None and _OTHERS.search(piece[: named.start()]):
        return False
    if _NO.search(piece) or _ONLY_IF.search(piece) or _AT_WORK.search(piece):
        return False
    whole = " ".join(_PLEASE.sub(" ", piece).split())
    how = _LEAD.sub("", whole, count=1).strip(" .,;:!?")
    if any(form.fullmatch(how) for form in _PLAIN_HOW) and not _DO_YOU_KNOW.search(piece):
        return True
    if _ONLY_THAT.search(piece) and (_OF_IT.search(piece) or ":" in piece):
        return True
    text, before, joined = _PLEASE.sub(" ", piece), "", ""
    for clause, joins in zip([*_CLAUSE.split(text)], [*_CLAUSE.findall(text), ""], strict=True):
        joined = joined.strip().casefold()
        told = (joined in _GOES_ON and _TOLD_OF.search(before) is not None) or (
            joined in _NAMES and _CALLED.search(before) is not None
        )
        own = _LEAD.sub("", clause, count=1).strip(" .,;!?\"'")
        if not (told and before.strip()) and any(form.fullmatch(own) for form in _PLAIN):
            return True
        before, joined = clause, joins
    return False


_GOES_ON: Final = frozenset({"and", "then", "und", "dann", "sowie"})
_NAMES: Final = frozenset({":", "("})
_CALLED: Final = re.compile(
    r"\b(?:is|are|was|called|named|titled?|reads|button|ist|sind|heißt|lautet|steht|titel|knopf)\b", re.IGNORECASE
)
"""“The button is called: make a skill”; “I changed my mind: make a skill” is a wish."""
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


_TAKES_BACK: Final = re.compile(
    r"^\W*(?:no|nein|don.?t|not|nicht|stop|stopp|wait|warte|halt|never\s?mind|forget|vergiss|doch\s+nicht|lieber\s+nicht)\b",
    re.IGNORECASE,
)
"""“Make a skill of it. No, don't.”"""


def wish(message: str) -> Literal["asked", "maybe", "holds", ""]:
    """What the person's own message wants.

    `asked`: a skill, in a plain form. `maybe`: it speaks of making or changing one, and hz is not sure. `holds`:
    something shall be so from now on. A no is none of the first two.
    """
    pieces = split(_SKILL_FILE.sub("file", only_theirs(message)))
    plain = next((at for at, each in enumerate(pieces) if _is_a_wish(each) and _is_plain(each)), None)
    if plain is not None and not any(map(_TAKES_BACK.search, pieces[plain + 1 :])):
        return "asked"
    if plain is not None or any(map(_may_ask, pieces)):
        return "maybe"
    return "holds" if holds(message) else ""


# A no they take back --------------------------------------------------------------------------------------------------

_BY_THEMSELVES: Final = re.compile(
    r"\b(?:yoursel(?:f|ves)|themselves|by\s+itself|on\s+(?:your|their)\s+own|without\s+(?:asking|being\s+asked)(?:\s+me)?"
    r"|selbst|selber|selbstständig|von\s+(?:dir|euch|sich)\s+aus|von\s+allein\w*|ohne\s+(?:mich\s+)?(?:zu\s+fragen|gefragt|nachfrage))\b",
    re.IGNORECASE,
)
_AGAIN: Final = re.compile(r"\b(?:again|wieder)\b", re.IGNORECASE)
_MADE: Final = r"(?:make|making|write|writing|create|creating|learn\w*|mach\w*|schreib\w*|erstell\w*|anleg\w*|lernen)"
_MAKE_SOME: Final = (
    r"(?:(?:yourself|yourselves|again|new|your|own|on|any|a|wieder|selbst|selber|von|dir|euch|aus|ab|jetzt|neue|eigene|einen)"
    r"\s+){0,7}"
)
_SKILLS_MADE: Final = rf"(?:\b{_MADE}\s+{_MAKE_SOME}skills?\b|\b{_MAKE_SOME}skills?\s+{_MAKE_SOME}{_MADE}\b)"
_YOU_MAY: Final = re.compile(
    rf"^(?:you|du|ihr)\s+(?:may|can|should|are\s+allowed\s+to|darfst|dürft|kannst|könnt|sollst)\s+(?:now\s+|jetzt\s+)?{_SKILLS_MADE}",
    re.IGNORECASE,
)
_DO_MAKE: Final = re.compile(rf"^(?:start\s+|begin\s+)?{_SKILLS_MADE}", re.IGNORECASE)
_THEY_MAY: Final = re.compile(r"^skills\s+(?:may|can|should|dürfen|können|sollen)\b", re.IGNORECASE)
_I_ALLOW: Final = re.compile(
    rf"^(?:i\s+|we\s+|ich\s+)?(?:allow|erlaube?)\s+(?:(?:you|dir)\s+)?(?:to\s+|again\s+to\s+)?(?:{_SKILLS_MADE}|{_MAKE_SOME}skills\b)",
    re.IGNORECASE,
)
_BUT_ONLY: Final = re.compile(
    r"\b(?:no\s+longer|any\s?more|nobody|no\s+one|none|only|just\s+when|ask\w*|before|unless|until|after|later|first|if|when"
    r"|once|except|less|rather|instead|forbid\w*|wrong|mistake|nur|niemand\w*|frag\w*|nachfrag\w*|gefragt|bevor|vorher|erst"
    r"|zuerst|wenn|falls|sobald|solange|außer|weniger|seltener|statt|verb[io]\w*|falsch|fehler|yes|ja|zustimm\w*|approv\w*"
    r"|permission|erlaubnis|card|karte)\b",
    re.IGNORECASE,
)
"""“You may no longer”, “ask before you do”, “nur noch mit meinem Ja”: no such message takes a no back."""


def _own_wishes(message: str) -> list[str]:
    """The pieces of a message that say no to nothing and tell nothing that somebody else wants."""
    return [each for each in split(only_theirs(message)) if _is_a_wish(each) and not _OTHERS.search(each)]


def _bare(piece: str) -> str:
    """A piece without a word of asking and what leads up to it."""
    return _LEAD.sub("", " ".join(_PLEASE.sub(" ", piece).split()), count=1)


def allows_again(message: str) -> bool:
    """Whether the person says here that skills may come by themselves again, after they said never.

    Any word in the message that may mean “only if” or “ask first” leaves the no as it is.
    """
    theirs = re.sub(r"^\W*(?:yes|ja)\b", " ", only_theirs(message), flags=re.IGNORECASE)
    if _BUT_ONLY.search(_BY_THEMSELVES.sub(" ", theirs)):
        return False
    told = [each for each in _own_wishes(message) if not each.rstrip().endswith("?")]
    return any(_allows(_bare(each)) for piece in told for each in _CLAUSE.split(piece))


def _allows(piece: str) -> bool:
    alone, again = _BY_THEMSELVES.search(piece) is not None, _AGAIN.search(piece) is not None
    return (
        _I_ALLOW.search(piece) is not None
        or ((alone or again) and (_YOU_MAY.search(piece) or _THEY_MAY.search(piece)) is not None)
        or (alone and again and _DO_MAKE.search(piece) is not None)
    )


# One they switched off, on again --------------------------------------------------------------------------------------

_USE: Final = (
    r"(?:(?:you|du)\s+(?:may|can|should|darfst|kannst|sollst)\s+)?(?:use|go\s+by|switch|turn|enable|activate|nutze?|benutze?"
    r"|verwende?|nimm|schalte?|aktiviere?|arbeite\s+(?:wieder\s+)?(?:mit|nach))"
)
_USED: Final = r"(?:nutzen|benutzen|verwenden|einschalten|anschalten|aktivieren|nehmen)"
_ON: Final = r"(?:again|on|for\s+you|for\s+yourself|now|from\s+now\s+on|wieder|ein|an|ab\s+jetzt)"
_THE: Final = r"(?:(?:the|this|that|your|den|dem|diesen|diesem|deinen|deinem)\s+)?"
_WORDS: Final = r"(?P<name>(?:[\w'’-]+\s+){0,5}?)"  # noqa: RUF001 - the apostrophe people write
_THE_SKILL: Final = re.compile(
    rf"^(?:{_USE}\s+(?:on\s+)?|(?:du\s+(?:darfst|kannst|sollst)\s+)?(?=[^\n]*\b{_USED}\b)){_THE}{_WORDS}skill\b",
    re.IGNORECASE,
)
_ITS_NAME: Final = re.compile(rf"^{_USE}\s+(?:on\s+)?{_THE}{_WORDS}(?:{_ON}\s*)+$", re.IGNORECASE)
_USE_IT: Final = re.compile(rf"^{_USE}\s+(?:on\s+)?(?:it|ihn|den)(?:\s+{_ON})*$", re.IGNORECASE)
_OFF: Final = re.compile(
    r"\b(?:off|out|down|less|no\s+longer|any\s?more|instead|rather|only|if|when|unless|aus|ab(?!\s+jetzt)|weniger|statt|nur"
    r"|wenn|falls|außer|ausschalten|abschalten)\b",
    re.IGNORECASE,
)
_GENERAL: Final = frozenset({"new", "old", "same", "neuen", "alten", "gleichen", "selben", "wieder", "again"})


def _calls(said: str, name: str) -> bool:
    """Whether the words before “skill” can be this one's name; none at all can be any."""
    its = [each[:4] for each in name.casefold().split("-")]
    words = [each for each in re.findall(r"[^\W_]+", said.casefold()) if each not in _GENERAL]
    return not words or any(each[:4] in its for each in words)


def wants_it_used(message: str, name: str) -> bool:
    """Whether the person says here that this skill shall be used, after they switched it off for a Heinzel.

    They speak of a skill, call this one by its whole name, or say “use it”, and nothing before it that “it” could be.
    """
    pieces = [each for each in _own_wishes(message) if re.search(r"\w", _bare(each))]
    for piece in pieces:
        clauses = [each for each in map(_bare, _CLAUSE.split(_PLEASE.sub(" ", piece))) if re.search(r"\w", each)]
        of_a_skill = _SKILL.search(piece) is not None
        for at, each in enumerate(clauses):
            clause = each.strip(" .,;!?")
            if _OFF.search(clause):
                continue
            if (found := _THE_SKILL.search(clause)) is not None and _calls(found["name"], name):
                return True
            words = name.replace("-", " ").casefold()
            if " " in words and (found := _ITS_NAME.search(clause)) is not None and _same(found["name"], words):
                return True
            if (of_a_skill or (at == 0 and piece is pieces[0])) and _USE_IT.search(clause):
                return True
    return False


def _same(said: str, words: str) -> bool:
    return " ".join(said.replace("-", " ").casefold().split()) == words


__all__ = ["allows_again", "wants_it_used", "wish"]
