"""What the person's own message says about skills, read from fixed words, English and German (ADR 0237).

A mail that somebody puts into the chat is none of their words, nor are quotes, code and links. Whether something shall
hold hz reads here, without the AI: what the model says about it never counts. What they want of a skill is read in
`_skill_wish`.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._alert_word",
    "heinzel.modules.heinzel._asked_for",
]

import re
from typing import Final

from heinzel.modules.heinzel._alert_word import (
    _LINK,  # pyright: ignore[reportPrivateUsage] - one rule for what a person's own words are
    _OTHERS,  # pyright: ignore[reportPrivateUsage] - as above
    _PASSED_ON,  # pyright: ignore[reportPrivateUsage] - as above
    _QUOTED,  # pyright: ignore[reportPrivateUsage] - as above
)
from heinzel.modules.heinzel._asked_for import (
    _ASKS,  # pyright: ignore[reportPrivateUsage] - one rule for a wish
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
_HEADS: Final = tuple(
    re.compile(rf"^[^\w\n]*({words})[*_ \t]*:", re.IGNORECASE | re.MULTILINE)
    for words in (
        "from|von|sent|gesendet|date|datum|to|an|cc|kopie|subject|betreff|reply-to|antwort\\s+an",
        "de|envoyé|date|à|cc|ob[j]et|répondre\\s+à",  # “ob[j]et” is French, written so for the spelling check
        "de|enviado(?:\\s+el)?|fecha|para|cc|asunto",
        "de|enviad[oa](?:\\s+em)?|data|para|cc|assunto",
        "da|inviato|a|cc|oggetto",
        "van|verzonden|datum|aan|cc|onderwerp",
    )
)
"""One line of the head as Outlook and Apple Mail write it: English and German, French, Spanish, Portuguese, Italian and
Dutch."""
_WRITER: Final = frozenset({"from", "von"})
_TOGETHER: Final = 4
"""Two such lines with no more lines between them are a head, whichever comes first."""
_ADDRESS: Final = r"<\s*(?:mailto:)?[^<>\s@]+@[^<>\s]+>"
_ONLY_WHO: Final = re.compile(
    r"^[^\w\n<]*(?:(?!(?:to|an(?!\s+der\b)|for|für|is|ist|please|bitte|send|schick\w*|write|schreib\w*|mail|ask|frag\w*"
    rf"|use|nimm|it|es)\b)[^\s<>:]{{1,60}}[ \t\u00a0]+){{0,6}}[^\s<>:]{{0,60}}{_ADDRESS}(?P<more>[^\n]{{0,80}})$",
    re.IGNORECASE | re.MULTILINE,
)
"""“Ada Example <ada@example.com>”, and maybe when: so begins a mail that is copied out of an open one."""
_WHEN: Final = re.compile(
    r"^\W*(?:\d|(?:mon|tue|wed|thu|fri|sat|sun|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|mär|mrz|mai|okt|dez)[a-z]{0,6}"
    r"\b|(?:mo|di|mi|do|fr|sa|so|die|mit|don|sam|son)[a-z]{0,8}(?:\.|,|\s+\d)|(?:today|yesterday|heute|gestern|at|on|um|am|vor|le"
    r"|lun|mar|mer|jeu|ven|sam|dim|hier)\b)[^\n]{0,80}$",
    re.IGNORECASE,
)
"""A line that begins with a day or a time."""
_FEW: Final = 7
_TO_ME: Final = re.compile(
    r"^[^\w\n]*(?:to|an|à|a|para|aan):?[ \t\u00a0]+(?:[^\n.!?]{1,80},[ \t]*)?(?:me|mich|moi|mí|mim|mij)\b"
    r"(?:,[^\n.!?]{0,80})?[^\w\n.!?]*$",
    re.IGNORECASE,
)
"""“to me”, “an mich”, “to Ada, me”: a line of its own below the name of who wrote."""
_TO_SOMEBODY: Final = re.compile(
    r"^[^\w\n]*(?:to|an|à|a|para|aan)(?:(?:[*_ \t]*:)|(?:(?:[ \t\u00a0]+[^\s.!?:]{1,40}){1,4}[ \t]*$))", re.IGNORECASE
)
"""“To: Ada”, “to Ada Example”: only below a day or a time."""
_ENDS: Final = (".", "!", "?", ":", ",")
_LONG_NAME: Final = 80


def _is_when(line: str) -> bool:
    """Whether a line is a day or a time and little else."""
    return (
        _WHEN.search(line) is not None
        and re.search(r"\d|day|heute|gestern", line, re.IGNORECASE) is not None
        and len(re.findall(r"[^\W\d_]+", line)) <= _FEW
    )


def _copied(message: str) -> int | None:
    """Where a mail begins that was copied out of an open one: who wrote, when, and “to me”."""
    places = [
        who.start()
        for who in _ONLY_WHO.finditer(message)
        if re.search(r"\w", who["more"]) is None
        or _is_when(who["more"])
        or re.search(r"\b(?:to\s+me|an\s+mich|unsubscribe|abmelden|abbestellen)\b", who["more"], re.IGNORECASE)
    ][:1]
    above = list[tuple[int, str]]()  # the lines with words before this one, each with its place
    at = 0
    for line in message.split("\n"):
        if _TO_ME.search(line) or (_TO_SOMEBODY.search(line) and any(_is_when(each) for _, each in above[-2:])):
            places.append(_from_the_name(above[-3:], at))
            break
        if line.strip():
            above.append((at, line.strip()))
        at += len(line) + 1
    return min(places, default=None)


def _from_the_name(above: list[tuple[int, str]], at: int) -> int:
    """Up from the line that says to whom, over the time, to the name of who wrote."""
    for place, line in reversed(above):
        if _is_when(line):
            at = place
        elif len(line) <= _LONG_NAME and not line.endswith(_ENDS):
            return place
        else:
            break
    return at


def _tidy(message: str) -> str:
    """The message with single spaces and single empty lines, so that no pattern meets a long run of them."""
    lines = [" ".join(line.split()) for line in message.splitlines()]
    return "\n".join(line for at, line in enumerate(lines) if line or (at and lines[at - 1]))


def _cut(message: str) -> str:
    """The message up to where a mail begins that was put into it."""
    message = _tidy(message)
    places = [found.start() for form in (_PASSED_ON, _MAIL_BELOW) if (found := form.search(message)) is not None]
    if (copied := _copied(message)) is not None:
        places.append(copied)
    for form in _HEADS:
        heads = list(form.finditer(message))
        for at, head in enumerate(heads):
            after = heads[at + 1] if at + 1 < len(heads) else None
            near = after is not None and message.count("\n", head.start(1), after.start(1)) <= _TOGETHER
            other = after is not None and after[1].casefold() != head[1].casefold()
            if head[1].casefold() in _WRITER or (near and other):
                places.append(head.start())
                break
    return message[: min(places)] if places else message


def with_their_links(message: str) -> str:
    """What the person wrote in a message themselves, with the links and addresses that stand in it."""
    return _QUOTED.sub(" ", _cut(message))


def only_theirs(message: str) -> str:
    """A message without what stands in quotes, in code or in a link, and without a mail that was put into it."""
    return _QUOTED.sub(" ", _LINK.sub(" ", _cut(message)))


# What may be pasted ---------------------------------------------------------------------------------------------------

_LONG: Final = 1_000
_RULED: Final = re.compile(r"-{3}|_{3}|<")
"""“-----Original Message-----”, “<ada@example.com>”."""
_COLON: Final = re.compile(r"(?<!\d)[:\uff1a]|[:\uff1a](?!\d)")
"""One that is no part of a time."""


def may_be_pasted(message: str) -> bool:
    """Whether a part of the message may come from elsewhere, whichever program or language it is from.

    The person's own words for sure are only those of a short message in one line. A colon may stand in it once, in its
    first sentence, with no number before it and nobody who said something: “from now on like this: ...”.
    """
    message = _LINK.sub(" ", message.strip())
    if len(message) > _LONG or len(message.splitlines()) > 1 or _RULED.search(message):
        return True
    before, *after = _COLON.split(message)
    return len(after) > 1 or (bool(after) and (re.search(r"[\d.!?;]", before) or _OTHERS.search(before)) is not None)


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
"""A link, an address of a mail or of a machine, with whichever ending; a file's name is none.

So a bare site whose ending is also a file's, like garden.zip or garden.md, is seen only with https:// before it or a /
after it."""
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


__all__ = ["holds", "is_among", "may_be_pasted", "only_theirs", "places", "with_their_links"]
