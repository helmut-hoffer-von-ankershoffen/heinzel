"""What the tool `widget` does for the person's iPhone, iPad and Mac: the look, the place, and what to say (ADR 0249).

Whatever comes onto a device was asked for by the person in this very message, or they press for it on the card. A
design is held against made-up values of the same shape before it is kept, so that nothing of the person's own data
comes back to the model in what it hears of a mistake.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._artifact_journal",
    "heinzel.modules.heinzel._artifact_memory",
    "heinzel.modules.heinzel._native_card",
    "heinzel.modules.heinzel._native_faces",
    "heinzel.modules.heinzel._native_fill",
    "heinzel.modules.heinzel._native_memory",
    "heinzel.modules.heinzel._native_open",
    "heinzel.modules.heinzel._native_pictures",
    "heinzel.modules.heinzel._native_sources",
    "heinzel.modules.heinzel._native_tree",
]

import contextlib
import json
import re
import sys
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Final, cast, get_args

from pydantic import ConfigDict, Field, JsonValue, ValidationError, model_validator

from heinzel import HeinzelError
from heinzel.modules.heinzel._artifact_journal import Kept
from heinzel.modules.heinzel._artifact_memory import recall
from heinzel.modules.heinzel._artifact_models import Artifact, Given, Page, PageValue, Place, Row, Shows, Waiting
from heinzel.modules.heinzel._artifact_pages import DataWish, slug_of
from heinzel.modules.heinzel._native_card import Cards, check_design, looks_german
from heinzel.modules.heinzel._native_faces import TICKED
from heinzel.modules.heinzel._native_fill import Source, number_of
from heinzel.modules.heinzel._native_memory import remembered, said_of
from heinzel.modules.heinzel._native_models import FACES, Face, Memory, Native, Paint
from heinzel.modules.heinzel._native_open import OpenWords
from heinzel.modules.heinzel._native_pictures import Pictures
from heinzel.modules.heinzel._native_sources import NAMES, Values, given_rows, hides
from heinzel.modules.heinzel._native_tree import TreeError
from heinzel.services.core._nobody_paired import nobody_paired
from heinzel.services.core._user_features import users_feature_enabled
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

    from heinzel.kernel import Kernel
    from heinzel.modules.heinzel._artifact_pages import Made, Word
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.spec._private_data import DataRights

FEATURE: Final = "native_widgets"
ON: Final = "device"
OFF: Final = "off-device"
MAX_TRIES: Final = 3
"""So often in a turn a design may be mended; then hz's own faces stand there."""
_VALUES: Final = frozenset({"do", "widget", "why", "value", "lines", "place", "size", "move", "every"})
"""What a change may say without being another look: new values, and where it stands in hz."""
PLACE: Final = (
    " device: a native widget on their iPhone, iPad, Home Screen (Home-Bildschirm), Lock Screen or the Mac's desktop. "
    "No html and no shows for it: only data, one entry for each thing they want on it, each by the tool that reads it, "
    "its name the heading over it, as one writes it: “Next to go out”, “Nächster Versand”; "
    "{name: waiting, tool: waiting} is how many cards wait for them, and a tap on it opens the first. hz draws all of "
    "it on one widget. off-device: no longer there."
)
_LOOK: Final = (
    "Only for device, and mostly left out: hz draws every widget well itself, a page from its data alone. "
    "paint: another colour, like [{value: “merged.count”, below: 2, color: “bad”}], colours good, warn, bad, accent. "
    "memory: numbers with a plus button on the widget itself, like {glasses: {goal: 8, anew: “day”, label: "
    "“Glasses”}}; then no shows is needed. "
    "goals: {merged: 10}: a ring that fills up to 10, with the number in it. "
    "zero: {merged: “Nothing merged yet”}: these words instead of a large 0. "
    "ticks: true: each row of the list can be ticked off there. "
    "For a custom design first read skill make-a-native-widget. Include both small and medium. A photo in Files "
    'needs {is: "picture", file: "path in Files", words: "description"} in each, never a URL or HTML.'
)
_PUT: Final = (
    "It is on their devices now: where a widget of hz stands already it can be chosen there. Who has none yet holds "
    "the Home Screen (on the Mac: right-click the desktop), takes Edit, then Add Widget, and chooses hz."
)
_UNPAIRED: Final = (
    "It is ready for their devices, but none is paired with this app yet, so say that no iPhone, iPad or other "
    "computer shows it now: it needs the Heinzel app there first, paired with this one. Then it can be chosen there."
)
_THIS_MAC: Final = (
    "Only the Heinzel app on this Mac needs no pairing: who has it right-clicks the desktop, takes Edit Widgets and "
    "chooses hz."
)
_THERE: Final = "It is on their devices now and shows what was read. "
_RENEWS: Final = (
    "It renews itself only from when your person says Yes on the card below your answer; tell them so, and never that "
    "a press brings it to the device. What waits"
)
_TAP: Final = "A tap on the number opens the card that has waited longest."
_NOT_THERE: Final = (
    "Your person named their own device in this message, and this would not come there. Say it again with "
    "place=device and without html: a countdown, a list or one value with its shows, anything else with only data, one "
    "entry for each thing they want on it, each by the tool that reads it, and "
    "{name: waiting, tool: waiting} for how many cards wait for them. hz draws the widget. Only if they want it in the "
    "chat or on Today and nowhere else, say this again as it is"
)
_HERE_TOO: Final = re.compile(
    r"\b(?:in\s+(?:the|this|our|den|diesen|unseren)\s+chat|im\s+chat|on\s+(?:the\s+)?(?-i:Today)|auf\s+(?-i:Heute)"
    r"|here|hier)\b",
    re.IGNORECASE,
)
"""They name a place of hz as well, so hz can't tell what belongs where."""
_TWO: Final = re.compile(
    r"\b(?:two|three|both|another|second|widgets|zwei|drei|beide\w*|noch\s+e[i]n\w*|zweite\w*)\b", re.IGNORECASE
)
_TYPED: Final = (
    "These rows are not in your person's message. If a tool of yours gave you them, name it in data with tool, args "
    "and pick and leave rows out: then hz reads it itself and keeps it up to date. Only if no tool did, say it again so"
)
_OFFERED: Final = (
    "It is not on their devices yet: below your answer is what it will look like, with a button “Put it on your "
    "devices” for your person to press. Say so."
)
_NOT_ASKED: Final = (
    "It stands on their devices, so its look changes only when your person asks for it in their message and says "
    "“widget” or its name. Tell them what you would change, and wait"
)
_NO_HANDS: Final = "Widgets for their devices can't be made here"
_MADE_UP: Final[dict[str, list[Row]]] = {
    "notes": [{"text": "Call the garden shop", "detail": "", "at": "Mon", "value": 3}] * 3,
    "dates": [
        {
            "text": "Lunch in the park",
            "when": "Mon 21, 12:30",
            "day": "21",
            "start": "2027-01-21T12:30:00+00:00",
            "end": "2027-01-21T13:30:00+00:00",
        }
    ]
    * 3,
    "report": [{"text": "All is well today, and there is nothing to do."}] * 3,
    "file": [{"text": "Milk, bread and apples"}] * 3,
    "waiting": [{"count": 3, "first": "Berry"}],
}
_DAYS: Final = re.compile(r"\d{4}-\d{2}-\d{2}")
_TICK: Final = re.compile(
    r"\b(?:tick\w*|(?:check|cross)\s+(?:\w+\s+)?off|abhak\w*|abzuhaken|hak\w*\b.*\bab)\b", re.IGNORECASE
)
"""“that I can tick off there”: hz takes it from what the person typed, for a small model forgets it."""
_BAR: Final = re.compile(r"<hz-progress\b([^>]*)>", re.IGNORECASE)
_FIELD: Final = re.compile(r"\b(data|value|max)\s*=\s*[\"']?([\w.-]+)")
_NAME: Final = re.compile(r"[a-zA-Z][\w]{0,60}")
_LETTER: Final = re.compile(r"[^\W\d_]")
_DIGIT: Final = re.compile(r"\d")


def _is_a_counter(said: object) -> bool:
    cell: Mapping[str, object] = cast("Mapping[str, object]", said) if isinstance(said, dict) else {}
    return bool(cell) and set(cell) <= set(Memory.model_fields)


class NativeWish(BaseModel):
    """What the tool was told of the look on the devices."""

    model_config = ConfigDict(extra="forbid")

    faces: dict[Face, JsonValue] = Field(default_factory=dict[Face, JsonValue])
    memory: dict[str, Memory] | None = None
    paint: list[Paint] | None = None
    goals: dict[str, float] | None = None
    zero: dict[str, str] | None = None
    ticks: bool | None = None

    @model_validator(mode="before")
    @classmethod
    def _sizes_beside(cls, said: object) -> object:
        """The sizes stand beside the rest, and a small model writes the whole now and then as text."""
        if isinstance(said, str):
            with contextlib.suppress(ValueError):
                said = json.loads(said)
        if not isinstance(said, dict):
            return said
        named = dict(cast("Mapping[str, object]", said))
        faces = named.pop("faces", None)
        sizes = {size: named.pop(size) for size in FACES if named.get(size) is not None}
        cells = {name: each for name, each in named.items() if name not in cls.model_fields and _is_a_counter(each)}
        if cells:  # {water: {goal: 8}} without the word memory around it
            memory = named.get("memory")
            named = {name: each for name, each in named.items() if name not in cells}
            named["memory"] = {**(cast("Mapping[str, object]", memory) if isinstance(memory, dict) else {}), **cells}
        given: Mapping[str, object] = cast("Mapping[str, object]", faces) if isinstance(faces, dict) else {}
        every: dict[str, object] = {**given, **{str(size): each for size, each in sizes.items()}}
        return {**named, "faces": every}


def wish_of(said: object) -> NativeWish | None:
    """The wish as it was said; None when it says nothing.

    Raises:
        HeinzelError: If it doesn't fit; one line for the model.
    """
    if said is None:
        return None
    try:
        return NativeWish.model_validate(said)
    except ValidationError as exc:
        first = exc.errors()[0]
        at = ".".join(str(each) for each in first["loc"])
        takes = f"paint, memory, goals, zero, ticks, {', '.join(FACES)}"
        msg = f"native{'.' if at else ''}{at}: {first['msg']}. It takes {takes}"
        raise HeinzelError(msg) from None


def _by_name(value: str) -> str:
    """“Nächste.count” as hz keeps the value: only its name is another."""
    name, dot, column = value.partition(".")
    return f"{slug_of(name)}{dot}{column}"


def with_waiting(native: list[object], data: list[DataWish] | None) -> list[DataWish] | None:
    """A design may name `waiting` without more words: hz knows itself how many cards wait.

    A counter that is named among the values too is nothing to read: its number is what the buttons count.
    """
    with contextlib.suppress(HeinzelError):  # what is wrong in it is said where the look is made
        said = wish_of(native[0])
        counted = set(said.memory or {}) if said is not None else set[str]()
        data = [each for each in data if each.tool or each.rows or each.name not in counted] if data else data
    if not re.search(r"\bwaiting\.(?:count|first)", json.dumps(native)):
        return data
    known = data or []
    return (
        known if any(each.name == "waiting" for each in known) else [*known, DataWish(name="waiting", tool="waiting")]
    )


def schema_of_native() -> "dict[str, JsonValue]":
    """How the model sees it; the parts of a design stand in the skill, for every turn pays for these words."""
    return {"type": "object", "description": _LOOK}


def masked(rows: list[Row]) -> list[Row]:
    """The same rows with other words and numbers: as long, and nothing of what they said."""

    def other(value: object) -> str | float | int | bool | None:
        if value is None or isinstance(value, bool):
            return value
        if isinstance(value, int | float):
            return float(_DIGIT.sub("8", f"{value:g}")) if abs(value) < 1e9 else 888_888_888  # noqa: PLR2004
        said = str(value)
        if _DAYS.match(said):
            return "2027-01-21" if len(said) == 10 else "2027-01-21T12:30:00+00:00"  # noqa: PLR2004
        return _DIGIT.sub("8", _LETTER.sub("a", said))

    return [{name: other(value) for name, value in row.items()} for row in rows]


class NativeTools:
    """What one turn does with the looks on the devices."""

    def __init__(
        self, kernel: "Kernel | None", crud: "SessionCrud", session: str, rights: "DataRights | None" = None
    ) -> None:
        """Keep the workspace, the store, whose they are, and what this turn may read and has read."""
        self._kernel, self._crud, self._session, self._rights = kernel, crud, session, rights
        self._tries, self._asked = 0, False
        self._put: Artifact | None = None
        self._open = OpenWords(kernel, crud, session, rights)
        self._called = dict[str, str]()

    def begin(self, word: "Word", data: list[DataWish] | None) -> "Word":
        """Before the tool does anything: whose words are in the turn, and what the values are called.

        Raises:
            HeinzelError: If two values have one name.
        """
        self._open.begin(word)
        names = [each.name for each in data or []]
        if twice := next((name for name in names if names.count(name) > 1), None):
            msg = f"Two values are called {twice}: give each a name of its own"
            raise HeinzelError(msg)
        self._called = {each.name: each.called for each in data or []}
        return word

    def asks_a_plugin(self, data: list[DataWish] | None, heard: "Callable[[], None]") -> None:
        """Before a plugin is asked: also the names of its fields and what goes wrong there are a stranger's words."""
        if self._open.asks_a_plugin(each.tool for each in data or [] if each.tool):
            heard()

    @property
    def offered(self) -> bool:
        """Whether this hz has them at all."""
        return self._kernel is not None and users_feature_enabled(FEATURE)

    def meant(self, place: str | None, native: object) -> bool:
        """Whether a wish is for the devices.

        Raises:
            HeinzelError: If this hz has none.
        """
        if place not in {ON, OFF} and native is None:
            return False
        if not self.offered:
            raise HeinzelError(_NO_HANDS)
        return place != OFF

    @staticmethod
    def places(place: str | None, now: list[Place], word: "Word") -> list[Place]:
        """Where it stands then: on the devices only by the person's word of this message, else offered below."""
        if place == OFF:
            return [each for each in now if each != ON]
        there: set[Place] = {*now, "chat"}
        if word.may_stand(ON):
            there.add(ON)
        return [each for each in get_args(Place) if each in there]

    def look(
        self, said: NativeWish | None, before: Artifact | None, title: str, word: "Word", html: str | None = None
    ) -> Native:
        """The look after this wish, on top of the one before: sizes, memory and colours each for themselves."""
        old = before.native if before is not None and before.native is not None else None
        named: dict[str, Any] = {}
        goals = {name: float(aim) for aim, name in _aims(html or "")}
        ticks = (said.ticks if said is not None else None) or _TICK.search(word.message) is not None
        if goals or (said is not None and said.goals):
            theirs = (said.goals if said is not None else None) or {}
            named["goals"] = {**goals, **{slug_of(name): aim for name, aim in theirs.items()}}
        if said is not None:
            if said.zero is not None:
                named["zero"] = {slug_of(name): " ".join(words.split())[:60] for name, words in said.zero.items()}
            if said.faces:
                named["faces"] = {**(old.faces if old else {}), **said.faces}
            named |= {
                name: value for name, value in (("memory", said.memory), ("paint", said.paint)) if value is not None
            }
        if old is None:
            named["german"] = looks_german(word.message) or looks_german(title)
        if ticks:
            named["ticks"] = True
            named["memory"] = {**(named.get("memory") or (old.memory if old else {})), TICKED: Memory()}
        new = Native.model_validate((old.model_dump() if old else {}) | named)
        written = json.dumps(new.faces, ensure_ascii=False)
        typed = [*(old.typed if old else []), *word.addresses()]
        return new.model_copy(update={"typed": [each for each in dict.fromkeys(typed) if f'"{each}"' in written][:8]})

    def noted(self, native: Native | None, before: Kept | None, made: "Made | None", word: "Word") -> Native | None:
        """The look with a note whether its words can repeat private data; whatever hz can't tell, they can.

        It is taken after the readings of the widget itself, and once more whenever something of the widget is another.
        """
        if native is None:
            return None
        looks = made.looks.values() if made is not None else ()
        read = getattr(self._rights, "has_read", lambda: True)()  # an older hz in memory can't tell
        open_words = self._open.none_private(word, made)
        clean = (
            read is False
            and open_words
            and not any(each.private for each in looks)
            and (before is None or not hides(before))
        )
        labels = {name: said for name, said in {**native.labels, **self._called}.items() if said}
        return native.model_copy(update={"clean": clean, "labels": labels})

    def heard(self, kept: Kept) -> None:
        """The turn hears the words of a widget; when it hides private ones, it has read private data then."""
        self._open.shown(clean=not hides(kept) and kept.artifact.native is not None and kept.artifact.native.clean)
        there = kept.artifact.native is not None or ON in kept.artifact.places
        if there and self._rights is not None and hides(kept):
            self._rights.note_read("heard")

    def _place_of(self, place: str | None, native: object, word: "Word", *, html: bool) -> str | None:
        """Where it shall stand: the person's own words for their device count more than what the model made of them."""
        if native is not None or place in {ON, OFF} or not self.offered or not word.may_stand(ON):
            return place
        return place if html or _HERE_TOO.search(word.message) else ON

    @staticmethod
    def is_bare(native: Native, shows: str | None, data: list[DataWish] | None) -> bool:
        """Whether hz draws it from its values and counters alone; a counter told as a value of 0 is a counter."""
        return shows in {None, "page"} or data is not None or (shows == "value" and bool(set(native.memory) - {TICKED}))

    def place_of_new(
        self, place: str | None, native: object, data: list[DataWish] | None, word: "Word", *, html: str | None
    ) -> str | None:
        """Where a new one shall stand, after what a small model often misses was said once in the turn."""
        self._belongs(word)
        place = self._place_of(place, native, word, html=bool(html and not data))
        self.ask_back(place, native, data, word)
        return place

    def _belongs(self, word: "Word") -> None:
        """A second new widget for the same sentence mostly belongs onto the first one; say so once.

        Raises:
            HeinzelError: If one went onto their devices in this turn, and they did not ask for two.
        """
        first, self._put = self._put, None
        if first is not None and word.may_stand(ON) and not _TWO.search(word.message):
            msg = (
                f"{first.artifact_id}, “{first.title}”, went onto their devices in this turn, and one widget shows "
                f"several things: do=change, widget={first.artifact_id}, data=[only what is new], without html. "
                "Only if they asked for two, say make again"
            )
            raise HeinzelError(msg)

    def ask_back(self, place: str | None, native: object, data: list[DataWish] | None, word: "Word") -> None:
        """Say once in a turn what a small model often misses of a wish for a device.

        Raises:
            HeinzelError: If it would not come there, or holds rows nobody typed.
        """
        if self._asked or not self.offered or place == OFF or not word.may_stand(ON):
            return
        said = _NOT_THERE if place != ON and native is None else ""
        typed = " ".join(word.message.split()).casefold()
        cells = [cell for each in data or [] for row in each.rows or [] for cell in row.values()]
        if any(isinstance(cell, str) and " ".join(cell.split()).casefold() not in typed for cell in cells):
            said = said or _TYPED
        if said:
            self._asked = True
            raise HeinzelError(said)

    def may_change(self, meant: Artifact, said: set[str], word: "Word", native: NativeWish | None = None) -> None:
        """What stands on a device gets another look only by the person's word; new values are none.

        Raises:
            HeinzelError: If nobody asked for it; the text is for the model.
        """
        if ON not in meant.places or not (more := said - _VALUES):
            return
        painted = more == {"native"} and native is not None and native.model_fields_set <= {"paint", "faces"}
        if not word.may_change_there(meant.title, colours=painted and native is not None and not native.faces):
            raise HeinzelError(_NOT_ASKED)

    def checked(self, artifact: Artifact, made: "Made | None", *, repeats: bool) -> tuple[Artifact, str]:
        """The artifact with a look that holds, and what to say when hz had to take its own.

        Raises:
            HeinzelError: If something of the design doesn't hold; one line for the model to mend it.
        """
        native = artifact.native
        if native is None or self._kernel is None or not (native.faces or native.paint):
            return artifact, ""
        values = Values(self._sources(artifact, made), foreign=repeats)
        meant = [
            each.model_copy(update={"value": _meant(_by_name(each.value), values.sources)}) for each in native.paint
        ]
        native = native.model_copy(update={"paint": meant})
        artifact = artifact.model_copy(update={"native": native})
        try:
            check_design(artifact, values, repeats=repeats, stamp=Pictures(self._kernel).stamp)
        except TreeError as exc:
            self._tries += 1
            if self._tries < MAX_TRIES:
                msg = f"The look doesn't hold, so nothing was kept. {exc}. Mend this and say the whole again"
                raise HeinzelError(msg) from None
            known = {name for name, each in values.sources.items() for name in (name, *_named(name, each))}
            keeps = [each for each in native.paint if each.value in known | native.memory.keys()]
            plain = native.model_copy(update={"faces": {}, "paint": keeps})
            return artifact.model_copy(
                update={"native": plain}
            ), f"Your look did not hold ({exc}), so hz draws it itself."
        return artifact, ""

    def _sources(self, artifact: Artifact, made: "Made | None") -> dict[str, Source]:
        """Values of the right shape: what the Heinzel wrote itself as it is, everything else made up."""
        shows = artifact.shows
        if isinstance(shows, Page):
            return {each.name: self._of_a_page(artifact, each, made) for each in shows.data}
        if isinstance(shows, Given):
            return {NAMES[shows.kind]: Source(given_rows(shows), private=False)}
        name = NAMES.get(shows.kind)
        return {name: _made_up(shows)} if name is not None else {}

    def _of_a_page(self, artifact: Artifact, value: PageValue, made: "Made | None") -> Source:
        if value.own is not None:
            return _made_up(value.own)
        if value.rows is not None:
            return Source(value.rows, private=False)
        got = made.looks.get(value.name) if made is not None else None
        if got is not None:
            return Source(masked(got.rows), private=got.private)
        assert self._kernel is not None  # noqa: S101 - `checked` has looked
        held = recall(self._kernel.settings.state_dir, artifact.artifact_id).values.get(value.name)
        return Source(masked(held.rows), private=held.private) if held is not None else Source([], private=True)

    def stands(self, artifact: Artifact, before: list[Place], place: str | None) -> list[str]:
        """What to tell the person of their devices, for the model."""
        if place == OFF:
            return ["It is off their devices now; a widget there is empty at its next look."]
        if ON in artifact.places:
            self._put = artifact if ON not in before else self._put
            said = [_PUT] if ON not in before else ["Their devices show it at their next look, mostly in minutes."]
            if self._nobody():
                mac: list[str] = [_THIS_MAC] if sys.platform == "darwin" else []
                said = [_UNPAIRED, *mac]
            return [*said, _TAP] if _counts_what_waits(artifact) else said
        return [_OFFERED] if artifact.native is not None and place == ON else []

    def waits(self) -> str:
        """What stands before the cards that have to be pressed before it renews itself."""
        return _RENEWS if self._nobody() else _THERE + _RENEWS

    def _nobody(self) -> bool:
        """Whether no device is paired, so that none can show it."""
        return self._kernel is not None and nobody_paired(self._kernel.settings.state_dir)

    def read(self, kept: Kept) -> tuple[str, bool]:
        """The look and what its buttons counted, for `read`; and whether something on the card is private."""
        artifact, native = kept.artifact, kept.artifact.native
        if native is None or self._kernel is None:
            return "", False
        said = native.model_dump(
            mode="json", include={"memory", "paint", "goals", "ticks"}, exclude_defaults=True
        ) | dict(native.faces)
        parts = [f"native: {json.dumps(said, ensure_ascii=False)}"]
        private = True
        with contextlib.suppress(HeinzelError, OSError):
            private = Cards(self._kernel, self._crud).made(self._session, "", kept).card.private
        memory = remembered(self._kernel.settings.state_dir, self._session, artifact.artifact_id)
        if counted := said_of(memory, native.memory, datetime.now(UTC)):
            parts.append(f"Its buttons counted, as data: {counted}")
            if private and self._rights is not None:
                self._rights.note_read("heard")
        return "\n".join(parts), private and bool(native.memory)


def _aims(html: str) -> list[tuple[str, str]]:
    """What a page would fill up to: the bars in it, as goals by the name of their value."""
    found = list[tuple[str, str]]()
    for each in _BAR.findall(html):
        fields = dict(_FIELD.findall(each))
        name = fields.get("data") or fields.get("value", "")
        if _NAME.fullmatch(name) and number_of(fields.get("max", "")):
            found.append((fields["max"], name))
    return found


def _counts_what_waits(artifact: Artifact) -> bool:
    shows = artifact.shows
    return isinstance(shows, Waiting) or (
        isinstance(shows, Page) and any(isinstance(each.own, Waiting) for each in shows.data)
    )


def _meant(value: str, sources: dict[str, Source]) -> str:
    """The number a colour hangs on: with one source, or one number in it, a wrong name still says which is meant."""
    name = value.partition(".")[0]
    if name not in sources and len(sources) == 1 and "." in value:
        name = next(iter(sources))
    rows: Sequence[Row] = sources[name].rows if name in sources else []
    if not rows or value in {f"{name}.{each}" for each in rows[-1]}:
        return value
    numbers = [each for each in rows[-1] if any(number_of(row.get(each)) is not None for row in rows)]
    return f"{name}.{numbers[0]}" if len(numbers) == 1 else value


def _named(name: str, source: Source) -> list[str]:
    return [f"{name}.{each}" for each in source.rows[-1]] if source.rows else []


def _made_up(shows: Shows) -> Source:
    counts = isinstance(shows, Waiting)
    rows = _MADE_UP.get(shows.kind, [])
    return Source(list(rows), private=not counts, hidden=frozenset({"first"}) if counts else frozenset())


def native_in_words(native: Native | None) -> str:
    """What there is of a look, in a few words."""
    if native is None:
        return ""
    parts = [f"a look of its own for {', '.join(native.faces)}"] if native.faces else []
    parts += [f"a ring for {', '.join(native.goals)}"] if native.goals else []
    parts += ["rows to tick off"] if native.ticks else []
    parts += [f"buttons for {', '.join(native.memory)}"] if native.memory else []
    parts += [f"{len(native.paint)} colour{'s' if len(native.paint) > 1 else ''} by a number"] if native.paint else []
    return ", ".join(parts)


__all__ = [
    "FEATURE",
    "OFF",
    "ON",
    "PLACE",
    "NativeTools",
    "NativeWish",
    "masked",
    "native_in_words",
    "schema_of_native",
    "wish_of",
    "with_waiting",
]
