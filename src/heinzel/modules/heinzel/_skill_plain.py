"""The few messages that ask for a skill or take back a no at once, each as a whole, English and German (ADR 0237).

hz does not look for a wish in a longer message: somebody can limit it there, take it back, quote it or give it to
somebody else, in more words than a list can hold. So the whole message has to be one of these forms, and beside it
stand only a greeting, the Heinzel's own name, a please and a thanks. Every word here is a fixed one, but for that name
and the name of the skill. What else a message says is for `_skill_wish`.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
import unicodedata
from typing import Final

_MOST: Final = 160
"""A message with more letters is none of these; it is looked at no further."""
_NOBODY: Final = "(?!)"
_POLITE: Final = re.compile(r",? ?\b(?:please|bitte)\b,?")
_HELLO: Final = r"(?:hi|hello|hey|good (?:morning|afternoon|evening)|hallo|moin|servus|guten (?:morgen|tag|abend))"
_THANKS: Final = r"(?:thanks|thank you|many thanks|danke|danke dir|vielen dank)"

# A skill of this ------------------------------------------------------------------------------------------------------

_THIS: Final = r"(?:this|that|it)"
_A: Final = r"(?:a|a new)"
_DAS: Final = r"(?:das|dies|es)"
_EINEN: Final = r"(?:einen|einen neuen)"
_DARAUS: Final = r"(?:daraus|hieraus|davon|dafür)"
_AS_ONE: Final = rf"als (?:{_EINEN} |neuen )?skill"
_WE_DID: Final = r"(?:wir das gemacht haben|ich das gemacht habe|du das gemacht hast)"
_MAKE: Final = (
    rf"(?:make|create|write|build) {_A} skill(?: (?:of|out of|from|for|about) {_THIS})?"
    rf"|make {_THIS} (?:into )?{_A} skill"
    rf"|turn {_THIS} into {_A} skill"
    rf"|(?:save|keep|store|remember|learn) {_THIS} as {_A} skill"
    rf"|write {_THIS} down as {_A} skill"
)
_ASKED: Final = (
    rf"(?:{_MAKE}"
    rf"|(?:remember|write down) (?:how|the way) (?:we|i|you) did {_THIS}(?: as {_A} skill)?"
    r"|(?:change|update|fix|adjust|correct|shorten) (?:the|this|that) skill"
    rf"|add {_THIS} to (?:the|this|that) skill"
    r"|make (?:the|this|that) skill (?:shorter|longer|simpler|clearer)"
    rf"|i(?: would|'d) like {_A} skill (?:for|of) {_THIS}"
    rf"|(?:mach|erstell|schreib|bau)e? (?:mir )?(?:{_DARAUS} {_EINEN} skill|{_EINEN} skill(?: {_DARAUS})?)"
    rf"|lege? (?:mir )?(?:{_DARAUS} {_EINEN} skill|{_EINEN} skill(?: {_DARAUS})?) an"
    rf"|(?:speicher|merk|ler[n])e? (?:dir )?{_DAS} {_AS_ONE}"  # “ler[n]” is German, written so for the spelling check
    rf"|schreibe? (?:dir )?{_DAS} {_AS_ONE} auf|halte? {_DAS} {_AS_ONE} fest"
    rf"|(?:merke? dir|schreibe? (?:dir )?auf),? wie {_WE_DID}(?:,? {_AS_ONE})?"
    r"|(?:änder|aktualisier|korrigier|verbesser|kürz|überarbeit)e? (?:den|diesen) skill"
    rf"|passe? (?:den|diesen) skill an|nimm {_DAS} in (?:den|diesen) skill auf"
    r"|mache? (?:den|diesen) skill (?:kürzer|länger|einfacher|klarer)"
    rf"|ich hätte gerne? (?:{_EINEN} skill {_DARAUS}|{_DARAUS} {_EINEN} skill))"
)
_CAN_YOU: Final = (
    rf"(?:(?:can|could) you (?:{_MAKE})"
    rf"|(?:kannst|könntest) du (?:mir )?(?:{_DARAUS} {_EINEN} skill|{_EINEN} skill(?: {_DARAUS})?)"
    r" (?:machen|erstellen|schreiben|anlegen|bauen)"
    rf"|(?:kannst|könntest) du (?:dir )?{_DAS} {_AS_ONE} (?:speichern|merken|lernen|aufschreiben|festhalten))"
)
"""The only questions that are a wish. “Can you change the skill?” may ask whether it is able to."""

# Skills by themselves again -------------------------------------------------------------------------------------------

_ALONE: Final = r"(?:yourself|by yourself|on your own)"
_ALLEIN: Final = r"(?:selbst|von selbst|von allein|von dir aus)"
_MACHEN: Final = r"(?:machen|schreiben|anlegen|erstellen)"
_AGAIN: Final = (
    rf"(?:you (?:may|can) (?:make|write|create) (?:new )?skills (?:{_ALONE} )?again"
    rf"|you may (?:make|write|create) (?:new )?skills {_ALONE}"
    rf"|make skills {_ALONE} again|skills may come by themselves again"
    rf"|du (?:darfst|kannst) wieder (?:{_ALLEIN} )?(?:neue )?skills {_MACHEN}"
    rf"|du darfst {_ALLEIN} (?:neue )?skills {_MACHEN}"
    rf"|mache? wieder {_ALLEIN} skills|skills dürfen wieder von selbst entstehen)"
)


def _tidy(text: str) -> str:
    """In small letters, with one space between two words."""
    return " ".join(unicodedata.normalize("NFC", text).casefold().replace("\u2019", "'").split())


def _is(message: str, form: str, called: str, ends: str = ".!") -> bool:
    """Whether the whole message is this form, but for a greeting, the Heinzel's name, a please and a thanks."""
    if len(message) > _MOST:
        return False
    text = " ".join(_POLITE.sub("", _tidy(message)).split())
    its = re.escape(_tidy(called)) if called.strip() else _NOBODY
    whole = (
        rf"(?:{_HELLO}(?: {its})?[,.!]? |{its},? )?(?:{_THANKS}(?:,? {its})?[,.!] )?"
        rf"{form}(?:,? {its})?(?:[,{ends}]? {_THANKS}(?:,? {its})?[.!]?|[{ends}])?"
    )
    return re.fullmatch(whole, text) is not None


def asks_plainly(message: str, called: str = "") -> bool:
    """Whether the whole message asks to make or change a skill; `called`: what the Heinzel is called."""
    return _is(message, _ASKED, called) or _is(message, _CAN_YOU, called, "?.!")


def allows_again(message: str, called: str = "") -> bool:
    """Whether the whole message says that skills may come by themselves again, after they said never."""
    return _is(message, _AGAIN, called)


def wants_it_used(message: str, name: str, called: str = "") -> bool:
    """Whether the whole message says that this skill shall be used again, after they switched it off for a Heinzel.

    They call it “the skill”, “it”, or by its whole name.
    """
    its = rf"(?:(?:{re.escape(_tidy(name))}|{re.escape(_tidy(name.replace('-', ' ')))}) )?skill"
    the, den = rf"(?:the|this|that) {its}", rf"(?:den|diesen) {its}"
    form = (
        rf"(?:(?:you (?:may|can) )?use (?:it|{the}) again"
        rf"|(?:switch|turn) (?:it|{the}) (?:back on|on again)(?: for you)?"
        rf"|(?:switch|turn) (?:{the} on|on {the})(?: for you)?"
        rf"|(?:nutz|benutz|verwend)e? (?:ihn|{den}) wieder|nimm (?:ihn|{den}) wieder"
        rf"|du (?:darfst|kannst) (?:ihn|{den}) wieder (?:nutzen|benutzen|verwenden|nehmen)"
        rf"|schalte? (?:ihn|{den}) wieder (?:ein|an)|schalte? {den} (?:ein|an))"
    )
    return _is(message, form, called)


__all__ = ["allows_again", "asks_plainly", "wants_it_used"]
