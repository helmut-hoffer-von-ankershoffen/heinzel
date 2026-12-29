"""What a Heinzel can do with the notes in one turn: write, read, search, delete and see the tags (ADR 0218).

It writes at once and without asking back; hz says above the answer what is noted, and every version can be taken back.
Before a new note hz looks for one that is about the same, so that a person has one note and not five. What a stranger
wrote, or what repeats private data, is only named until the Heinzel reads it, for reading it marks the turn.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._change_models",
    "heinzel.modules.heinzel._note_asked",
    "heinzel.modules.heinzel._note_files",
    "heinzel.modules.heinzel._note_head",
    "heinzel.modules.heinzel._note_holds",
    "heinzel.modules.heinzel._note_index",
    "heinzel.modules.heinzel._note_said",
    "heinzel.modules.heinzel._note_tags",
    "heinzel.modules.heinzel._note_text",
    "heinzel.modules.heinzel._profile_models",
    "heinzel.modules.heinzel._said_changes",
    "heinzel.modules.heinzel._topic_alert",
    "heinzel.modules.heinzel._topics",
]

import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING, Final

from pydantic import JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel._change_models import Author
from heinzel.modules.heinzel._note_asked import (
    AskedDelete,
    AskedFollow,
    AskedJoin,
    AskedNothing,
    AskedRead,
    AskedSearch,
    AskedWrite,
)
from heinzel.modules.heinzel._note_files import not_found, told_of_files
from heinzel.modules.heinzel._note_head import taken_off
from heinzel.modules.heinzel._note_holds import holds
from heinzel.modules.heinzel._note_index import PERSON
from heinzel.modules.heinzel._note_models import MAX_TAGS, MAX_TITLE, PAGE, NoteMark, TagJoin, Whose, Written
from heinzel.modules.heinzel._note_said import day, joined_line, lines, who
from heinzel.modules.heinzel._note_tags import Tags
from heinzel.modules.heinzel._note_text import flat, plain, root_of, same_thing, tags_of, words_of
from heinzel.modules.heinzel._profile_models import NOT_HERE
from heinzel.modules.heinzel._profile_models import PAGE as PROFILE_PAGE
from heinzel.modules.heinzel._said_changes import SAID_FOR_GOOD
from heinzel.modules.heinzel._topic_alert import alert_line
from heinzel.modules.heinzel._topics import Topics

if TYPE_CHECKING:
    from heinzel.modules.heinzel._note_book import NoteBook, Open
    from heinzel.modules.heinzel._note_index import Hit, Indexed, Look
    from heinzel.modules.heinzel._profile_talk import ProfileTalk

READING: Final = frozenset({"note_read", "note_search", "tag_list"})
WRITING: Final = frozenset({"note_write", "note_delete", "tag_join", "tag_follow"})
PART: Final = 20_000
"""The most characters of a note in one answer."""
SHOWN: Final = 8
"""So many notes of a search are shown at once."""
WHOLE: Final = 600
"""A note up to this length stands whole in the answer of a search, so that it needs no second call."""
_PASSAGES: Final = 3
_TAGS: Final = 60
_LINKS: Final = 40
PROFILE: Final = "profile"
"""What a Heinzel calls the profile of its person in `note`."""
MY_PROFILE: Final = "My profile"
NAME_IT: Final = "In your answer name each note you used, as a link: [its title](its `link`)."


def _tool(
    name: str, description: str, takes: dict[str, JsonValue], required: Sequence[str] = ()
) -> dict[str, JsonValue]:
    """A tool written down as the ones beside it are."""
    schema: dict[str, JsonValue] = {"type": "object", "properties": takes, "additionalProperties": False}
    if required:
        schema["required"] = list[JsonValue](required)
    return {"name": name, "description": description, "schema": schema}


def schemas(*, writes: bool) -> list[dict[str, JsonValue]]:
    """The tools as the model sees them."""
    which: JsonValue = {"type": "string", "description": "Its id (n-…) or its title."}
    read = [
        _tool(
            "note_search",
            "Search the notes of your person, which all their Heinzels write and share: who somebody is, what they "
            "like, what was agreed, how things stand. Look here before you say that you don't know something about "
            "your person or their life. Without anything it lists the newest.",
            {
                "words": {"type": "string", "description": "A few words it is about, in your person's language."},
                "tag": {"type": "string", "description": "Only notes with this tag."},
                "near": {"type": "string", "description": "Only notes linked with this one, either way: id or title."},
                "steps": {"type": "integer", "enum": [1, 2], "description": "How many links away from `near`."},
                "page": {"type": "integer", "minimum": 1},
                "trash": {
                    "type": "boolean",
                    "description": "true: only deleted notes, when your person asks for one of those.",
                },
            },
        ),
        _tool(
            "note_read",
            "Read one note: its text, what it links to and what links to it.",
            {"note": which, "part": {"type": "integer", "minimum": 1, "description": "Only for a long one."}},
            ["note"],
        ),
        _tool(
            "tag_list",
            "All tags, which are the topics too: which ones you follow, how many notes and messages each has, by whom, "
            "and who follows it. What was said in a topic, message_list shows.",
            {},
        ),
    ]
    if not writes:
        return read
    text: JsonValue = {
        "type": "string",
        "description": "The whole text in Markdown, without its title. Link every person, place or thing that has or "
        "should have a note of its own as [[Title]], also one that is not written yet. ![[Photo.jpg]] shows a picture "
        "that is in `Files`, [[Offer.pdf]] links any file there; one in a folder is [[Trip/Offer.pdf]]. Write dates in "
        "full: Saturday, 2 January 2027.",
    }
    return [
        _tool(
            "note_write",
            "Write down what shall be remembered, for you and all other Heinzels of your person. Do it at once and "
            "without asking back when they say “remember” or “note that”, and when they correct something that is "
            "noted: facts about them, their people and things belong here and never into what you are there for, "
            "which no other Heinzel reads. “Put the picture in the note”, “link the file there” is a line of a note "
            "like any other: write the link as `text` says; what is only in the chat first goes into `Files`. Don't "
            "note what they did not ask you to keep. One note for each person, place, thing or event, named after "
            "it: what is true of Nele goes into “Nele”, her visit into “Nele's visit in January 2027”, and the two "
            "link to each other. Search first; if there is a note about it, go on with that one (`note` with `add` "
            "or `changes`) instead of writing another. Write what your person said, not your guesses, in their "
            "language. How your person wants things from everybody (taste, tone, length, what to leave out) is no "
            "note: it goes into their profile, which every Heinzel goes by, with `note` “profile”, one short line "
            "for each wish, and `your_person_said`. What is about you alone is what you are there for.",
            {
                "note": {
                    "type": "string",
                    "description": "The one to go on with, by id or title; “profile”: your person's profile.",
                },
                "title": {
                    "type": "string",
                    "maxLength": MAX_TITLE,
                    "description": "For a new note: the name of what it is about. With `note`: its new title; links "
                    "to it are mended.",
                },
                "text": text,
                "add": {"type": "string", "description": "With `note`: a line or more for its end."},
                "changes": {
                    "type": "array",
                    "description": "With `note`: a few places instead of the whole text.",
                    "items": {
                        "type": "object",
                        "properties": {
                            "replace": {"type": "string", "description": "What stands there now, letter for letter."},
                            "by": {"type": "string"},
                        },
                        "required": ["replace", "by"],
                        "additionalProperties": False,
                    },
                },
                "tags": {
                    "type": "array",
                    "items": {"type": "string"},
                    "maxItems": MAX_TAGS,
                    "description": "One to three words for what it belongs to, like family. Take tags that exist.",
                },
                "source": {"type": "string", "description": "Only if it is from a page or a file: its address."},
                "undo": {
                    "type": "boolean",
                    "description": "true, with `note` alone: take its last change "
                    "back, or bring it back from the trash.",
                },
                "your_person_said": {
                    "type": "string",
                    "description": "With “profile”: the piece your person typed in this chat that asks for it, letter "
                    "for letter.",
                },
                "another": {
                    "type": "boolean",
                    "description": "true: write a new one although hz named one that sounds the same.",
                },
            },
        ),
        _tool(
            "note_delete",
            "Delete a note when your person wants it forgotten, or when all of it stands in another one now. It leaves "
            "every list at once; they find it in the trash for 30 days. To forget one thing in a note, use note_write "
            "with `changes`.",
            {"note": which},
            ["note"],
        ),
        _tool(
            "tag_join",
            "Make two tags that mean the same one, in all notes at once. Only when your person wants it or agrees.",
            {
                "old": {"type": "string", "description": "The tag that goes."},
                "new": {"type": "string", "description": "The tag that takes its place."},
                "undo": {"type": "boolean", "description": "true, with `old` alone: bring that tag back."},
            },
            ["old"],
        ),
        _tool(
            "tag_follow",
            "Follow a topic, or let other Heinzels follow it. A topic is a tag, such as choir: whoever follows it "
            "hears by itself what is written to “#choir” with message_send, and what is new in a note with that tag.",
            {
                "tag": {"type": "string"},
                "who": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "The names of others your person wants to follow it; left out: you alone.",
                },
                "stop": {"type": "boolean", "description": "true: don't follow it any more."},
                "tell": {
                    "type": "string",
                    "enum": ["collected", "at once", "alert"],
                    "description": "collected, if nothing is said: the follower hears within ten minutes, several "
                    "together. at once: each message there wakes it right away; only when your person wants that. "
                    "alert: hz itself shows your person each new message at once and wakes nobody; when they say "
                    "“alert me”, “tell me when something new comes in there”. Do it before you ask others to write "
                    "there. “Stop alerting me” is `stop`.",
                },
                "with_sound": {
                    "type": "boolean",
                    "description": "With alert, only if they spoke of it: true makes a sound, false none.",
                },
            },
            ["tag"],
        ),
        *read,
    ]


@dataclass(slots=True)
class Turn:
    """What the notes must know of the turn they are used in."""

    session: str = ""
    about: str = ""
    """What this turn is about, also when it is a text the person only passed on: notes that fit it are looked for."""
    message: str = ""
    """What the person has just written themselves."""
    whose: Callable[[], Whose] | None = None
    """Who writes now, and after having read what; None when this turn writes nothing."""
    heard_a_stranger: Callable[[], None] = lambda: None
    """Told before the model hears a note that may hold a stranger's words."""
    heard_private: Callable[[Sequence[str]], None] = lambda _: None
    refuses: Callable[[NoteMark], str] = lambda _: ""
    """Why this turn can't hear a note with such a mark; empty when it can."""
    language: Callable[[], str] = lambda: ""
    """The language of the talk, by its English name."""
    says_how: Callable[[], str] = lambda: ""
    """In which language to answer, and that a Heinzel is neither he nor she."""
    those: Callable[[Sequence[str]], list[tuple[str, str]]] = lambda _: []
    """The Heinzels of this workspace with these names, each with its name; no names: this one, unnamed."""
    watched: Callable[[], bool] = lambda: False
    """Whether the person typed in the app what this turn answers."""
    asks_alert: Callable[[str], bool] = lambda _topic: False
    """Whether the message the person has just typed asks for an alert to this topic."""
    stranger: Callable[[str], bool] = lambda _topic: True
    """Whether an alert to this topic may be somebody else's wish: their words are here, and the message has it not."""
    may_sound: Callable[[], bool] = lambda: False
    """Whether a sound with an alert is the person's own wish, and not one of words that somebody else wrote."""
    only_one: bool = False
    """Whether it writes one note at most, so that hz asks for no other."""
    profile: "ProfileTalk | None" = None
    """The profile of the person, where they talk with the Heinzel themselves."""
    steered: Callable[[], bool] = lambda: False
    """Whether this very turn has read a stranger's words, which could ask for a note to go."""


@dataclass(slots=True)
class NoteKit:
    """The notes as one turn uses them."""

    book: "NoteBook"
    turn: Turn
    did: list[Written] = field(default_factory=list[Written])
    """What this turn has written, for hz's line above the answer."""
    joined: list[TagJoin] = field(default_factory=list[TagJoin])
    """The tags this turn made one, or took back."""
    alerts: "list[Callable[[str], str]]" = field(default_factory=list["Callable[[str], str]"])
    """What hz says of the alerts this turn began or ended, in a language."""
    _seen: dict[str, str] = field(default_factory=dict[str, str])
    """The version of each note the model has had before it whole."""

    def has_seen(self, versions: Mapping[str, str]) -> None:
        """The model has these notes whole before it, each in this version."""
        self._seen.update(versions)

    def do(self, name: str, arguments: dict[str, JsonValue]) -> str:
        """What one of the tools answers.

        Raises:
            HeinzelError: If it can't be done; the text is for the model.
        """
        match name:
            case "note_search":
                said = self._search(AskedSearch.model_validate(arguments))
            case "note_read":
                said = self._read(AskedRead.model_validate(arguments))
            case "tag_list":
                AskedNothing.model_validate(arguments)
                said = self._tags()
            case "note_write":
                said = self._write(AskedWrite.model_validate(arguments))
            case "note_delete":
                said = self._delete(AskedDelete.model_validate(arguments))
            case "tag_join":
                said = self._join(AskedJoin.model_validate(arguments))
            case "tag_follow":
                said = self._follow(AskedFollow.model_validate(arguments))
            case _:
                msg = "This turn has no such tool"
                raise HeinzelError(msg)
        return json.dumps(said, ensure_ascii=False)

    # Read -------------------------------------------------------------------------------------------------------------

    def picked(self, names: Sequence[str], tag: str, most: int) -> "list[Open]":
        """The notes with these ids or titles and those with the tag, whole; the turn hears them as if it read each.

        Raises:
            HeinzelError: If one is not there, is the page of a Heinzel or can't be heard, or there are too many.
        """
        with self.book.looking() as look:
            found = {(one := self.book.open(look, name)).note.id: one for name in names}
            if tag.strip():
                for hit in look.search(tag="-".join(tag.casefold().strip().lstrip("#").split()), pages=False)[1]:
                    found.setdefault(hit.note.id, self.book.opened(hit.note))
        if len(found) > most:
            msg = f"These are {len(found)} notes; take {most} at most at once"
            raise HeinzelError(msg)
        for each in found.values():
            if each.note.about:
                what = "your person's profile" if each.note.about == PERSON else "the page of a Heinzel"
                msg = f"“{each.note.title}” is {what}, which stays among the notes"
                raise HeinzelError(msg)
            self.hear(each.note.mark, each.note.title)
        return [*found.values()]

    def hear(self, mark: NoteMark, title: str) -> None:
        """Let the turn know what it is about to hear.

        Raises:
            HeinzelError: If it can't hear that.
        """
        self._hear(mark, title)

    def _hear(self, mark: NoteMark, title: str) -> None:
        """Let the turn know what it is about to hear.

        Raises:
            HeinzelError: If it can't hear that.
        """
        if why := self.turn.refuses(mark):
            msg = f"“{title}” {why}"
            raise HeinzelError(msg)
        if mark.private:
            self.turn.heard_private(mark.private)
        if mark.strangers:
            self.turn.heard_a_stranger()

    def _deleted(self, asked: AskedSearch) -> dict[str, JsonValue]:
        """What lies in the trash, without its text: whoever wanted it forgotten does not hear it again by accident."""
        stems = [root_of(word) for word in words_of(asked.words)]
        found = list[tuple[int, dict[str, JsonValue]]]()
        for _, gone in self.book.trash():
            text = flat(f"{gone.note.title} {' '.join(gone.note.tags)} {gone.text}")
            if (fits := sum(stem in text for stem in stems)) or not stems:
                its: dict[str, JsonValue] = {"title": gone.note.title}
                if gone.note.mark:
                    its = {"not_shown": "may hold a stranger's words or private data; your person sees it in the app"}
                by = gone.head.away_by or "your person"
                found.append((fits, {"note": gone.note.note, **its, "deleted": day(gone.note.at), "by": by}))
        found.sort(key=lambda each: -each[0])
        begin = (asked.page - 1) * SHOWN
        said: dict[str, JsonValue] = {
            "found": len(found),
            "deleted": [its for _, its in found[begin : begin + SHOWN]],
            "how": "note_write with `note` and `undo` brings one back",
        }
        return said

    def _search(self, asked: AskedSearch) -> dict[str, JsonValue]:
        if asked.trash:
            return self._deleted(asked)
        with self.book.looking() as look:
            near = self.book.open(look, asked.near).note if asked.near.strip() else None
            words, tag = words_of(asked.words), "-".join(asked.tag.casefold().strip().lstrip("#").split())
            if asked.words.strip() and not words:
                msg = "Name the words it is about, such as a name or a thing"
                raise HeinzelError(msg)
            found, hits = look.search(
                words,
                tag=tag,
                near=(near, asked.steps) if near is not None else None,
                person=False,  # each turn that may hear the profile has it whole before the talk
                pages=bool(words or tag or near),  # a plain list is of notes; hz makes a page for each Heinzel itself
                begin=(asked.page - 1) * SHOWN,
                limit=SHOWN,
            )
            said: dict[str, JsonValue] = {"found": found, "notes": [self._shown(look, hit, words) for hit in hits]}
            page = "" if found and (words or tag or near) else self._own_page(look)
            if not found:
                said["there_are"] = (
                    f"{look.written} note{'s' * (look.written != 1)} in all: other or fewer words may find more"
                    if look.written
                    else f"no note yet{'' if page else '; say so'}"
                )
                if words:
                    said["not_looked_in"] = (
                        "the shared files. If you have file_find, look there with file `files` and these words, in "
                        "English and also in your person's language if that is another one, before you say that there "
                        "is nothing"
                    )
            elif asked.page * SHOWN < found:
                said["more"] = f"page {asked.page + 1} goes on"
            elif not hits:
                said["more"] = f"page {-(-found // SHOWN)} is the last"
            if found:
                said["names"] = NAME_IT
            if page:
                said["your_page"] = page
            if not (words or tag or near) and (pages := look.kept - look.written):
                one = pages == 1
                them = "page that a Heinzel has about itself" if one else "pages that Heinzels have about themselves"
                said["left_out"] = f"{pages} {them}; the list of notes is whole without. The name of one finds it"
            return said

    def _own_page(self, look: "Look") -> str:
        """That this Heinzel's own page says something about the person, which no list of notes shows; else empty."""
        from heinzel.modules.heinzel._note_profile import ABOUT_YOU, section_of  # noqa: PLC0415 - it needs the book

        page = look.page_of(self.turn.session) if self.turn.session else None
        if page is None or not section_of(self.book.opened(page).text, ABOUT_YOU).strip():
            return ""
        empties = ", note_write with `note` and `changes` takes it out" if self.turn.whose is not None else ""
        return (
            f"Your own page also says something about your person, under “{ABOUT_YOU}”: "
            f"note_read {page.note} shows it{empties}"
        )

    def _shown(self, look: "Look", hit: "Hit", words: Sequence[str]) -> dict[str, JsonValue]:
        note = hit.note
        steps: dict[str, JsonValue] = {"steps": hit.steps} if hit.steps else {}
        if note.mark:
            why = "may hold a stranger's words" if note.mark.strangers else "may repeat your person's private data"
            fits: dict[str, JsonValue] = {"fits": list[JsonValue](sorted(hit.words))} if hit.words else {}
            return {"note": note.note, "not_shown": f"{why}; note_read shows it", **self._where(note), **fits, **steps}
        opened, steps = self.book.opened(note), steps | holds(note, look.instead(note))
        if whole := len(opened.text) <= WHOLE:
            self._seen[note.note] = opened.version
        text = opened.text if whole else passage(opened.text, words) or note.begins
        return {**self._named(note), "text" if whole else "from_it": text, **steps}

    def _where(self, note: "Indexed") -> dict[str, JsonValue]:
        return {"workspace": note.workspace} if note.workspace != self.book.folder.own else {}

    def _named(self, note: "Indexed") -> dict[str, JsonValue]:
        tags: dict[str, JsonValue] = {"tags": list[JsonValue](note.tags)} if note.tags else {}
        return {
            "note": note.note,
            "title": note.title,
            "link": f"{PAGE}{note.note}",
            **self._where(note),
            **tags,
            "by": note.by.name or ("your person" if note.by.heinzel is None else "a Heinzel"),
            "at": day(note.at),
        }

    def _read(self, asked: AskedRead) -> dict[str, JsonValue]:
        with self.book.looking() as look:
            opened = self.book.open(look, asked.note)
            if opened.note.about == PERSON:
                msg = "This is your person's profile. You have what you may hear of it before the talk already"
                raise HeinzelError(msg)
            self._hear(opened.note.mark, opened.note.title)
            return self._whole(look, opened, asked.part)

    def _whole(self, look: "Look", opened: "Open", part: int = 1) -> dict[str, JsonValue]:
        note, parts = opened.note, max(1, -(-len(opened.text) // PART))
        if part > parts:
            msg = f"It has only {parts} part{'' if parts == 1 else 's'}"
            raise HeinzelError(msg)
        if parts == 1:
            self._seen[note.note] = opened.version
        said = self._named(note) | {"text": opened.text[(part - 1) * PART : part * PART]}
        said |= holds(note, look.instead(note))
        if parts > 1:
            said["part"] = f"{part} of {parts}"
        to: list[JsonValue] = [
            f"{each.title}{self._state(each.note, each.title)}" for each in look.links_to(note)[:_LINKS]
        ]
        back: list[JsonValue] = [
            {"note": each.note.note, "not_shown": "a marked note"}
            if each.note.mark
            else {"note": each.note.note, "title": each.title, "says": each.around}
            for each in look.linked_from(note)[:_LINKS]
            if each.note is not None and each.note.about != PERSON
        ]
        if to:
            said["links_to"] = to
        if back:
            said["linked_from"] = back
        mine = note.workspace == self.book.folder.own
        said |= told_of_files(self.book.folder.root, opened.text, note.folder, mine=mine)
        said["names"] = NAME_IT
        return said

    def _state(self, note: "Indexed | None", title: str) -> str:
        """What is behind the title of a link."""
        if note is not None:
            return f" ({note.note})"
        return " (deleted)" if self.book.deleted(title) else " (not written yet)"

    def _tags(self) -> dict[str, JsonValue]:
        with self.book.looking() as look:
            tags = look.tags()
        every_topic = Topics(self.book.kernel)
        topics = {each.topic: each for each in every_topic.all().topics}
        rows, every = list[JsonValue](), list(dict.fromkeys([*topics, *tags]))
        for tag in every[:_TAGS]:
            row: dict[str, JsonValue] = {"tag": tag, "notes": len(tags.get(tag, ())), "by": [*who(tags.get(tag, ()))]}
            if (topic := topics.get(tag)) is not None:
                row["messages"] = topic.messages
                row["followed_by"] = [
                    *(["your person"] if topic.you_follow else []),
                    *(
                        f"{one.name}{f' on {one.workspace_name}' if not one.here else ''}"
                        f"{', for alerts to your person' if one.alert else ''}"
                        for one in topic.followers
                    ),
                ]
            rows.append(row)
        said: dict[str, JsonValue] = {"this_heinzel_follows": self._follows(every_topic), "tags": rows}
        if alerts := every_topic.alerts.of(self.turn.session):
            said["hz_alerts_your_person_to"] = [*alerts]
        if len(every) > _TAGS:
            said["more"] = len(every) - _TAGS
        if away := every_topic.missing():
            said["not_there_now"] = [f"{each}. Say so: what was written there since is missing here" for each in away]
        return said

    def _follows(self, topics: Topics) -> list[JsonValue]:
        """What the Heinzel whose turn it is follows, and what of it wakes it at once."""
        at_once = topics.at_once(self.turn.session)
        return [f"{each}, at once" if each in at_once else each for each in topics.follows(self.turn.session)]

    # Write ------------------------------------------------------------------------------------------------------------

    def _whose(self) -> Whose:
        if self.turn.whose is None:
            msg = "This turn writes no notes"
            raise HeinzelError(msg)
        return self.turn.whose()

    def _write(self, asked: AskedWrite) -> dict[str, JsonValue]:
        from heinzel.modules.heinzel._note_book import ChangedMeanwhileError, ThereAlreadyError  # noqa: PLC0415

        whose = self._whose()
        if self.is_profile(asked.note or asked.title):
            return self._profile(asked)
        try:
            if asked.undo:
                return self._take_back(whose, asked.note or asked.title)
            if not asked.note:
                return self._new(whose, asked)
            return self._go_on(whose, asked)
        except ThereAlreadyError as exc:
            return self._one_is_there(exc.note, str(exc))
        except ChangedMeanwhileError as exc:
            return self._one_is_there(exc.note, str(exc))

    def is_profile(self, note: str) -> bool:
        """Whether this names the profile of the person, by hz's word for it, its title or its id."""
        called = note.strip().removeprefix("[[").removesuffix("]]")
        if called.casefold() == PROFILE:
            return True
        with self.book.looking() as look:
            found = look.by_id(called) or look.titled(called)
        return found.about == PERSON if found is not None else called.casefold() == MY_PROFILE.casefold()

    def _profile(self, asked: AskedWrite) -> dict[str, JsonValue]:
        """Change the profile of the person, as far as this turn may.

        Raises:
            HeinzelError: If it may not, or more is asked for than its text.
        """
        if self.turn.profile is None:
            raise HeinzelError(NOT_HERE)
        if (asked.title and asked.note) or asked.tags or asked.source or asked.another:
            msg = "The profile has only a text: take `add`, `changes`, `text` or `undo`, with `your_person_said`"
            raise HeinzelError(msg)
        changes = [(each.replace, each.by) for each in asked.changes]
        return self.turn.profile.write(
            text=asked.text, add=asked.add, changes=changes, undo=asked.undo, piece=asked.your_person_said
        )

    def _take_back(self, whose: Whose, note: str) -> dict[str, JsonValue]:
        with self.book.looking() as look:
            there = look.by_id(note) or look.titled(note)
        if there is not None:
            return self._done(self.book.undo(whose, note))
        if (gone := self.book.deleted(note)) is None:
            msg = f"There is no note “{note[:100]}”, and none in the trash"
            raise HeinzelError(msg)
        self._named_by_the_person(gone.note, "brings back")
        return self._done(self.book.bring_back(whose, gone.note.note or gone.note.title))

    def _new(self, whose: Whose, asked: AskedWrite) -> dict[str, JsonValue]:
        text = asked.text if asked.text is not None else asked.add
        if not asked.title.strip() or not text.strip() or asked.changes:
            msg = "A new note needs `title` and `text`; to go on with one, name it in `note`"
            raise HeinzelError(msg)
        if not asked.another:
            with self.book.looking() as look:
                alike = [note for note in look.alike(asked.title) if same_thing(note.title, asked.title)]
            own = [note for note in alike if note.workspace == self.book.folder.own]
            if own:
                return self._one_is_there(own[0], f"There is a note “{own[0].title}”, which sounds like the same")
        return self._done(self.book.make(whose, asked.title, text, asked.tags or (), source=asked.source))

    def _go_on(self, whose: Whose, asked: AskedWrite) -> dict[str, JsonValue]:
        with self.book.looking() as look:
            opened = self.book.open(look, asked.note)
        if opened.note.about not in {"", self.turn.session}:
            msg = f"This is the page of {opened.note.title}, which only {opened.note.title} and your person write"
            raise HeinzelError(msg)
        seen = self._seen.get(opened.note.note)
        if asked.text is not None and seen is None:
            return self._one_is_there(opened.note, "Nothing is written yet, for you had not read all of it")
        from heinzel.modules.heinzel._note_change import Change  # noqa: PLC0415

        return self._done(
            self.book.go_on(
                whose,
                opened.note.note,
                text=asked.text,
                changes=[Change(each.replace, each.by) for each in asked.changes],
                add=asked.add,
                title=asked.title,
                tags=asked.tags,
                source=asked.source,
                seen=seen if asked.text is not None else None,
            )
        )

    def _one_is_there(self, note: "Indexed", why: str) -> dict[str, JsonValue]:
        """Nothing was written: the model gets the note it should go on with."""
        self._hear(note.mark, note.title)
        with self.book.looking() as look:
            whole = self._whole(look, self.book.open(look, note.note))
        whole.pop("names", None)
        how = "Go on with it: note_write with `note` and `add`, `changes` or its whole new `text`."
        return {"not_written": f"{why}. {how}", "the_note": whole}

    def _done(self, did: Written) -> dict[str, JsonValue]:
        self._seen.pop(did.note, None)
        if did.did == "nothing":
            return {"note": did.note, "title": did.title, "done": "All of this stands there already."}
        self.did = [each for each in self.did if each.note != did.note or did.did == "away"] + [did]
        [line] = lines([did], self.turn.language())
        said: dict[str, JsonValue] = {"note": did.note, "title": did.title, "hz_says": line}
        if did.did != "away":
            said["link"] = f"{PAGE}{did.note}"
            text = taken_off(self.book.folder.read(did.file))[1]
            said |= not_found(self.book.kernel, self.book.folder.root, text, did.file.rpartition("/")[0])
        said["done"] = SAID_FOR_GOOD
        if did.missing and not self.turn.only_one:
            said["not_written_yet"] = list[JsonValue](did.missing)
            said["then"] = "Write these too if your person said something about them; else leave them."
        if did.mended:
            said["links_mended_in"] = did.mended
        if did.new_tags:
            with self.book.looking() as look:
                others = [tag for tag in look.tag_counts() if tag not in did.new_tags][:_TAGS]
            said["new_tags"] = list[JsonValue](did.new_tags)
            if others:
                said["tags_before"] = list[JsonValue](others)
                said["if_one_means_the_same"] = "Use that one instead: note_write with `note` and `tags`."
        return said

    def said(self) -> list[str]:
        """What hz says above the answer about all this turn did with notes and tags."""
        language = self.turn.language()
        joined = (joined_line(each, language) for each in self.joined)
        profile = self.turn.profile.said() if self.turn.profile is not None else []
        return [*lines(self.did, language), *profile, *joined, *dict.fromkeys(each(language) for each in self.alerts)]

    def _join(self, asked: AskedJoin) -> dict[str, JsonValue]:
        whose, tags = self._whose(), Tags(self.book)
        said = {root_of(word) for word in words_of(self.turn.message)}
        if self.turn.steered() and not said & {root_of(word) for word in words_of(f"{asked.old} {asked.new}")}:
            msg = "You have just read somebody else's words, so hz joins only tags your person names in their message"
            raise HeinzelError(msg)
        if asked.undo:
            [old] = tags_of([asked.old])
            last = next((each for each in reversed(tags.joins()) if each.old == old and not each.undone), None)
            done = tags.undo(last.join if last is not None else "")
        elif asked.new.strip():
            done = tags.join(asked.old, asked.new, whose.by)
        else:
            msg = "Name in `new` the tag that takes its place"
            raise HeinzelError(msg)
        self.joined.append(done)
        return {"hz_says": joined_line(done, self.turn.language()), "done": SAID_FOR_GOOD}

    def _follow(self, asked: AskedFollow) -> dict[str, JsonValue]:
        self._whose()
        topics, those = Topics(self.book.kernel), self.turn.those(asked.who)
        if any(session != self.turn.session for session, _ in those) and self.turn.steered():
            msg = "You have read what somebody else wrote, so let others follow it only when your person says it again"
            raise HeinzelError(msg)
        topic, before = topics.named(asked.tag), len(self.alerts)
        said: dict[str, JsonValue] = {"topic": f"#{topic}"}
        for session, name in those:
            was = topic in topics.alerts.of(session)
            follows = self._told_how(topics, session, asked)
            if (now := topics.alerts.right(session, topic)) is not None or was:
                self.alerts.append(partial(alert_line, session, topic, right=now))
            at_once = topics.at_once(session)
            said[f"{name} follows" if name else "you_follow"] = [
                f"{each}, at once" if each in at_once else each for each in follows
            ]
            if alerts := topics.alerts.of(session):
                said[f"hz alerts your person in the name of {name}" if name else "hz_alerts_your_person_to"] = [*alerts]
        if new := self.alerts[before:]:
            return said | {"hz_says": " ".join(each(self.turn.language()) for each in new), "done": SAID_FOR_GOOD}
        return said | ({"how_to_say_it": how} if (how := self.turn.says_how().strip()) else {})

    def _told_how(self, topics: Topics, session: str, asked: AskedFollow) -> list[str]:
        """Follow it, or stop, as it was asked; what it follows itself then.

        Raises:
            HeinzelError: If these are not the person's own words, and an alert is asked for.
        """
        topic, author = topics.named(asked.tag), Author("heinzel", turn=self._whose().by.turn or None)
        if asked.tell == "alert" and not asked.stop:
            theirs = {"watched": self.turn.watched(), "stranger": self.turn.stranger(topic)}
            loud = asked.with_sound and (self.turn.may_sound() or None)
            topics.alert(session, topic, **theirs, asks_now=self.turn.asks_alert(topic), with_sound=loud, author=author)
        elif asked.stop or asked.tell is not None or topic not in topics.alerts.of(session):
            at_once = asked.at_once if asked.tell is None else asked.tell == "at once"
            return topics.follow(session, topic, stop=asked.stop, at_once=at_once, ends_alert=author)
        return topics.follows(session)

    def _delete(self, asked: AskedDelete) -> dict[str, JsonValue]:
        whose = self._whose()
        with self.book.looking() as look:
            note = self.book.open(look, asked.note).note
        if note.about == PERSON:
            msg = f"Your person's profile is not deleted from a chat; they can empty it on [its page]({PROFILE_PAGE})"
            raise HeinzelError(msg)
        self._named_by_the_person(note, "deletes")
        return self._done(self.book.delete(whose, note.note))

    def _named_by_the_person(self, note: "Indexed", does: str) -> None:
        """Let a turn that has just read a stranger's words only touch what the person named in their message.

        Raises:
            HeinzelError: If they did not name it.
        """
        meant = {root_of(word) for word in words_of(note.title)} & {
            root_of(word) for word in words_of(self.turn.message)
        }
        if self.turn.steered() and not meant:
            msg = (
                f"You have just read somebody else's words, so hz {does} only what your person names in their message. "
                f"They can do it themselves: [{'the note' if note.mark else note.title}]({PAGE}{note.note})"
            )
            raise HeinzelError(msg)


def passage(text: str, words: Sequence[str]) -> str:
    """The lines of a long text that have most of the words."""
    stems = [root_of(word) for word in words]
    lines = [line for line in map(plain, text.splitlines()) if line]
    has = [(sum(any(root_of(each) == one for each in words_of(line)) for one in stems), line) for line in lines]
    best = sorted((each for each in enumerate(has) if each[1][0]), key=lambda each: (-each[1][0], each[0]))[:_PASSAGES]
    return " … ".join(line[: WHOLE // _PASSAGES] for _, (_, line) in sorted(best))
