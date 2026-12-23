"""Which release wheel of hz a person chose by hand, so that automatic updates never undo that choice.

Beta and Dev install hz from the release's own wheel, and so may a person, with `hz system update --source`. uv's
receipt looks the same for both, so hz notes each wheel it is told to install and each one it chooses itself. A chosen
one is a pin. hz's own keeps updating itself, also after going back to Stable. A choice is noted before it installs, and
the earlier ones stay noted: when the new one fails, or the process ends, the wheel that is still installed is a pin.

Earlier versions noted neither. Without a note a wheel counts as hz's own while Beta or Dev is followed, as
before, and on Stable only when the updater's saved plan shows that this computer followed Dev; else it stays a pin.

Only a missing note is no note. While it can't be read, and after a damaged one was set aside, a wheel that the notes
don't name counts as chosen: hz can't tell (`unsure`), so no automatic update replaces it. `hz system update` by hand
ends that (`start_again`).
"""

import json
import re
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from heinzel.services.core._durable_state import StateUnreadableError, load, set_aside
from heinzel.services.core._private_control import private_write
from heinzel.services.install import _receipt_pins
from heinzel.services.install._channels import CANDIDATE_CHANNELS
from heinzel.services.install._receipt_pins import CorePin

NOTE = Path("auto-update/release-wheels.json")
PLAN = Path("web/auto-update.json")
"""The updater's saved plan (`_schedule_plan.FILENAME`; a test checks)."""
KEPT = 10
"""Wheels remembered of each kind: a rollback goes back to an earlier one, which is still hz's own, or a choice."""
WHAT = "The note of the chosen release wheel"
UNSURE = (
    "hz can't read whether you chose the installed release yourself, so it counts as your choice and no automatic "
    "update replaces it. To choose again, run `hz system update`: it says what it replaces, and hz updates itself from "
    "then on."
)
"""What Settings and the doctor say while nobody can tell (`unsure`)."""


@dataclass(frozen=True, slots=True)
class _Notes:
    chosen: str | None = None
    own: tuple[str, ...] = ()
    before: tuple[str, ...] = ()
    """What a person chose before `chosen`; versions from before this field read `chosen` alone."""
    lost: bool = False
    """Earlier notes can't be read: a wheel these don't name may be a choice."""

    def names(self, url: str) -> bool:
        """Whether these say who chose the wheel."""
        return url == self.chosen or url in self.own or url in self.before


def _parse(text: str) -> _Notes:
    data = cast("dict[str, object]", json.loads(text))
    chosen = data.get("chosen")
    if not isinstance(chosen, str | None):
        msg = "the chosen wheel is no text"
        raise TypeError(msg)
    return _Notes(chosen, _texts(data.get("own", [])), _texts(data.get("before", [])), data.get("lost") is True)


def _texts(value: object) -> tuple[str, ...]:
    listed = cast("list[object]", value) if isinstance(value, list) else [None]
    if not all(isinstance(item, str) for item in listed):
        msg = "the wheels are no list of texts"
        raise TypeError(msg)
    return tuple(cast("list[str]", listed))


def _read(state: Path) -> _Notes:
    """The notes; one that can't be read or parsed counts as lost, only a missing one as empty."""
    try:
        return _parse((state / NOTE).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return _Notes()
    except (OSError, ValueError, TypeError, AttributeError, RecursionError):
        return _Notes(lost=True)


def _for_change(state: Path) -> _Notes:
    """The notes before a change that is written back; a damaged one is kept beside and stays known as lost.

    Raises:
        StateUnreadableError: If the note can't be read; nothing may be written over it then.
    """
    note = state / NOTE
    return load(note, WHAT, _parse, lambda: _Notes(lost=note.exists()))


def _write(state: Path, notes: _Notes) -> None:
    saved = {"chosen": notes.chosen, "own": notes.own, "before": notes.before} | ({"lost": True} if notes.lost else {})
    private_write(state / NOTE, json.dumps(saved))


def release_wheel(source: str) -> str | None:
    """The release wheel's address in a requirement or URL, without its digest; None for any other source."""
    url = re.split(r"\s*@\s*(?=[a-z][a-z0-9+.-]*://)", source, maxsplit=1)[-1].strip().partition("#")[0]
    return url if url.startswith((_receipt_pins.EDGE_WHEEL_PREFIX, _receipt_pins.RELEASE_WHEEL_PREFIX)) else None


def note_chosen(state: Path, source: str) -> None:
    """Note, before it is installed, that a person named this release wheel; any other source needs no note.

    Raises:
        HeinzelError: If the state folder is unsafe; nothing was installed then, so no choice is lost unseen.
        OSError: If the note can't be written.
    """
    if (url := release_wheel(source)) is not None:
        notes = _for_change(state)
        earlier = (*notes.before, *([] if notes.chosen is None else [notes.chosen]))
        before = tuple(item for item in earlier if item != url)[-KEPT:]
        _write(state, _Notes(url, tuple(item for item in notes.own if item != url), before, notes.lost))


def note_own(state: Path, source: str) -> None:
    """Note a release wheel hz chose itself, before it is installed.

    Raises:
        HeinzelError: If the state folder is unsafe.
        OSError: If the note can't be written.
    """
    if (url := release_wheel(source)) is not None:
        notes = _for_change(state)
        own = (*(item for item in notes.own if item != url), url)[-KEPT:]
        before = tuple(item for item in notes.before if item != url)
        _write(state, _Notes(None if notes.chosen == url else notes.chosen, own, before, notes.lost))


def follows(state: Path | None, pin: CorePin | None, channel: str) -> bool:
    """Whether hz is installed from a release's own wheel that hz itself chose, so it is no pin on `channel`."""
    if (url := _installed_wheel(pin)) is None:
        return False
    notes = _Notes() if state is None else _read(state)
    if notes.names(url) or notes.lost:
        return url in notes.own
    return channel in CANDIDATE_CHANNELS or (state is not None and _followed_dev(state))


def unsure(state: Path | None, pin: CorePin | None) -> bool:
    """Whether hz is installed from a release's own wheel and can't tell any more who chose it (`UNSURE`)."""
    if state is None or (url := _installed_wheel(pin)) is None:
        return False
    notes = _read(state)
    return notes.lost and not notes.names(url)


def start_again(state: Path, pin: CorePin | None) -> None:
    """After `hz system update` by hand: where hz couldn't tell who chose the wheel, it is hz's own from here on.

    The note that can't be read stays beside the new one. A choice the notes do name stays one.

    Raises:
        StateUnreadableError: If the note can be neither read nor put aside.
        HeinzelError: If the state folder is unsafe.
        OSError: If the note can't be written.
    """
    url = _installed_wheel(pin)
    if not _read(state).lost or (url is not None and not unsure(state, pin)):
        return
    try:
        notes = _for_change(state)
    except StateUnreadableError:
        if set_aside(state / NOTE, WHAT) is None:
            raise
        notes = _Notes()
    own = (*notes.own, *([] if url is None else [url]))[-KEPT:]
    _write(state, _Notes(notes.chosen, own, notes.before))


def _installed_wheel(pin: CorePin | None) -> str | None:
    return None if pin is None or not pin.is_edge else release_wheel(pin.ref or "")


def _followed_dev(state: Path) -> bool:
    """Whether the updater's saved plan names a release it saw on Dev, as only a computer that followed Dev has."""
    with suppress(OSError, ValueError, AttributeError):
        plan = cast("dict[str, object]", json.loads((state / PLAN).read_text(encoding="utf-8")))
        return isinstance(plan.get("edge_seen"), str)
    return False
