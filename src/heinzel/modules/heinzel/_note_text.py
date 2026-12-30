"""The text of a note: its title, its links and the words a search goes by; pure functions (ADR 0218).

A title is the name of the file, so it has no sign that a file name can't hold. A link is an ordinary Markdown link with
the way from one file to the other, `[my sister](Nele.md)`: the Open Knowledge Format wants it so, and every editor
follows it. Whoever writes `[[Nele]]` or `[[Nele|my sister]]` is understood, and it is kept as such a link.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._note_file_links",
    "heinzel.modules.heinzel._note_models",
]

import re
import unicodedata
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from posixpath import join, normpath, relpath
from typing import Final, cast
from urllib.parse import quote, unquote

from heinzel import HeinzelError, clean_text
from heinzel.modules.heinzel._note_file_links import is_typed_file, is_way_to_file
from heinzel.modules.heinzel._note_models import MAX_TAGS, MAX_TITLE
from heinzel.spec._unseen import without_unseen

INSIDE: Final = 5
"""From so many letters on a word that no note has is looked for inside others: “allergie” in “Nussallergie”."""
_NOT_IN_A_NAME: Final = re.compile(r"[\\/:*?\"<>|#^\[\]\x00-\x1f]+")
_LINK: Final = re.compile(
    r"(?P<code>```.*?(?:```|\Z)|`[^`\n]*`)"
    r"|(?P<embed>!?)\[\[(?P<title>[^\[\]\n|#^]*)(?P<part>[#^][^\[\]\n|]*)?(?P<words>\|[^\[\]\n]*)?\]\]"
    r"|(?<!!)\[(?P<said>[^\[\]\n]{1,300})\]\((?:(?P<path>[^()<>\s:#]{1,600}\.md)|<(?P<blanks>[^<>\n:#]{1,600}\.md))"
    r"(?P<place>#[^()<>\n]*)?>?\)",
    re.DOTALL,
)
_ELSEWHERE: Final = re.compile(r"!?\[([^\[\]\n]*)\]\([^()\n]*\)")
_IN_SIGNS: Final = re.compile(r"[\s()<>%\\]")
_FILE_ENDING: Final = re.compile(r"\.(?!md$)[a-z0-9]{2,5}$", re.IGNORECASE)
"""An embedded picture or PDF is no note."""
_TAG: Final = re.compile(r"[^\W_]+(?:[-/][^\W_]+)*")
_WORD: Final = re.compile(r"[^\W_]+")
_MARKDOWN: Final = re.compile(
    r"^\s{0,3}(?:#{1,6}\s+|>\s?|[-*+]\s+(?:\[[ xX]\]\s+)?|\d+[.)]\s+)"
    r"|[*`~]{1,3}|(?<!\w)_{1,3}|_{1,3}(?!\w)",
    re.MULTILINE,
)
_BLANKS: Final = re.compile(r"\s+")
_LONG: Final = 5
"""From so many letters on a word is looked for by its beginning, so “visits” finds “visit” and “visited”."""
_LEAST: Final = 4
_ENDINGS: Final = "ungen innen isch ing est ten ern ies ung ed en er es em st te ly ic ie ia y e n s t".split()  # noqa: SIM905 - English and German, the longest first
_SMALL: Final = frozenset(
    """
    a about after all also am an and any anything are as at be been before but by can could did do does done for
    from get give go going had has have he her here him his how i if in into is it its just know let like make me
    more most must my no not now of off on one only or our out over please say she should so some something such
    tell than that the their them then there these they thing things this those to too up us very was we were what
    when where which who whom whose why will with would yes you your remember forget note notes write aber alle
    allem allen aller alles als am an auch auf aus bei beim bin bis bist bitte da damit dann das dass dein deine
    dem den denn der des dich die dies diese diesem diesen dieser dieses dir doch du durch ein eine einem einen
    einer eines er es etwas euch euer für gegen gib hab habe haben hast hat hatte hier ich ihm ihn ihnen ihr ihre
    im in ist ja jede jeden jeder jetzt kann kannst kein keine können mach man mehr mein meine meinem meinen
    meiner mich mir mit muss nach nicht noch nun nur ob oder ohne sag sagen schon sein seine sich sie sind so soll
    sollte sowie über um und uns unser unter vom von vor war warum was weil wem wen wenn wer werden wie wieder
    will wir wird wo worauf wurde zu zum zur merk merke merken notier notiere notiz notizen vergiss weiß weißt
    """.split()  # noqa: SIM905 - a list of its own words is easier to read so
)
"""Words that say nothing about what a question is about, in the two languages hz speaks itself."""
_KIN: Final = frozenset(
    """
    sister brother mother mum mom father dad daughter son wife husband friend aunt uncle cousin colleague boss dog
    cat schwester bruder mutter mama vater papa tochter sohn frau mann freund freundin tante onkel kollege
    kollegin chef chefin hund katze
    """.split()  # noqa: SIM905 - a list of its own words is easier to read so
)
"""Words that say who somebody is: “my sister Nele” and “Nele” are one."""
_MONTHS: Final = (
    "january januar", "february februar", "march märz", "april", "may mai", "june juni", "july juli", "august",
    "september", "october oktober", "november", "december dezember",
)  # fmt: skip
_DATE: Final = re.compile(r"\b(?:\d{4}-(\d{2})-\d{2}|\d{1,2}\.\s?(\d{1,2})\.(?:\s?\d{2,4})?)(?!\d)")
_AROUND: Final = 160


@dataclass(frozen=True, slots=True)
class Link:
    """One link in a text."""

    title: str
    """The title it names, as it stands there."""
    folder: str
    """The folder it names, seen from the folder of all notes; empty when it names none."""
    way: bool
    """Whether it is a Markdown link, which names a file; `[[Title]]` names a title."""
    start: int
    end: int


# Titles ---------------------------------------------------------------------------------------------------------------


def title_of(words: str) -> str:
    """A title as a file can be called: one line, without the signs a link or a file name can't hold.

    Raises:
        HeinzelError: If nothing is left of it, or it is too long.
    """
    said = unicodedata.normalize("NFC", str(without_unseen(words)))
    title = _BLANKS.sub(" ", _NOT_IN_A_NAME.sub(" ", said)).strip(" .")
    if title.lower().endswith(".md"):
        title = title[:-3].strip(" .")
    if not title:
        msg = "A note needs a title: what or whom it is about, such as a name"
        raise HeinzelError(msg)
    if len(title) > MAX_TITLE or len(title.encode()) > 2 * MAX_TITLE:
        msg = f"A title has {MAX_TITLE} characters at most; put the rest into the text"
        raise HeinzelError(msg)
    return title


def key_of(title: str) -> str:
    """What two titles have in common that mean the same note: neither case nor accents of composition count."""
    said = _BLANKS.sub(" ", _NOT_IN_A_NAME.sub(" ", unicodedata.normalize("NFC", title))).strip(" .")
    return unicodedata.normalize("NFC", said.casefold())


def same_thing(one: str, other: str) -> bool:
    """Whether two titles are likely the same thing: “My sister Nele” and “Nele”, not “Nele's visit”."""
    first, second = (
        {root_of(word) for word in words_of(title)} - {root_of(kin) for kin in _KIN} for title in (one, other)
    )
    return bool(first) and first == second


# Links ----------------------------------------------------------------------------------------------------------------


def _found(text: str, here: str) -> Iterator[tuple[re.Match[str], Link]]:
    for match in _LINK.finditer(text):
        if match["code"] is not None:
            continue
        way = match["path"] or match["blanks"]
        if is_way_to_file(way, here) if way else is_typed_file(match["title"]):
            continue  # a file, and no note (ADR 0266)
        raw = match["title"] if way is None else unquote(way)
        folder, _, title = raw.strip().replace("\\", "/").rpartition("/")
        title = title.removesuffix(".md").strip()
        if way is not None:
            folder = normpath(join("/", here, folder) if not way.startswith("/") else f"/{folder}")
        if title and not (match["embed"] and _FILE_ENDING.search(title)):
            yield match, Link(title, folder.strip("/"), way is not None, match.start(), match.end())


def links_in(text: str, here: str = "") -> list[Link]:
    """The links to notes of a text in the folder `here`, in their order; those in code are none."""
    return [link for _, link in _found(text, here)]


def way_to(path: str, here: str) -> str:
    """The way to a file from the folder `here`, as a link has it: only what would end the link is written in signs."""
    return _IN_SIGNS.sub(lambda sign: quote(sign[0], safe=""), relpath(f"/{path}", f"/{here}"))


def with_ways(text: str, here: str, lead: Callable[[Link], str | None], there: str | None = None) -> str:
    """The text with each link to a note as a Markdown link; `lead` gives the path of the file a link leads to.

    With None from `lead` only the words of the link stay. `there`: the folder the text goes to, if it is another one.

    A picture or a note that is shown inside another one stays as it is, for only some editors know that.
    """

    def one(match: re.Match[str], link: Link) -> str:
        if match["embed"]:
            return match[0]
        said = match["said"] or (match["words"] or "")[1:].strip() or " ".join(match["title"].split())
        place = match["place"] or _IN_SIGNS.sub(lambda sign: quote(sign[0], safe=""), match["part"] or "")
        path = lead(link)
        return said if path is None else f"[{said}]({way_to(path, here if there is None else there)}{place})"

    return _with(text, here, one)


def with_new_title(text: str, here: str, old: str, new: str) -> str:
    """The text with each link to the file `old` leading to the file `new`; other words that are shown in it stay."""
    folder, _, name = old.removesuffix(".md").rpartition("/")
    title = new.removesuffix(".md").rpartition("/")[2]

    def one(match: re.Match[str], link: Link) -> str:
        if key_of(link.title) != key_of(name) or link.folder not in {"", folder}:
            return match[0]
        if match["said"] is None:
            before = f"{link.folder}/" if link.folder else ""
            return f"{match['embed']}[[{before}{title}{match['part'] or ''}{match['words'] or ''}]]"
        said = title if key_of(match["said"]) == key_of(name) else match["said"]
        return f"[{said}]({way_to(new, here)}{match['place'] or ''})"

    return _with(text, here, one)


def _with(text: str, here: str, one: Callable[[re.Match[str], Link], str]) -> str:
    parts, at = list[str](), 0
    for match, link in _found(text, here):
        parts += [text[at : match.start()], one(match, link)]
        at = match.end()
    return "".join([*parts, text[at:]])


def plain(text: str) -> str:
    """The text in one line, as somebody reads it aloud: no marks of Markdown, and of a link only its words."""

    def words(match: re.Match[str]) -> str:
        if match["code"] is not None:
            return match["code"].strip("`")
        return (match["words"] or "")[1:] or match["title"] or match["said"] or ""

    return _BLANKS.sub(" ", _MARKDOWN.sub("", _ELSEWHERE.sub(r"\1", _LINK.sub(words, text)))).strip()


def around(text: str, link: Link) -> str:
    """The line a link stands in."""
    start, end = text.rfind("\n", 0, link.start) + 1, text.find("\n", link.end)
    said = plain(text[start : end if end >= 0 else len(text)])
    return said if len(said) <= _AROUND else f"{said[:_AROUND].rpartition(' ')[0]} …"


# Tags -----------------------------------------------------------------------------------------------------------------


def tags_of(words: Iterable[str], there: Iterable[str] = ()) -> list[str]:
    """Tags as they are kept: small letters, `-` for a blank, no `#`; one that exists in the plural is taken as it is.

    Raises:
        HeinzelError: If one is no word, or there are too many.
    """
    exact = set(there := list(there))
    known = {root_of(tag): tag for tag in reversed(there)}
    tags = list[str]()
    for word in words:
        tag = "-".join(unicodedata.normalize("NFC", word).strip().lstrip("#").casefold().split())
        if not _TAG.fullmatch(tag) or len(tag) > _LONG * 8:
            msg = f"“{clean_text(word)[:40]}” is no tag; take one word for what the note is about"
            raise HeinzelError(msg)
        tags.append(tag if tag in exact else known.get(root_of(tag), tag))
    if len(tags := list(dict.fromkeys(tags))) > MAX_TAGS:
        msg = f"A note has {MAX_TAGS} tags at most"
        raise HeinzelError(msg)
    return tags


def tags_in(value: object) -> list[str]:
    """The tags in the head of a file somebody else wrote: a list, or words in one line; what is no tag is left out."""
    words: object = value.replace(",", " ").split() if isinstance(value, str) else value
    found = list[str]()
    for word in cast("list[object]", words if isinstance(words, list) else []):
        try:
            found += tags_of([str(word)])
        except HeinzelError:
            continue
    return list(dict.fromkeys(found))[:MAX_TAGS]


# Words ----------------------------------------------------------------------------------------------------------------


def flat(word: str) -> str:
    """A word as the index has it: small letters without their accents."""
    if word.isascii():
        return word.lower()
    apart = unicodedata.normalize("NFKD", word.casefold())
    return "".join(letter for letter in apart if not unicodedata.combining(letter))


def stem(word: str) -> str:
    """The beginning that the forms of a word have in common, roughly, in English and German."""
    word = flat(word)
    if len(word) < _LONG:
        return word[:-1] if len(word) == _LEAST and word.endswith("s") else word
    for ending in _ENDINGS:
        if word.endswith(ending) and len(word) - len(ending) >= _LEAST:
            return word[: -len(ending)]
    return word


def root_of(word: str) -> str:
    """The same for a comparison: what `visit`, `visits` and `visited` all come down to."""
    while (shorter := stem(word)) != word:
        word = shorter
    return word.removesuffix("i") if len(word) > _LEAST else word  # Allergie, Allergien


def words_of(text: str) -> list[str]:
    """The words of a text that say what it is about, each once, in their order."""
    found = (word.casefold() for word in _WORD.findall(unicodedata.normalize("NFC", text)))
    return list(dict.fromkeys(word for word in found if word not in _SMALL and (len(word) > 1 or word.isdigit())))


def months_in(text: str) -> str:
    """The names of the months of dates in digits, so that “in January” finds 2027-01-02."""
    numbers = {int(match[1] or match[2]) for match in _DATE.finditer(text)}
    return " ".join(_MONTHS[number - 1] for number in sorted(numbers) if 1 <= number <= len(_MONTHS))


def news_in(before: str, after: str) -> str:
    """The first line of a text that says something the one before did not; empty when only its form is another."""
    known = set(words_of(before))
    if set(words_of(after)) == known:
        return ""
    lines = [line for line in map(plain, after.splitlines()) if line]
    return next((line for line in lines if not set(words_of(line)) <= known), "Something was taken out")


def asked_for(word: str) -> str:
    """A word as the index is asked for it: a long one by its beginning, a short one also with an “s”."""
    begin, whole = stem(word), flat(word)
    if len(whole) >= INSIDE:
        return f'"{begin}"*'
    return f'("{whole}" OR "{begin}" OR "{begin}s")'
