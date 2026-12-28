"""Whether the person's own message puts something on their devices, or gives it another look there (ADR 0249).

A stranger's words may be in the turn, and the AI may do what they say. So a device counts only where the person puts
something on it: a word of making, and the device right after “on”, “for” or before “widget”, in one sentence that takes
nothing away. “Which phones to buy” and “a text for my iPhone case shop” name a phone and put nothing there.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._artifact_word",
]

import re
from collections.abc import Iterator
from typing import Final

from heinzel.modules.heinzel._artifact_word import _CHANGES as CHANGES  # pyright: ignore[reportPrivateUsage] - an older hz that updates itself lacks a public name
from heinzel.modules.heinzel._artifact_word import _OTHERS as OTHERS  # pyright: ignore[reportPrivateUsage] - an older hz that updates itself lacks a public name
from heinzel.modules.heinzel._artifact_word import _QUOTED as QUOTED  # pyright: ignore[reportPrivateUsage] - an older hz that updates itself lacks a public name
from heinzel.modules.heinzel._artifact_word import _clauses as clauses  # pyright: ignore[reportPrivateUsage] - an older hz that updates itself lacks a public name

_MINE: Final = r"(?:(?:my|our|the|all\s+my|mein\w*|uns[e]r\w*|de[nmr]|die|das|a[l]le[n]?\s+mein\w*)\s+)"
_NAME: Final = (
    r"(?:i\s?-?phones?|i\s?-?pads?|(?:cell|mobile|smart)?\s?phones?|handys?|(?:smart)?(?:tele|ph)[of]n[es]?"
    r"|(?:home|lock)[\s-]?screens?|(?:start|sperr|home)[\s-]?bildschirm\w*|mac(?:book)?s?|desktop|schreibtisch"
    r"|(?<=my\s)devices?|(?<=meine\s)geräte?|(?<=meinen\s)geräten?)"
)
_ONE: Final = rf"{_NAME}(?:\s+\d{{1,2}}\b)?(?:(?:['\u2019]?s)?[\s-]+{_NAME})?"
"""“iPhone”, “iPhone 17”, “iPhone's Home Screen”."""
_THEN: Final = (
    r"(?=\W*$|\s*[,:;.!?()\u2013\u2014]|\s+-\s|\s+(?:with|that|which|showing|of|from|and|or|so|when|where|what|how"
    r"|please|too|as|now|today|again|also|instead|in|at|by|next|beside|an?|the|my|if|to|for"
    r"|mit|der|die|das|den|dem|was|wie|wo|wenn|und|o[d]er|bitte|auch|jetzt|heute|noch|e[i]n\w*|mein\w*|a[l]s|an|aus|von|vom"
    r"|neben|zeig\w*|anzeig\w*|sehen|haben|stell\w*|leg\w*|setz\w*|mach\w*|bau\w*|pack\w*|hinzu\w*)\b)"
)
"""What may follow: “for my iPhone with …”; in “for my iPhone case shop” the phone only describes something else."""
_ONTO: Final = re.compile(rf"\b(?:on|onto|to|in|auf|aufs|am|an|ans|im|zu|zum)\s+{_MINE}?{_ONE}{_THEN}", re.IGNORECASE)
_FOR: Final = re.compile(rf"\b(?:for|für|fürs)\s+{_MINE}?{_ONE}{_THEN}", re.IGNORECASE)
_ITS_WIDGET: Final = re.compile(rf"\b(?:{_NAME}|native|nati[v]\w*)[\s-]+widgets?\b", re.IGNORECASE)
_WIDGET: Final = re.compile(r"\bwidgets?\b", re.IGNORECASE)
_MAKES: Final = re.compile(
    r"\b(?:make|build|create|draw|mach|mache|bau|baue|erstell|erstelle|bastel|bastle)\b", re.IGNORECASE
)
_PUTS: Final = re.compile(
    r"\b(?:put|add|show|display|place|pin|set|give|move|bring|stick"
    r"|(?:i|we)\s+(?:also\s+)?want(?!\s+to\s+(?!have|see))|(?:would|\w['\u2019]d)\s+(?:also\s+)?(?:like|love)"
    r"|stell\w*|setz\w*|leg|lege|pack\w*|tu|tue|zeig\w*|anzeig\w*|füg\w*|gib|bring\w*|häng\w*|pinn\w*"
    r"|(?:ich|wir)\s+(?:will|wollen|möchten?|hätten?)|(?:möchte|hätte|will)\s+ich)\b",
    re.IGNORECASE,
)
_AND_ONE_MORE: Final = re.compile(
    r"^\W*(?:(?:and|now|also|then|plus|next|please|und|jetzt|nun|dann|auch|außerdem|dazu|bitte)\W+){0,3}"
    r"(?:an?|the|one|another|what|how\s+many|on|onto|for|e[i]n\w*|noch|der|die|das|den|was|wie\s+viele?|auf|aufs"
    r"|für|fürs)\b",
    re.IGNORECASE,
)
"""“And a ring for my iPhone”, “Now on my Lock Screen the number of …”: the word of making is left out."""
_AWAY: Final = re.compile(
    r"\b(?:remove|delete|erase|clear|hide|entfern\w*|lösch\w*|take\b.*\b(?:off|away|from|out)"
    r"|(?:nimm|nehm\w*)\b.*\b(?:weg|runter|herunter|raus|ab|vom|von)|(?:mach\w*|tu)\b.*\b(?:weg|runter|herunter|raus)"
    r"|weg\s+(?:damit|mit))\b",
    re.IGNORECASE | re.DOTALL,
)
_ONLY_NOW: Final = re.compile(
    r"\b(?:once|only\s+(?:now|once|today(?!['\u2019]s)|this\s+time)|just\s+(?:now|once|this\s+once)|one[\s-]time"
    r"|einmal\w*|nur\s+(?:jetzt|heute|dieses\s+mal|diesmal))\b",
    re.IGNORECASE,
)
_ELSEWHERE: Final = (
    r"(?:to|into|in|zu[mr]?|ins?|im)\s+(?:the|an?|my|our|this|that|de[nmr]|die|das|mein\w*|uns[e]r\w*|eine?[nmr]?)\s+"
    rf"(?!{_NAME})\w"
)
"""“… to the note”: it goes to another place, and the phone only says which number is meant."""
_ON_IT: Final = rf"(?:on|onto|to|in|auf|aufs|am|an|ans|im)\s+{_MINE}?{_ONE}{_THEN}(?!\s+{_ELSEWHERE})"
_FOR_IT: Final = rf"(?:for|für|fürs)\s+{_MINE}?{_ONE}{_THEN}"
_AND: Final = r"(?:^\W*(?:(?:and|now|also|then|plus|next|please|und|jetzt|nun|dann|auch|außerdem|dazu|bitte)\W+)"
_A: Final = (
    r"(?:(?:an?|one|another|e[i]n\w*|noch\s+e[i]n\w*)\s+(?:(?!(?:of|about|for|on|über|von|für|auf)\s)[\w-]+\s+){0,2}?)"
)
_WANTS: Final = r"\b(?:want|like|love|need|will|wollen|möchten?|hätten?)(?:\s+(?:also|auch|ich|wir|gern\w*))*\s+"
_WISH: Final = (
    r"(?:\b(?:make|build|create|draw|add|put|give|mache?|baue?|erstelle?|bast[e]?le?|gib)(?:\s+(?:me|us|mir|uns))?\s+"
    rf"|{_WANTS}|{_AND}{{0,3}}))"
)
_KIND: Final = (
    r"[\w-]*(?:counter|countdown|chart|graph|gauge|list|number|count|ring|zähler|d[i]agramm|anzeige|liste|zahl)\b"
)
_ONLY_A_WIDGET: Final = r"(?:[\w-]*(?:counter|countdown|zähler)|(?:progress[\s-]?|fortschritts)?ring)\b"
"""What nobody makes “for my iPhone” but as a widget; a price list or a chart may be for something else."""
_A_FILES_PLACE: Final = re.compile(r"\b(?:mac(?:book)?s?|desktop|schreibtisch)\b", re.IGNORECASE)
_OF_THE_CLOCK: Final = re.compile(r"\b(?:[\w-]*wecker|alarms?|timers?|reminders?|erinnerung\w*)\b", re.IGNORECASE)
_SAYS_WHAT: Final = (
    r"(?:what|how\s+many|was|wie\s+viele?|(?:the|an?|die|das|den|eine?n?)\s+(?:[\w-]+\s+)?"
    r"(?:number|count|list|chart|graph|zahl|liste|d[i]agramm|countdown|counter|zähler|ring))\b"
)
_PLACES_IT: Final = re.compile(
    rf"\b(?:put|add|pin|place|stick|stell\w*|leg|lege|pack\w*|häng\w*|setz\w*|pinn\w*)\b(?P<what>.*?)\b{_ON_IT}",
    re.IGNORECASE | re.DOTALL,
)
_OF_IT: Final = re.compile(
    r"(?<!number\s)(?<!count\s)\b(?:about|from|of|über|aus|von(?!\s+(?:heute|gestern|morgen|diese\w*)))\b",
    re.IGNORECASE,
)
_SURELY: Final = tuple(
    re.compile(form, re.IGNORECASE | re.DOTALL)
    for form in (
        rf"\b(?:show|display|zeig\w*)(?:\s+(?:me|us|mir|uns))?(?:\s+(?:it|this|that|das|es))?\s+{_ON_IT}",
        rf"\b(?:make|move|bring\w*|mach\w*|tu)\s+(?:it|this|that|das|es)\s+{_ON_IT}",
        rf"{_WISH}{_A}(?:native\w*\s+)?widgets?\b(?:.*?\b{_FOR_IT}|\s+{_ON_IT})",
        rf"{_WISH}{_A}{_NAME}[\s-]+widgets?{_THEN}",
        rf"{_WISH}{_A}{_ONLY_A_WIDGET}.*?\b{_FOR_IT}",
        rf"{_WANTS}{_A}{_KIND}\s+{_ON_IT}",
        rf"{_AND}{{1,3}}){_ON_IT}",
        rf"{_AND}{{1,3}}){_SAYS_WHAT}.*,\s*{_ON_IT}\W*$",
    )
)
"""What can mean nothing but the wish to have it there: “show me on my iPhone”, “a widget for my iPhone”, “and a ring
for my iPhone”. “The photos on my iPhone” or “a list of apps on my iPhone” may only speak of what is there already."""
_TO_ANOTHER: Final = re.compile(rf"^(?!.*\bcountdown\b).*\b{_ELSEWHERE}", re.IGNORECASE | re.DOTALL)
"""“Add to the calendar: … on my phone”; “a countdown to my trip” goes nowhere."""
_A_WIDGET: Final = re.compile(rf"(?<![\w-]){_ONLY_A_WIDGET}", re.IGNORECASE)
_NEEDS: Final = re.compile(r"\b(?:(?:i|we)\s+(?:also\s+)?need|(?:ich|wir)\s+brauchen?|brauche\s+ich)\b", re.IGNORECASE)
_COLOUR: Final = re.compile(
    r"\b(?:colou?r\w*|farb\w*|färb\w*|red|green|blue|yellow|orange|rot\w*|grün\w*|blau\w*|gelb\w*)\b", re.IGNORECASE
)
_A_NUMBER: Final = re.compile(
    r"\b(?:numbers?|values?|figures?|zahl\w*|wert\w*|widgets?)\b"
    r"|\b(?:below|under|above|over|u[n]ter|über)\b.{0,20}?\d",
    re.IGNORECASE,
)
_ABOUT: Final = re.compile(r"\b(?:about|on|of|über|von|zum|zu)\s+(?:\w+\s+){0,2}?$", re.IGNORECASE)
_CHANGED: Final = (
    r"\b(?:make|change|turn|call|rename|colou?r|paint|enlarge|give|mache?|änder\w*|nenne?|benenn\w*|färb\w*|gib"
    r"|vergrößer\w*)\s+"
)
_CALLED: Final = r"\b(?:call|rename|nenne?|benenn\w*)\s+"
_AFTER_ITS_NAME: Final = (
    r"(?=[”\"“]?\s*(?:$|[,;:.!?\u2013\u2014]|[“\"„]|(?:widgets?|to|in|into|zu|auf|um|bigger|larger|smaller|wider|small|medium"
    r"|large|größer|kleiner|breiter|klein|mittel|groß|red|green|blue|yellow|orange|rot|grün|blau|gelb)\b))"
)
"""“Make Water bigger” and “Call Water “Lake””; “Change the water filter date” speaks of something else."""
_SHORT: Final = 3
_A_DAY: Final = re.compile(r"(?<=\b\d)\.(?=\s+\w)|(?<=\b\d\d)\.(?=\s+\w)")
"""“am 1. März”: this full stop ends no sentence."""


def _own(message: str) -> Iterator[str]:
    """The sentences that can be a wish of the person's own."""
    return (each for each in clauses(_A_DAY.sub("", message)) if not OTHERS.search(each))


def _puts_it_there(said: str) -> bool:
    if _AWAY.search(said):
        return False
    makes, more = _MAKES.search(said), _AND_ONE_MORE.search(said)
    puts = makes or more or _PUTS.search(said)
    if _ITS_WIDGET.search(said) or _ONTO.search(said):
        return puts is not None
    needs = (puts or _NEEDS.search(said)) and (_WIDGET.search(said) or _A_WIDGET.search(said))
    return _FOR.search(said) is not None and bool(makes or more or needs)


def _surely_puts_it_there(said: str) -> bool:
    if not _puts_it_there(said) or _OF_THE_CLOCK.search(said):
        return False
    if _A_FILES_PLACE.search(said) and not _WIDGET.search(said):
        return False
    placed = _PLACES_IT.search(said)
    there = placed is not None and not _OF_IT.search(placed["what"]) and not _TO_ANOTHER.search(placed["what"])
    return there or any(form.search(said) for form in _SURELY)


def names_their_device(message: str, *, marked: bool = False) -> bool:
    """Whether the person asks for something to stand on their own devices.

    `marked`: a stranger's words are in the turn. Then only what can mean nothing else counts; the rest is one press.
    """
    return any((_surely_puts_it_there if marked else _puts_it_there)(each) for each in _own(message))


def wants_it_there(message: str, *, marked: bool = False) -> bool:
    """Whether they want it there for good, and not only for now."""
    return not _ONLY_NOW.search(QUOTED.sub(" ", message)) and names_their_device(message, marked=marked)


def asks_for_a_look(message: str, title: str, *, colours: bool = False) -> bool:
    """Whether they ask for another look of this widget: they say “widget”, or change what its title names.

    `colours`: nothing but its colours would be another one; then “make the number red below 2” is enough.
    """
    named = " ".join(title.split())
    title = rf"{_MINE}?[“\"„]?{re.escape(named)}(?!\w)"
    changed = rf"{_CHANGED}{title}{_AFTER_ITS_NAME}|{_CALLED}{title}\s+(?-i:[A-ZÄÖÜ])"
    its_title = re.compile(changed, re.IGNORECASE) if len(named) >= _SHORT else None
    for each in _own(message):
        if colours and _COLOUR.search(each) and _A_NUMBER.search(each):
            return True
        widget = _WIDGET.search(each)
        if CHANGES.search(each) and widget is not None and not _ABOUT.search(each[: widget.start()]):
            return True
        if its_title is not None and its_title.search(each):
            return True
    return False


__all__ = ["asks_for_a_look", "names_their_device", "wants_it_there"]
