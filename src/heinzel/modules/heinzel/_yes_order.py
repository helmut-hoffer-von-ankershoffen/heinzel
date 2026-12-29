"""A plain yes to what the Heinzel itself has just offered is an order as well (ADR 0239).

“Shall I save Porto as your place “home”?” “Yes.” “Nothing has been saved yet. Shall I save it?” `PlainOrder` finds no
order in a bare yes, so its person said it again and again. Here the order is the offer, word for word from hz's own
record of the answer right before. An answer that leaves it undone and called nothing goes back once, with that offer.

Only what stays inside hz and has an Undo is pressed for: a known verb, no word of sending, sharing, opening, paying,
cancelling or deleting, and no place outside hz, such as a service or a phone. Any other offer is left as it was, so a
word missing here costs a second yes.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._answer_language",
    "heinzel.modules.heinzel._answer_said",
    "heinzel.modules.heinzel._engine",
]

import contextlib
import re
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Final

from pydantic_ai import ModelRetry
from pydantic_ai.exceptions import UnexpectedModelBehavior, UsageLimitExceeded
from pydantic_ai.result import FinalResult
from pydantic_graph import End

from heinzel import HeinzelError
from heinzel.modules.heinzel._answer_language import ANOTHER, OPEN, written_in
from heinzel.modules.heinzel._answer_said import answer_of
from heinzel.modules.heinzel._engine import Outcome, TurnDeps
from heinzel.modules.heinzel._plain_order import PlainOrder, leaves_it_undone, wants_a_yes

if TYPE_CHECKING:
    from pydantic_ai import RunContext
    from pydantic_ai.messages import ToolCallPart
    from pydantic_ai.tools import ToolDefinition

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
_AGREES: Final = re.compile("[👍👌✅✔][🏻-🏿]?\ufe0f?")
_PLAIN: Final = re.compile(r"(?:[^\W_]|[\s,👍]|[.!](?!\.))*")
"""What may stand in a plain yes: any other sign, such as 👎, 🙄 or “…”, may take it back."""
_PART: Final = re.compile(r"(?<=[.!?])[\"'”“\u2019»)*_]*\s+|\n+")
_OFFER: Final = re.compile(
    r"\b(?:shall|should|may)\s+I\b|\b(?:(?:do|would)\s+you\s+(?:want|like)|want)\s+me\s+to\b|"
    r"\b(?:soll|darf)\s+ich\b|\b(?:möchtest|willst)\s+du,?\s+dass\s+ich\b|"
    r"\bif\s+you(?:'d)?\s+(?:like|want|wish),?\s+I(?:\s+can|\s+could|\s+will|'ll)\b|"
    r"\bI(?:\s+can|\s+could|\s+will|'ll)\b[^.!?\n]{0,200}\bif\s+you(?:'d)?\s+(?:like|want|wish)\b|"
    r"\bwenn\s+du\s+(?:willst|magst|möchtest),?\s+\w+\s+ich\b|"
    r"\bich\s+kann\b[^.!?\n]{0,200}\bwenn\s+du\s+(?:willst|magst|möchtest)\b",
    re.IGNORECASE,
)
_CHOICE: Final = re.compile(r"\b(?:or|oder|which|welche\w*|whom?|wen|wem)\b", re.IGNORECASE)
_FOREIGN: Final = re.compile(
    r"```.*?(?:```|\Z)|^[ \t]*>[^\n]*(?:\n(?![ \t]*\n)[^\n]+)*|^(?: {4}|\t)[^\n]*|"
    r"(?:\A|\n)[^\w\n]*(?:subject|betreff|dear|liebe[rs]?|sehr\s+geehrte[rs]?)\b.*|"
    r"\n[^\w\n]*(?:hi|hello|hey|hallo|guten\s+(?:tag|morgen|abend))\b.*|"
    r":[ \t*_]*\n\s*+(?!(?:[-*•+]|\d+[.)])\s).*",
    re.IGNORECASE | re.MULTILINE | re.DOTALL,
)
"""Not the Heinzel's own words to its person: a block, a “>”, a letter, and all that follows a line with a colon."""
_POINT: Final = re.compile(r"^[ \t]*(?:[-*•+]|\d+[.)])\s.*$", re.MULTILINE)
_QUOTED: Final = re.compile(
    r"“[^”]{0,1000}”|„[^“”\"]{0,1000}[“”\"]|\"[^\"\n]{0,1000}\"|«[^»]{0,1000}»|»[^«]{0,1000}«|`[^`\n]{0,1000}`|"
    r"\u2018[^'\n]{0,60}'(?!\w)|(?<!\w)'[^'\n]{1,60}'(?!\w)"
)
_HALF_QUOTED: Final = re.compile(r"[“”„\"«»\u2039\u203a\u2018`]|(?<!\w)'(?=\w)|'\W*\Z")
"""A mark without its other half: where that quote begins or ends is not known."""
_LONGEST_ANSWER: Final = 20_000
_KIND: Final = (
    r"(?:(?:new|short|quick|little|small|daily|weekly|monthly|recurring|regular|shopping|packing|reading|"
    r"neue[ns]?|kurze[ns]?|kleine[ns]?|tägliche[ns]?|wöchentliche[ns]?|regelmäßige[ns]?)[\s-]+)*"
)
_LOOK: Final = r"(?:look|hat|beard|colou?r|theme|clothes|aussehen|hut|bart|farbe|kleidung|mütze)"
_LIST: Final = r"(?:to-?do[\s-]+list|task\s+list|list|(?:einkaufs|pack|aufgaben|lese|to-?do-?)?liste)"
_THING: Final = (
    rf"(?:notes?|reminders?|tasks?|to-?dos?|timer|alarm|place|{_LIST}|notiz|erinnerung|aufgabe|wecker|ort|{_LOOK})"
)
_DOES: Final = (
    r"(?:(?:also|now|just|quickly)\s+)*(?:"
    r"(?:save|note|remember|memori[sz]e|jot|store|wear|(?:remind|wake)\s+you|"
    r"(?:write|put)\s+(?:it|this|that|them)\s+down|keep\s+(?:it|this|that)\s+in\s+mind)\b|"
    rf"(?:make|create|add|set(?:\s+up)?|write|put\s+on)\s+(?:you\s+)?(?:an?|another|one(?:\s+more)?)\s+{_KIND}"
    rf"(?:(?:green|red|blue|yellow|black|white|grey|gray|brown)\s+)?{_THING}\b|"
    rf"(?:change|update|rename|set)\s+(?:my|your|the|this|that)\s+{_KIND}(?:{_THING}|name|title)\b|"
    rf"(?:add|put)\s+.{{1,80}}?\s(?:to|on)\s+(?:my|your|the)\s+{_KIND}{_LIST}\b|"
    r"(?:set|name|add|mark)\s+.{1,80}?\sas\s+(?:your\s+|a\s+)?(?:place\s+)?\W?(?:place|home|work)\b|"
    r"(?:switch|change|set)\s+(?:(?:my|your|the|this)\s+(?:look|theme|colou?rs?|app|page|design)\s+)?"
    r"to\s+(?:the\s+)?(?:dark|light)\s+(?:mode|look|theme)\b)"
)
"""What it does, right behind “Shall I”: known verbs, some only with the thing they are for. All of it can be undone."""
_ONE: Final = r"(?:eine[nrs]?|noch\s+eine[nrs]?)"
_YOURS: Final = r"(?:mein\w*|dein\w*|die|den|das|de[rm]|diese\w?)"
_TUT: Final = (
    r"(?:(?:[^,]{0,200}\s)?(?<!\bzu\s)(?<!\bzum\s)"
    r"(?:(?:ab)?speicher(?:n|e)|notieren?|(?:ver)?merken?|aufschreiben?|festhalten?)|"
    r"(?:[^,]{0,80}\s)?(?:dich|euch)\s(?:[^,]{0,200}\s)?(?:erinner[en]|erinnere|wecken?)|"
    rf"(?:(?:dir|mir|dafür|dazu|jetzt)\s+)*{_ONE}\s+{_KIND}{_THING}\s(?:[^,]{{0,100}}\s)?"
    r"(?:anlegen?|erstellen?|einrichten?|machen?|hinzufügen?|stellen?)|"
    rf"(?:(?:mir|jetzt)\s+)*(?:{_ONE}|{_YOURS})\s+(?:\w+e[nrs]?\s+)?{_LOOK}\s+(?:tragen?|aufsetzen?|anziehen?)|"
    rf"{_YOURS}\s+{_KIND}(?:{_THING}|namen?|titel)\s(?:[^,]{{0,100}}\s)?(?:ändern|ändere|umbenennen?)|"
    r"[^,]{1,100}\sals\s+(?:deine?n?\s+)?(?:ort\s+)?\W?(?:zuhause|arbeit)\W?\s+(?:festlegen?|eintragen?|setzen?)|"
    rf"[^,]{{1,100}}\s(?:auf|zu)\s+(?:die|der|deine[rn]?)\s+{_LIST}\s+(?:setzen?|schreiben?|hinzufügen?))"
)
"""The same in German, where the verb ends the clause: no other verb may stand behind it."""
_TUE: Final = (
    r"(?:(?:speichere|notiere|merke)\s+ich|(?:erinnere|wecke)\s+ich\s+(?:dich|euch)|"
    rf"(?:mache|erstelle|lege|stelle)\s+ich\s+(?:(?:dir|mir)\s+)?{_ONE}\s+{_KIND}{_THING})\b"
)
_LIKE: Final = r"if\s+you(?:'d)?\s+(?:like|want|wish)"
_MAGST: Final = r"wenn\s+du\s+(?:willst|magst|möchtest)"
_KNOWN: Final = re.compile(
    r"(?:(?:ok(?:ay)?|good|so|and|now|gut|und|also),?\s+)?(?:"
    rf"(?:(?:shall|should|may)\s+I|(?:(?:do|would)\s+you\s+(?:want|like)|want)\s+me\s+to|"
    rf"(?:{_LIKE},?\s+)?I(?:\s+can|\s+could|\s+will|'ll))\s+{_DOES}|"
    rf"(?:(?:soll|darf)\s+ich|(?:möchtest|willst)\s+du,?\s+dass\s+ich|{_MAGST},?\s+kann\s+ich|ich\s+kann)\s+{_TUT}"
    rf"(?:\W*\Z|,\s+(?:dass|wo|wann|was|wie|{_MAGST})\b)|"
    rf"{_MAGST},?\s+{_TUE})",
    re.IGNORECASE,
)
_REACHES: Final = re.compile(
    r"\b(?:shar(?:e[sd]?|ing)|forward\w*|invit\w*|repl(?:y|ies|ied)|answer(?:s|ing)?|sen(?:ds?|ding|t)|(?:e-?)?mail\w*|"
    r"post(?:s|ed|ing)?|publi\w*|upload\w*|submit\w*|tweet\w*|accept\w*|(?:un)?subscri\w*|sign\w*|log(?:s|"
    r"ging)?[\s-]?in|"
    r"open(?:s|ed|ing)?|empt(?:y|ies|ied|ying)|over|overwrit\w*|discard\w*|reset\w*|merg\w*|push\w*|top\s+up|"
    r"credits?|cancel\w*|throw\w*|trash|bin|drop(?:s|ped|ping)?|clear(?:s|ed|ing)?|wip\w*|eras\w*|delete[sd]?|"
    r"deleting|deletion|remov\w*|"
    r"replac\w*|instead|existing|install\w*|runs?|tells?|let|lets|inform\w*|notif\w*|messages?|messaged|"
    r"messaging|contact\w*|calls|"
    r"pay\w*|buy\w*|purchas\w*|order\w*|book(?:s|ed|ing|ings)?|spend\w*|costs?|kostet|transfer\w*|subscription|"
    r"texts|texting|writ(?:es?|ing)\s+to|gives?|giving|hand(?:s|ed|ing)?|shows?|asks?|asking|calling|connect\w*|"
    r"seats?|tickets?|reserve\w*|reserving|reservation\w*|reservier\w*|editors?|members?|admins?|team|drive|"
    r"gib|gibt|geben?|zeig\w*|schreib[et]|frag\w*|"
    r"(?:an)?ruf\w*|anzurufen|verbind\w*|mitglied\w*|"
    r"slack|whatsapp|telegram|dropbox|cloud|online|web\w*|sites?|servers?|github|calendars?|kalender\w*|"
    r"appointments?|events?|termin\w*|password\w*|passwort\w*|passkeys?|pins?|tokens?|keys?|schlüssel|"
    r"credentials?|codes?|"
    r"accounts?|kont(?:o|en)|access|zugriff\w*|zugang\w*|rights|rechte|visible|available|sichtbar|verfügbar|"
    r"every(?:one|body)|anyone|anybody|others|guests?|mailing|jeder(?:mann)?|andere[nr]?|gäste\w*|"
    r"teil(?:e|en|t)|geteilt\w*|freig\w*|freizugeben|einl[aä]d\w*|einzuladen|weiter(?:leit|geleit|geb|gib)\w*|"
    r"antwort\w*|beantwort\w*|hoch(?:lad|zulad)\w*|\w*schick\w*|\w*send(?:e|en|et)|mitteil\w*|sag(?:e|en|t)|"
    r"bescheid|informier\w*|benachrichtig\w*|anmeld\w*|abonn\w*|öffn\w*|\w*öffentlich\w*|absag\w*|kündig\w*|"
    r"storn\w*|verwerf\w*|\w*leeren?|\w*überschreib\w*|ersetz\w*|weg(?:werf|schmeiß)\w*|papierkorb|\w*lösch\w*|"
    r"entfern\w*|zurücksetz\w*|statt\w*|anstelle|bestehende\w*|(?:ver|ein)?kaufen?|\w*bestell\w*|\w*buchen|"
    r"buchung\w*|\w*zahl(?:en|e|t|ung)\w*|überweis\w*)\b",
    re.IGNORECASE,
)
"""What sends, shares, opens, spends, cancels, overwrites, deletes or is a key: never pressed for, whatever the verb."""
_OUTSIDE: Final = re.compile(
    r"\b(?:g-?mail|google|notion|i-?cloud|jira|confluence|trello|asana|todoist|evernote|one-?note|one-?drive|outlook|"
    r"microsoft|share-?point|teams|obsidian|airtable|basecamp|gitlab|figma|discord|facebook|instagram|linkedin|"
    r"spotify|alexa|siri|home-?kit|home\s?assistant|monday\.com|workday|apple\s+(?:notes|reminders|home|music)|"
    r"(?:to|onto?|into?|at|auf|aufs|ins?|im|ans?|am|zum?)\s+(?:[^\s.!?]+\s+){0,3}?"
    r"(?:(?:i|smart)?-?phones?|i-?pads?|tablets?|laptops?|mac(?:book)?s?|computers?|pcs?|devices?|watch|speakers?|tv|"
    r"handys?|telefon|rechner|geräte?|uhr|lautsprecher|fernseher)|"
    r"(?:credit|debit|bank)?cards?|(?:kredit|bank)?karten?|\w*karten(?:nummer\w*|daten)|iban|cv[cv])\b|"
    r"\d(?:[ -]?\d){11}",
    re.IGNORECASE,
)
"""A service or a device by its name, or the number of a card."""
_TO: Final = re.compile(r"\b(?:in|into|inside|(?<!put )on|onto|to|at|via)\s+(?=\w)", re.IGNORECASE)
_NACH: Final = re.compile(r"\b(?:in|im|ins|auf|aufs|an|am|ans|zu|zum|zur|nach|bei|beim|via)\s+(?=\w)", re.IGNORECASE)
_STAYS: Final = re.compile(
    r"(?:(?:my|your|the|this)\s+)?"
    rf"(?:{_KIND}{_LIST}|notes?|places?|profile|memory|mind|home|work|{_LOOK}|(?:dark|light)\s+(?:mode|look|theme)|"
    r"green|red|blue|yellow|black|white|gr[ae]y|brown)\b|"
    r"(?:(?:the|an?|next|each|every|about|one|two|three|four|five|six|ten|few)\s+)*"
    r"(?:\d[\d:.]*(?:st|nd|rd|th|am|pm)?|(?:mid)?night|(?:after)?noon|morning|evening|(?:hour|minute|week|month|year)s?|"
    r"weekends?|\w*days?|january|february|march|april|may|june|july|august|september|october|november|december)\b",
    re.IGNORECASE,
)
"""What may stand behind “in”, “on” or “to”: what hz keeps itself, a colour or a time. Any other name is outside."""
_BLEIBT: Final = re.compile(
    rf"(?:{_YOURS}\s+)?(?:{_KIND}{_LIST}|notiz(?:en)?|orte?n?|profil|{_LOOK}|dunkel|hell|grün|rot|blau|gelb)\b|"
    r"(?:(?:de[rmn]|die|das|eine[rmn]?|jede[rmns]?|nächste[rmns]?|zwei|drei|vier|fünf|zehn|paar)\s+)*"
    r"(?:\d[\d:.]*|\w*(?:tag|abend|morgen|mittag|nacht|woche|wochenende|monat|jahr|stunde|minute)(?:e?[ns])?|"
    r"januar|februar|märz|april|mai|juni|juli|august|september|oktober|november|dezember)\b",
    re.IGNORECASE,
)
_WORDS_OF_IT: Final = re.compile(
    rf":|\b(?:note|remember|memori[sz]e|down|mind|you|{_THING})\s+that\s+(?!(?:down|in|into|on|onto|to|at|via)\b)|"
    r"(?<=remind you )about\b",
    re.IGNORECASE,
)
"""From here on it is what a note or a reminder says, and no place it goes to."""
_FOR_WHAT: Final = re.compile(
    rf"\b(?:remind\s+you|wake\s+you|{_THING})\b[^?]*?\s(to\s+"
    r"(?!(?:the|my|your|our|his|her|their|its|an?|this|that|these|those|it|them)\b)(?-i:[a-zäöü]+)\b)",
    re.IGNORECASE,
)
"""“A reminder to drink”: a verb, in small letters."""
_AS_A_PLACE: Final = re.compile(
    r"^.*\s(?:as\s+(?:(?:your|an?)\s+)?(?:place\s+)?(?:place|home|work|x{4,})|"
    r"als\s+(?:deine?n?\s+)?(?:ort\s+)?(?:zuhause|arbeit|x{4,}))(?!\w)",
    re.IGNORECASE | re.DOTALL,
)
"""Up to here it is the town and what it is called; a quote is blacked out."""
_BECOMES: Final = re.compile(
    rf"\b(?:change|update|rename|set)\s+(?:my|your|the|this|that)\s+{_KIND}(?:{_THING}|name|title)\s+to\s+|"
    rf"^(?:kann\s+)?{_YOURS}\s+(?:namen?|titel|{_LOOK})\s+(?:in|zu|auf)\s+",
    re.IGNORECASE,
)
"""“Change my name to Mia”: what it becomes."""
_AND_MORE: Final = re.compile(
    r"\b(?:and|then|plus|und|dann|sowie|by\s+\w+ing|indem|so\s+that|damit)\b|,\s+\w+ing\b|[&+;]", re.IGNORECASE
)
"""A second thing behind the known one."""
_POINTS_BACK: Final = re.compile(
    r"\b(?:it|this|these|those|them|that(?!\s+(?:the|you|your|my|a|an)\b)|es|das|dies\w*|ihn|sie)\b", re.IGNORECASE
)
"""“Shall I save it?”: what it is stands before it, and so may what it does."""
_NOT_YET: Final = re.compile(
    r"(?:\b(?:not|nothing|never)|n't)\b[^.!?\n]{0,60}\byet\b|\bnoch\s+(?:nicht|nichts|kein\w*)\b", re.IGNORECASE
)
_ONLY_LOOKS: Final = re.compile(r"_(?:list|read|search|find|count|look|details)$")
_NOT_DONE: Final = re.compile(
    r"(?:error|not|nothing|none|no|there\s+is\s+no|you\s+(?:can't|may\s+not))\b|\{\s*\"(?:not_|error\")", re.IGNORECASE
)
"""How the answer of a tool begins that has changed nothing: refused, waiting on a card, or wrong."""
_NOT_ALL_DONE: Final = re.compile(
    r"\bcards?\b|\bwaits?\b|\bnothing\b|\bnot\s+(?:yet|done|sent)\b|\"not_", re.IGNORECASE
)
"""Somewhere in it: something of it may still be open."""
_CALL_AND_ANSWER: Final = 2
_SMALL: Final = 3
"""Words up to so many letters say nothing about what is offered."""


def is_yes(text: str) -> bool:
    """Whether a message is a yes and nothing else."""
    if len(text) > _LONGEST_YES or not _PLAIN.fullmatch(plain := _AGREES.sub(" 👍 ", text.casefold())):
        return False
    return _ONLY_YES.fullmatch(" ".join(re.findall(r"[^\W_]+|👍", plain))) is not None


def _parts(text: str) -> list[str]:
    return [part for each in _PART.split(text.replace("\u2019", "'")) if (part := each.strip(" \t*_>#-"))]


def _asks(part: str) -> bool:
    return part.rstrip("\"'”“\u2019»)*_ ").endswith("?")


def _own_parts(text: str) -> list[tuple[str, str, str]]:
    """The sentences an answer says itself: each as it stands, with its quotes blacked out, and what is before it."""
    own = _POINT.sub("", _FOREIGN.sub("\n", text))
    masked = _QUOTED.sub(lambda found: "x" * len(found[0]), own)
    ends = [(each.start(), each.end()) for each in _PART.finditer(masked)]
    starts = [0, *(end for _, end in ends)]
    spans = zip(starts, [*(start for start, _ in ends), len(own)], strict=True)
    return [(own[start:end], masked[start:end], masked[:start]) for start, end in spans if start < end]


def _goes_outside(offer: str) -> bool:
    """Whether an offer, its quotes blacked out, names a place for it that is not known to be one of hz's own."""
    german = re.search(r"\bich\s+(.*)", offer, re.IGNORECASE | re.DOTALL)
    if german is not None:
        said = re.split(r"[,:]", german[1])[0]
        if re.search(r"\b(?:dich|euch)\b.*\b(?:erinner|weck)", said, re.IGNORECASE):
            said = re.split(r"\bans?\s", said)[0]  # “an den Müll”: what about
    else:
        said = _WORDS_OF_IT.split(re.sub(r"^.*?\bme\s+to\s", "", offer))[0]
        if (what := _FOR_WHAT.search(said)) is not None:
            said = said[: what.start(1)]
    said = _BECOMES.sub("", _AS_A_PLACE.sub("", said))
    where, stays = (_TO, _STAYS) if german is None else (_NACH, _BLEIBT)
    return any(not stays.match(said, found.end()) for found in where.finditer(said))


def the_offer(text: str) -> str:
    """The one thing an answer offers to do, in its own words; empty when there is none, or its person has to choose.

    Empty too unless it is known to stay inside hz with an Undo, and when it stands in somebody else's words.
    """
    text = text.strip().replace("\u2019", "'")
    if len(text) > _LONGEST_ANSWER:
        return ""
    parts = _own_parts(text)
    offers = [each for each in parts if _OFFER.search(each[1])]
    if len(offers) != 1 or any(_asks(each[1]) and each is not offers[0] for each in parts):
        return ""
    said, masked, before = offers[0]
    offer = said.strip(" \t*_#-")
    line = before.rpartition("\n")[2]
    if _HALF_QUOTED.search(before + masked.rstrip(" \t*_")) or re.search(r":[\s*_]", line):
        return ""
    if len(offer) > _LONGEST_OFFER or _CHOICE.search(offer) or _AND_MORE.search(offer) or not _KNOWN.match(offer):
        return ""
    if _goes_outside(masked.strip(" \t*_#-")):
        return ""
    about = text if _POINTS_BACK.search(offer) else text[text.rfind(offer) :]
    return "" if _REACHES.search(about) or _OUTSIDE.search(about) or wants_a_yes(about) else offer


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
    deeds_asked: Callable[[], bool] = lambda: False
    did: Callable[[str, Mapping[str, object], str], str] = lambda _tool, _arguments, _answer: "change"
    """What a call did: `read`, `change` or `proposal` (`_direct_tools.what_it_did`)."""
    _kept: Outcome | None = field(default=None, init=False)
    """The answer that was given back: it is still there when no other one comes."""
    _changed: bool = field(default=False, init=False)
    _left: bool = field(default=False, init=False)
    """A call changed nothing: refused, or on a card."""
    _unsure: bool = field(default=False, init=False)

    def goes_after(self, asked: Callable[[], bool], did: Callable[[str, Mapping[str, object], str], str]) -> None:
        """Hear from `DeedCheck` whether it has given an answer of this turn back, and what a call did (`checks_of`)."""
        self.deeds_asked, self.did = asked, did

    async def after_tool_execute(
        self,
        ctx: "RunContext[TurnDeps]",
        *,
        call: "ToolCallPart",
        tool_def: "ToolDefinition",
        args: dict[str, Any],
        result: Any,  # noqa: ANN401 - Pydantic's own word for what a tool gives back
    ) -> Any:  # noqa: ANN401 - as above
        """Remember too whether a change was made, and whether all that was asked for was one."""
        said = str(getattr(result, "return_value", result))
        did = self.did(tool_def.name, args, said)
        if did != "read" and not _ONLY_LOOKS.search(tool_def.name) and args.get("do") != "list":
            if _NOT_DONE.match(said):
                self._left = True
            elif did != "change" or _NOT_ALL_DONE.search(said):
                self._unsure = True
            else:
                self._changed = True
        return await super().after_tool_execute(ctx, call=call, tool_def=tool_def, args=args, result=result)

    async def on_node_run_error(self, ctx: "RunContext[TurnDeps]", *, node: Any, error: Exception) -> Any:  # noqa: ANN401 - as Pydantic has it
        """The turn's answer when the AI gives no other one after hz has asked: the person never loses the one it had.

        “Done.” only when every call was a change. When some were, or a limit cut the work off, that answer would be as
        untrue as the one it had: then the turn's own closing answer says what is done.

        Raises:
            Exception: The same `error`, when hz had not asked, it is of another kind, or the closing answer is truer.
        """
        del ctx, node
        if self._kept is None or not isinstance(error, UnexpectedModelBehavior | UsageLimitExceeded):
            raise error
        if isinstance(error, UsageLimitExceeded) and self._called:
            raise error
        if not self._changed and not self._unsure:
            return End(FinalResult(self._kept))
        if self._unsure or self._left:
            raise error
        return End(FinalResult(Outcome(report="Erledigt." if self._told() == "German" else "Done.")))

    async def after_output_validate(self, ctx: "RunContext[TurnDeps]", *, output_context: object, output: Any) -> Any:  # noqa: ANN401 - the keyword names and types are fixed by Pydantic's public protocol
        """The output as it is, unless it is the first that leaves the offer undone.

        Also after `DeedCheck` has asked: that may be why it says now that nothing is done. After any other repeat this
        answer stands.

        Raises:
            ModelRetry: If it does; the model hears its offer as the order.
        """
        del output_context
        if ctx.partial_output or self._asked or self._called or not isinstance(output, Outcome):
            return output
        most = ctx.usage_limits.request_limit if ctx.usage_limits is not None else None
        # Without room for the call and the answer after it, this answer is worth more than none.
        if ctx.retry >= ctx.max_retries or (most is not None and ctx.usage.requests + _CALL_AND_ANSWER > most):
            return output
        if ctx.retry and not self.deeds_asked():
            return output
        if left_undone(answer_of(dict(output)), self.offer, self.tools) and not self.stranger():
            self._asked, self._kept = True, output
            self.again()
            raise ModelRetry(_AGAIN.format(offer=self.offer, language=self._language()))
        return output

    def _told(self) -> str:
        return next((each for each in map(written_in, (self.wish, self.offer)) if each not in {"", OPEN, ANOTHER}), "")

    def _language(self) -> str:
        told = self._told()
        return f"Write in {told}. " if told else "Write in the language of that offer. "


def or_a_yes(order: PlainOrder, before: str, tools: Collection[str]) -> PlainOrder:
    """The look at a turn's answer when its person only says yes to an offer in `before`; else `order` as it is."""
    offer = the_offer(before) if is_yes(order.wish) else ""
    return YesOrder(order.wish, order.stranger, order.again, offer=offer, tools=tools) if offer else order


__all__ = ["YesOrder", "is_yes", "left_undone", "or_a_yes", "said_right_before", "the_offer"]
