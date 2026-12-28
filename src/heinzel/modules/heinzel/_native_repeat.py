"""A card on a device keeps itself up to date: when the person's own words say so, and when it ends (ADR 0249).

"Make a widget for my iPhone with …" is the wish to see it as it is each time. So the readings hz has just made for that
card go on without a press: at most two, hourly or slower, never an open address of the web, never one that needs a yes
for its kind of data. Where a stranger's words are in the turn, each free text among the arguments must be the person's
own: else a mail could plant a call for every hour. It ends with the card: on no device, or no device asks any more.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._artifact_word",
    "heinzel.modules.heinzel._native_memory",
    "heinzel.modules.heinzel._native_word",
]

import contextlib
import os
import re
from collections.abc import Collection, Iterator, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, cast

from heinzel.modules.heinzel._artifact_models import Artifact, Page, PageValue
from heinzel.modules.heinzel._artifact_word import said_themselves
from heinzel.modules.heinzel._native_memory import seen_file
from heinzel.modules.heinzel._native_word import wants_it_there
from heinzel.services.core import _jobs_changed
from heinzel.services.core._user_features import users_feature_enabled

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.modules.heinzel._artifact_pages import Word
    from heinzel.modules.heinzel._artifact_reading import Got, Reading

FEATURE: Final = "native_widgets"
"""While this setting is off, nothing is read for a device; it goes on by itself once it is on again."""
MAX_THERE: Final = 2
"""So many readings of one card go on by a typed wish for a device; more wait for the press."""
_HOUR: Final = 3600
_ASKED: Final = timedelta(days=30)
"""No device asked for it for so long: hz stops looking until one asks again."""
_WEB: Final = re.compile(r"(?:web|ui_browser)(?:_|\Z)")
_ADDRESS: Final = re.compile(
    r"\w://|\bwww\.|\S@\S+\.\w|(?:^\s*[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}(?:\s*$|[/:?#]))", re.IGNORECASE
)
"""An address: who is called there hears of it each time, so it waits for the press whatever the tool is called."""
_A_FILE: Final = re.compile(r"[^/:?#@]+\.(?:txt|csv|md|pdf|json|jpe?g|png|docx?|xlsx?|html?)\s*", re.IGNORECASE)
_LONG: Final = 1000
"""A number below it says little; a longer one must be typed."""
_NOTED: Final = timedelta(days=1)
_MOMENT: Final = re.compile(r"\$(?:today|now|hour|days-ago-\d{1,3}|hours-ago-\d{1,3})")


def going_on(  # noqa: PLR0913 - the values of the page, what was read just now, and whose words ask for it
    values: Mapping[str, PageValue],
    looks: "Mapping[str, Got]",
    once: Collection[str],
    reading: "Reading",
    word: "Word",
    *,
    every: int | None,
) -> set[str]:
    """The values hz reads again by itself because the person typed that they want this card on a device."""
    typed = cast("object", word.message)
    if not isinstance(typed, str) or not wants_it_there(typed, marked=word.marked is not False):
        return set()
    there = sum(each.read is not None and each.read.there for each in values.values())
    found = set[str]()
    for name, got in looks.items():
        read = values[name].read
        if read is None or not got.rows or got.once or name in once:
            continue
        if _WEB.match(read.tool) or any(map(_is_address, _said(read.args))):
            continue
        if (every or read.every or _HOUR) < _HOUR or not reading.may_repeat(read):
            continue
        if word.marked is not False and not _is_theirs(read.args, reading.choices(read), typed):
            continue
        if there + len(found) < MAX_THERE:
            found.add(name)
    return found


def _is_address(said: str | float) -> bool:
    return isinstance(said, str) and _ADDRESS.search(said) is not None and _A_FILE.fullmatch(said) is None


def _is_theirs(args: "Mapping[str, JsonValue]", choices: Mapping[str, Collection[str]], typed: str) -> bool:
    """Whether each text in the arguments is a moment of hz, a choice the tool offers, or typed by the person."""

    def theirs(name: str, said: str | float) -> bool:
        if isinstance(said, str):
            return bool(_MOMENT.fullmatch(said)) or said in choices.get(name, ()) or said_themselves(said, typed)
        return abs(said) < _LONG or said_themselves(f"{said:.15g}", typed)

    return all(theirs(name, said) for name, value in args.items() for said in _said(value))


def _said(value: "JsonValue") -> Iterator[str | float]:
    """Each text and each number in it; a number can carry a message out as well as a word.

    Yields:
        One after the other, and the names of what is inside.
    """
    if isinstance(value, str | int | float):
        yield value
    elif isinstance(value, list):
        for each in value:
            yield from _said(each)
    elif isinstance(value, dict):
        for name, each in value.items():
            yield name
            yield from _said(each)


def choices_in(schema: Mapping[str, Any]) -> dict[str, set[str]]:
    """The fixed words each argument of a tool can take, by its name."""
    defined = cast("Mapping[str, Any]", schema.get("$defs") or {})

    def words(part: object, deep: int = 0) -> Iterator[str]:
        if deep > 6 or not isinstance(part, dict):  # noqa: PLR2004 - no schema of hz is that deep
            return
        said = cast("Mapping[str, Any]", part)
        listed = said.get("enum") or ([said["const"]] if "const" in said else [])
        yield from (each for each in listed if isinstance(each, str))
        if isinstance(ref := said.get("$ref"), str):
            yield from words(defined.get(ref.rpartition("/")[2]), deep + 1)
        for each in (*said.get("anyOf", ()), *said.get("oneOf", ()), *said.get("allOf", ()), said.get("items")):
            yield from words(each, deep + 1)

    return {name: set(words(part)) for name, part in cast("Mapping[str, Any]", schema.get("properties") or {}).items()}


def note_asked(state_dir: Path, session: str, artifact_id: str) -> None:
    """Remember, once a day, that a device asked for this card; after a long time without, hz starts to look again."""
    path, now = seen_file(state_dir, session, artifact_id), datetime.now(UTC)
    with contextlib.suppress(OSError):
        last = _asked(path)
        if last is not None and now - last < _NOTED:
            return
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600))
        os.utime(path)
        if last is None or now - last >= _ASKED:
            _jobs_changed.tell(state_dir)


def _asked(path: Path) -> datetime | None:
    with contextlib.suppress(OSError):
        return datetime.fromtimestamp(path.lstat().st_mtime, UTC)
    return None


def as_it_goes_on(state_dir: Path, session: str, artifact: Artifact) -> Artifact:
    """The artifact with only those repeated readings that still count: a card's end with the card or the setting."""
    artifact = while_off(artifact)
    if not isinstance(artifact.shows, Page) or not any(each.read and each.read.there for each in artifact.shows.data):
        return artifact
    if "device" in artifact.places and users_feature_enabled(FEATURE):
        asked = _asked(seen_file(state_dir, session, artifact.artifact_id))
        last = max(filter(None, (asked, artifact.device_at, artifact.made_at)))
        if datetime.now(UTC) - last < _ASKED:
            return artifact
    return stopped(artifact)


def while_off(artifact: Artifact) -> Artifact:
    """While widgets are switched off: a widget with only the readings a rule of its person watches; else as it is.

    A widget is a page that ever came onto a device, by a word or a press and also when it was taken off again, or one
    that hz draws for the devices alone. One that stands on Today, or on top, too, goes on there.
    """
    if not isinstance(page := artifact.shows, Page) or {"today", "top"} & {*artifact.places}:
        return artifact
    drawn_by_hz = not (page.html.strip() or page.script.strip())
    if (artifact.device_at is None and not drawn_by_hz) or users_feature_enabled(FEATURE):
        return artifact
    ruled = {rule.value for rule in page.rules if not rule.asks}
    data = [
        each.model_copy(update={"read": each.read.model_copy(update={"every": None})})
        if each.read is not None and each.name not in ruled
        else each
        for each in page.data
    ]
    return stopped(artifact.model_copy(update={"shows": page.model_copy(update={"data": data})}))


def stopped(artifact: Artifact) -> Artifact:
    """The artifact without the readings that go on only for a device."""
    if not isinstance(page := artifact.shows, Page):
        return artifact
    data = [
        each.model_copy(update={"read": each.read.model_copy(update={"every": None, "there": False, "frozen": ""})})
        if each.read is not None and each.read.there
        else each
        for each in page.data
    ]
    return artifact.model_copy(update={"shows": page.model_copy(update={"data": data})})


__all__ = ["MAX_THERE", "as_it_goes_on", "choices_in", "going_on", "note_asked", "stopped", "while_off"]
