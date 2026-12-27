"""Small answers about a text by rule: what a Heinzel's Mac says where no model is (ADR 0235).

They are plain on purpose: the first words that say something, the words that come up most, a handful of words for a
good or a bad mood. German and English; another language gets what still holds without knowing its words.
"""

# ruff: noqa: RUF001, SIM905 - typographic signs are what a text has; a line of words is easier to add to than a list

import re
from collections import Counter
from collections.abc import Sequence
from typing import Final

HEADING_WORDS: Final = 5
TOPICS: Final = 3
_LETTERS: Final = 60
"""The longest word of a heading: a longer one is an address or a key, not a word."""

_DE: Final = frozenset(
    (
        "aber alle als also am an auch auf aus bei bin bis bist bitte da dann das dass dein deine dem den der des "
        "dich die dies diese dieser dir doch dort du durch ein eine einem einen einer eines er es etwas euch für gibt "
        "hab habe haben hallo hat hatte hätte hier ich ihm ihn ihr im in ist ja jetzt kann kannst kein keine könnte "
        "könntest mach machen mal man mehr mein meine mich mir mit muss nach nein nicht noch nur ob oder schon sehr "
        "sein sie sind so soll sollte über um und uns unser unter vom von vor war warum was wenn wer werden wie "
        "wieder will wir wird wo würde zu zum zur danke gern guten morgen moin"
    ).split()
)
_EN: Final = frozenset(
    (
        "a about all am an and any are as at be been but by can could did do does for from get give go had has have "
        "hello her here hey hi him his how i if in into is it its just let like make me more my no not now of off on "
        "one or our out please put she should so some tell than thank thanks that the their them then there these "
        "they this to too up us was we were what when where which who why will with would yes you your"
    ).split()
)
_GREETING: Final = frozenset(
    (
        "hallo hi hey hello moin guten morgen tag abend good morning evening bitte please danke thanks und and so "
        "also ok okay ja yes nein no mal"
    ).split()
)
_LOOSE_END: Final = frozenset(
    (
        "der die das den dem des ein eine einen einem einer the a an und oder and or für for mit with von of in im to "
        "zu zum zur auf on about über durch from nach bis vs between my your mein meine dein deine is are ist sind"
    ).split()
)
_GOOD: Final = frozenset(
    (
        "danke super toll gut schön prima perfekt freue freut froh glücklich liebe klasse wunderbar großartig "
        "gelungen geschafft spitze herrlich thanks great good nice perfect happy glad love wonderful awesome "
        "excellent lovely brilliant fantastic works won"
    ).split()
)
_BAD: Final = frozenset(
    (
        "schlecht ärger ärgerlich nervt wütend traurig leider falsch kaputt schlimm schade angst müde stress "
        "enttäuscht furchtbar schrecklich mist fehler verloren krank bad angry sad wrong broken annoying hate "
        "terrible awful sorry afraid tired worried disappointed failed error lost sick unfortunately ugly"
    ).split()
)
_NOT: Final = frozenset({"nicht", "kein", "keine", "nie", "not", "no", "never", "isn't", "don't", "wasn't", "didn't"})
_FENCE: Final = re.compile(r"```.*?(?:```|\Z)", re.DOTALL)
_LINK: Final = re.compile(r"\b(?:https?://|www\.)\S+|\S+@\S+\.\S+")
_WORD: Final = re.compile(r"[^\W_][\w'’.\-]*[^\W_]|[^\W_]")
_SPEAKER: Final = re.compile(r"^[^\W\d_][\w .\-]{0,30}:\s+(?=\S)", re.MULTILINE)
"""Who speaks, at the beginning of a line of a talk: "Nele: ..."."""
_SENTENCE: Final = re.compile(r"(?<=[.!?…])(?<!\d\.)\s+|\n+")


def words_in(text: str) -> list[str]:
    """The words of a text, without links, addresses and code blocks."""
    plain = _LINK.sub(" ", _FENCE.sub(" ", text))
    return [word for word in _WORD.findall(plain) if len(word) <= _LETTERS]


def said_in(text: str) -> str:
    """A talk without the names before what was said; a single line keeps its first word, which may be the matter."""
    return _SPEAKER.sub("", text) if len(_SPEAKER.findall(text)) > 1 else text


def language_of(text: str) -> str:
    """`de` or `en` by the small words in it; empty when neither is clear."""
    low = [word.lower() for word in words_in(text[:4_000])]
    german = sum(word in _DE for word in low) + sum(any(letter in word for letter in "äöüß") for word in low)
    english = sum(word in _EN for word in low)
    if german == english:
        return ""
    return "de" if german > english else "en"


def trimmed(words: Sequence[str], most: int = HEADING_WORDS) -> str:
    """At most `most` of these words as a heading: no loose end such as "the" or "und", a capital first."""
    kept = list(words[:most])
    cut = len(words) > most
    while cut and len(kept) > 1 and kept[-1].lower() in _LOOSE_END:
        kept.pop()
    line = " ".join(kept).strip(" .,:;!?-–—\"'“”„‘’*#`")
    return line[:1].upper() + line[1:]


def heading(text: str) -> str:
    """The first words of the text that say something; of code alone, its first words."""
    for line in _SENTENCE.split(_FENCE.sub("\n", said_in(text))):
        found = words_in(line)
        while found and found[0].lower() in _GREETING:
            found.pop(0)
        if found:
            return trimmed(found)
    return trimmed(words_in(text) or _WORD.findall(text.replace("`", " "))[:HEADING_WORDS])


def _telling(text: str) -> list[str]:
    """The words that are about something: no small words, no numbers."""
    return [
        word
        for word in words_in(said_in(text))
        if len(word) >= _TELLS and word.lower() not in _DE and word.lower() not in _EN and not word[0].isdigit()
    ]


def topics(text: str) -> tuple[str, ...]:
    """The words that come up most, those with a capital before others: in German these are the things."""
    found = _telling(text)
    count = Counter(word.lower() for word in found)
    written: dict[str, str] = {}
    for word in found:
        if word.lower() not in written or word[0].isupper():
            written[word.lower()] = word
    first = {word: place for place, word in reversed(list(enumerate(word.lower() for word in found)))}
    order = sorted(count, key=lambda word: (-count[word] - written[word][0].isupper(), first[word]))
    return tuple(written[word] for word in order[:TOPICS])


def _stems(text: str) -> set[str]:
    return {word.lower()[:6] for word in _telling(text)}


_TELLS: Final = 3
"""A shorter word says little about the matter."""
_ENOUGH: Final = 0.4
"""Of the words of two texts about the same thing seldom more are the same (40 made-up sections, ADR 0235)."""


def same_topic(one: str, two: str) -> float:
    """How many of the telling words of the shorter text are in the other one too; two in five are enough for 1."""
    a, b = _stems(one), _stems(two)
    return min(1.0, len(a & b) / min(len(a), len(b)) / _ENOUGH) if a and b else 0.0


def mood_of(text: str) -> float:
    """The words for a good mood against those for a bad one, each turned round by a "not" just before it."""
    low = [word.lower().replace("’", "'") for word in words_in(text)]
    score = found = 0
    for place, word in enumerate(low):
        value = (word in _GOOD) - (word in _BAD)
        if value:
            found += 1
            score += -value if _NOT & set(low[max(0, place - 2) : place]) else value
    return score / (found + 1) if found else 0.0


def fits(tags: Sequence[str], text: str) -> tuple[str, ...]:
    """The tags whose words are in the text, those named most first."""
    low = [word.lower() for word in words_in(text)]
    count: dict[str, int] = {}
    for tag in tags:
        parts = [part.lower() for part in re.split(r"[-_/\s#]+", tag) if part]
        if parts and (named := min(sum(word.startswith(part) for word in low) for part in parts)):
            count[tag] = named
    return tuple(sorted(count, key=lambda tag: -count[tag]))


def short(text: str, words: int) -> str:
    """The first sentences that fit; of one that is longer, its beginning."""
    kept: list[str] = []
    for sentence in _SENTENCE.split(_FENCE.sub("\n", text).strip()):
        said = sentence.split()
        if len(kept) + len(said) > words:
            break
        kept += said
    if kept:
        return " ".join(kept)
    start = text.split()[:words]
    return " ".join([*start[:-1], start[-1] + "…"]) if start and len(text.split()) > words else " ".join(start)


__all__ = [
    "HEADING_WORDS",
    "TOPICS",
    "fits",
    "heading",
    "language_of",
    "mood_of",
    "said_in",
    "same_topic",
    "short",
    "topics",
    "trimmed",
    "words_in",
]
