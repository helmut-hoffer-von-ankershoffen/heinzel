"""The head of a note's file: what it is, who wrote it when and from what, and its tags (ADR 0218).

hz writes the head, never a model. The names are those of the Open Knowledge Format 0.3 where it has one, and those
every editor for linked Markdown knows (`tags`, `aliases`); the rest begins with `x-heinzel-`. What somebody else wrote
into a head stays, whether hz knows it or not.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._note_text",
    "heinzel.modules.heinzel._okf_head",
]

import hashlib
import json
import re
from collections.abc import Hashable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Final, cast

import yaml
from pydantic import AwareDatetime, JsonValue, TypeAdapter, ValidationError

from heinzel import __version__
from heinzel.modules.heinzel._note_models import NoteBy, NoteMark
from heinzel.modules.heinzel._note_standing import Standing
from heinzel.modules.heinzel._note_text import tags_in
from heinzel.modules.heinzel._okf_head import Facts, facts_of, listed, moment_of

MAX_HEAD: Final = 8_000
"""Characters of a head; what is longer is no head for hz."""
PERSON: Final = "human:owner"
"""How the person whose hz it is stands in a head: never by their name."""
_CHECKS: Final = 5
"""So many earlier checks stay in a head."""
_FENCE: Final = "---"
_HZ: Final = "x-heinzel-"
_ID: Final = re.compile(r"n-[0-9a-z]{10}")
_OURS: Final = frozenset({"type", "title", "tags", "aliases", "generated"})
_OWN: Final = frozenset(
    f"{_HZ}{name}"
    for name in (
        *("note", "version", "text", "writer", "heinzel", "answer", "private", "strangers", "through"),
        *("away", "away-by", "away-heinzel"),
    )
)
FACTS: Final = (
    "name",
    "contract",
    "look",
    "times",
    "state",
    "mood",
    "because",
    "since",
    "says",
    "why",
    "uses",
    "follows",
    "at-once",
    "followed-since",
)
"""What hz can say about a Heinzel on its page, each a key of the head."""
_KNOWN: Final = _OWN | {f"{_HZ}{name}" for name in ("profile", "person", "count", *FACTS)}
_CLIPPED: Final = ("source", "sources", "url", "resource", "link")
"""Where a program that saves pages names the page: then the text is somebody else's."""
_ADDRESS: Final = re.compile(r"https?://", re.IGNORECASE)
_SIMPLE: Final = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
_VALUE: Final = re.compile(r"[\"\[{]|(?:\d{1,9}|true|false|null)$")
_JSON: Final = TypeAdapter(dict[str, JsonValue])
_MOMENT: Final = TypeAdapter(AwareDatetime)
_WORDS: Final = TypeAdapter(list[str])


@dataclass(frozen=True, slots=True)
class Head:
    """What the head of one file says."""

    note: str = ""
    """The id hz gave the note; empty in a file hz has never written."""
    version: int = 0
    tags: list[str] = field(default_factory=list[str])
    aliases: list[str] = field(default_factory=list[str])
    """Titles it had before, or goes by as well."""
    by: NoteBy = field(default_factory=NoteBy)
    at: datetime | None = None
    mark: NoteMark = field(default_factory=NoteMark)
    away: datetime | None = None
    """Since when it is in the trash."""
    away_by: str = ""
    """The Heinzel that deleted it; empty when the person did."""
    away_heinzel: str = ""
    """Its session, for its name may be another's by now."""
    kind: str = "Note"
    """The `type` of the format; a file somebody else made may have one of its own."""
    print: str = ""
    """What hz's text was, in a few letters: another text below it was written by hand."""
    more: dict[str, JsonValue] = field(default_factory=dict[str, JsonValue])
    """What somebody else wrote into it."""
    facts: dict[str, JsonValue] = field(default_factory=dict[str, JsonValue])
    """What hz knows about the thing the note is about, such as the mood of a Heinzel; written as `x-heinzel-mood`."""
    broken: bool = False
    """The file begins with a head that can't be read; hz then leaves the file alone."""


class _Strict(yaml.SafeLoader):
    """Plain values only: no alias, which can grow without end, and no key twice."""

    def compose_node(self, parent: yaml.nodes.Node | None, index: int) -> yaml.nodes.Node | None:
        if self.check_event(yaml.events.AliasEvent):
            msg = "an alias"
            raise yaml.YAMLError(msg)
        return super().compose_node(parent, index)

    def construct_mapping(self, node: yaml.nodes.MappingNode, deep: bool = False) -> dict[Hashable, object]:
        keys = [str(key.value) for key, _ in node.value]
        if len(keys) != len(set(keys)):
            msg = "a key twice"
            raise yaml.YAMLError(msg)
        return cast("dict[Hashable, object]", super().construct_mapping(node, deep=deep))


def taken_off(text: str) -> tuple[Head, str]:
    """What the head of a file says, and the text below it. A text without a head is all text."""
    text = text.removeprefix("\ufeff").replace("\r\n", "\n")
    if not text.startswith(f"{_FENCE}\n"):
        return Head(), text
    end = text.find(f"\n{_FENCE}", len(_FENCE))
    after = text[end + len(_FENCE) + 1 :]
    if end < 0 or (after and not after.startswith("\n")):
        return Head(), text  # a line across the page, as Markdown has it
    fields = _fields(text[len(_FENCE) + 1 : end])
    if fields is None:
        return Head(broken=True), text
    return _head(fields), after.lstrip("\n")


def _fields(head: str) -> dict[str, JsonValue] | None:
    """The values of a head; None when it can't be read."""
    if len(head) > MAX_HEAD:
        return None
    if (ours := _as_hz_writes_it(head)) is not None:
        return ours
    try:
        read = yaml.load(head, Loader=_Strict)  # noqa: S506 - a SafeLoader that allows less
        return _JSON.validate_python(_plain({} if read is None else read))
    except (yaml.YAMLError, ValueError, RecursionError):
        return None


def _as_hz_writes_it(head: str) -> dict[str, JsonValue] | None:
    """The same for a head that hz wrote, a hundred times faster: a name and a JSON value on each line."""
    fields = dict[str, JsonValue]()
    for line in head.splitlines():
        name, colon, value = line.partition(": ")
        if not colon or not _SIMPLE.fullmatch(name) or name in fields or not _VALUE.match(value):
            return None
        try:
            fields[name] = cast("JsonValue", json.loads(value))
        except ValueError:
            return None
    return fields


def _plain(value: object) -> object:
    """The same with dates as text, which is how the format writes them."""
    if isinstance(value, Mapping):
        return {str(key): _plain(each) for key, each in cast("Mapping[object, object]", value).items()}
    if isinstance(value, list):
        return [_plain(each) for each in cast("list[object]", value)]
    return value.isoformat() if isinstance(value, date) else value


def _head(fields: Mapping[str, JsonValue]) -> Head:
    note = str(fields.get(f"{_HZ}note") or "")
    ours = bool(_ID.fullmatch(note))
    more = {key: value for key, value in fields.items() if key not in _OURS and not key.startswith(_HZ)}
    if not ours:  # a title that is not the name of the file, or who wrote it, are somebody else's words
        more |= {key: fields[key] for key in ("title", "generated") if key in fields}
    generated = fields.get("generated")
    at = generated.get("at") if isinstance(generated, dict) else None
    version = fields.get(f"{_HZ}version")
    # What says "a stranger's" in a way this hz does not know, such as a newer one's, must not count as nothing.
    unknown = any(key.casefold().replace("_", "-").startswith(_HZ) and key not in _KNOWN for key in fields)
    private = fields.get(f"{_HZ}private")
    clipped = any(_ADDRESS.search(json.dumps(more[name])) for name in _CLIPPED if name in more)
    return Head(
        note=note if ours else "",
        version=version if isinstance(version, int) and version > 0 else 0,
        tags=tags_in(fields.get("tags") or fields.get("tag")),
        aliases=_texts(fields.get("aliases")),
        by=NoteBy(
            heinzel=_text(fields, "heinzel") or None,
            name=_text(fields, "writer"),
            turn=_text(fields, "answer"),
            through=_texts(fields.get(f"{_HZ}through")),
        ),
        at=_moment(at) if ours else None,
        mark=NoteMark(
            private=sorted(_texts(private)) or (["heard"] if private else []),
            strangers=fields.get(f"{_HZ}strangers", False) is not False or unknown or clipped,
        ),
        away=_moment(fields.get(f"{_HZ}away")),
        away_by=_text(fields, "away-by"),
        away_heinzel=_text(fields, "away-heinzel"),
        kind=str(fields.get("type") or "Note"),
        print=_text(fields, "text"),
        more=more,
        facts={
            key.removeprefix(_HZ): value for key, value in fields.items() if key.startswith(_HZ) and key not in _OWN
        },
    )


def _text(fields: Mapping[str, JsonValue], name: str) -> str:
    value = fields.get(f"{_HZ}{name}")
    return value if isinstance(value, str) else ""


def _texts(value: JsonValue) -> list[str]:
    if isinstance(value, str):
        return [value]
    try:
        return _WORDS.validate_python(value or [])
    except ValidationError:
        return []


def _moment(value: JsonValue) -> datetime | None:
    try:
        return _MOMENT.validate_python(value) if value else None
    except ValidationError:
        return None


def print_of(text: str) -> str:
    """A text in a few letters, the same for the same text."""
    return hashlib.sha256(text.strip("\n").encode(errors="replace")).hexdigest()[:16]


def by_hand(head: Head, text: str) -> bool:
    """Whether somebody else than hz wrote this text."""
    return not head.note or head.print != print_of(text)


def as_file(title: str, head: Head, text: str) -> str:
    """The whole file. Every value stands as JSON, which YAML reads alike: no title turns into a number or a date."""
    at = moment_said(head.at or datetime.now(UTC))
    made = f"heinzel/{__version__}" if head.by.name else PERSON
    fields: dict[str, JsonValue] = {
        "type": head.kind,
        "title": title,
        **({"tags": cast("list[JsonValue]", head.tags)} if head.tags else {}),
        **({"aliases": cast("list[JsonValue]", head.aliases)} if head.aliases else {}),
        "generated": {"by": made, "at": at},
        **{key: value for key, value in head.more.items() if key not in _OURS and not key.startswith(_HZ)},
        f"{_HZ}note": head.note,
        f"{_HZ}version": head.version,
        f"{_HZ}text": print_of(text),
        **({f"{_HZ}writer": head.by.name} if head.by.name else {}),
        **({f"{_HZ}heinzel": head.by.heinzel, f"{_HZ}answer": head.by.turn} if head.by.heinzel else {}),
        **({f"{_HZ}through": cast("list[JsonValue]", head.by.through)} if head.by.through else {}),
        **({f"{_HZ}private": cast("list[JsonValue]", head.mark.private)} if head.mark.private else {}),
        **({f"{_HZ}strangers": True} if head.mark.strangers else {}),
        **{f"{_HZ}{key}": value for key, value in head.facts.items() if f"{_HZ}{key}" not in _OWN},
        **({f"{_HZ}away": head.away.astimezone(UTC).isoformat()} if head.away else {}),
        **({f"{_HZ}away-by": head.away_by} if head.away and head.away_by else {}),
        **({f"{_HZ}away-heinzel": head.away_heinzel} if head.away and head.away_heinzel else {}),
    }
    lines = [
        f"{key if _SIMPLE.fullmatch(key) else json.dumps(key, ensure_ascii=False)}: "
        f"{json.dumps(value, ensure_ascii=False)}"
        for key, value in fields.items()
    ]
    return "\n".join([_FENCE, *lines, _FENCE, "", text.strip("\n"), ""])


def moment_said(at: datetime) -> str:
    """A moment as the head has it, whole seconds in UTC."""
    return at.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def facts_in(head: Head, by_hand: datetime | None = None) -> Facts:
    """What the head says by the rules of the format. `by_hand`: when somebody wrote the text below it since then."""
    fields: dict[str, JsonValue] = {**head.more, "type": head.kind}
    if head.note and (at := head.at if by_hand is None else by_hand + timedelta(seconds=1)):
        # by hand within the second of a check: that may be another text than the one that was checked
        by = f"heinzel/{__version__}" if head.by.name and by_hand is None else PERSON
        fields["generated"] = {"by": by, "at": moment_said(at)}
    return facts_of(fields)


def standing_in(head: Head, *, by_hand: bool) -> Standing:
    """What the index keeps of it; a file with nothing of that costs nothing."""
    if not head.more.keys() & {"description", "status", "stale_after", "superseded_by"}:
        return Standing(version=0 if by_hand else head.version)
    facts = facts_of(head.more)
    return Standing(
        description=facts.description,
        status="" if facts.status == "stable" else facts.status,
        stale_after=facts.stale_after,
        superseded_by=facts.superseded_by,
        version=0 if by_hand else head.version,
    )


def with_checks(more: Mapping[str, JsonValue], now: datetime, *, person: bool, same_text: bool) -> dict[str, JsonValue]:
    """What stands in the head once a text is written or confirmed at `now`: who confirmed it, and nobody else.

    Earlier checks stay as what was, for only one that is not older than the text counts. One that says it is from now
    or later could be taken for one of this text, so it goes when the text is another. `person`: they wrote it or said
    that it is right; hz never says that for them, whatever a Heinzel claims.
    """
    begin = now.replace(microsecond=0)

    def before(event: JsonValue) -> bool:
        at = moment_of(str(event.get("at") or "")) if isinstance(event, dict) else None
        return same_text or (at is not None and at < begin)

    kept = [each for each in listed(more.get("verified")) if before(each)][-_CHECKS:]
    if person:
        kept.append({"by": PERSON, "at": moment_said(now)})
    rest = {key: value for key, value in more.items() if key != "verified"}
    return {**rest, "verified": kept} if kept else rest


def without_check(more: Mapping[str, JsonValue], at: datetime) -> dict[str, JsonValue]:
    """The same without what the person confirmed with the change of that moment, for it is taken back."""
    gone = {"by": PERSON, "at": moment_said(at)}
    kept = [each for each in listed(more.get("verified")) if each != gone]
    rest = {key: value for key, value in more.items() if key != "verified"}
    return {**rest, "verified": kept} if kept else rest


def said_beside(head: Head) -> dict[str, str]:
    """What else stands in a head, each value as text."""
    return {
        key: value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        for key, value in (head.more | head.facts).items()
        if key != "verified"  # `standing_in` and the page of the note have that
    }
