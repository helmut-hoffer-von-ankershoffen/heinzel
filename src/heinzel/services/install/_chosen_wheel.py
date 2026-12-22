"""Which release wheel of hz a person chose by hand, so that automatic updates never undo that choice.

Beta and Dev install hz from the release's own wheel, and so may a person, with `hz system update --source`. uv's
receipt looks the same for both, so hz notes each wheel it is told to install and each one it chooses itself. A chosen
one is a pin. hz's own keeps updating itself, also after going back to Stable. A choice is noted before it installs, and
the earlier ones stay noted: when the new one fails, or the process ends, the wheel that is still installed is a pin.

Earlier versions noted neither. Without a note a wheel counts as hz's own while Beta or Dev is followed, as
before, and on Stable only when the updater's saved plan shows that this computer followed Dev; else it stays a pin.
"""

import json
import re
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from heinzel.services.core._durable_state import load
from heinzel.services.core._private_control import private_write
from heinzel.services.install import _receipt_pins
from heinzel.services.install._channels import CANDIDATE_CHANNELS
from heinzel.services.install._receipt_pins import CorePin

NOTE = Path("auto-update/release-wheels.json")
PLAN = Path("web/auto-update.json")
"""The updater's saved plan (`_schedule_plan.FILENAME`; a test checks)."""
KEPT = 10
"""Wheels remembered of each kind: a rollback goes back to an earlier one, which is still hz's own, or a choice."""


@dataclass(frozen=True, slots=True)
class _Notes:
    chosen: str | None = None
    own: tuple[str, ...] = ()
    before: tuple[str, ...] = ()
    """What a person chose before `chosen`; versions from before this field read `chosen` alone."""


def _parse(text: str) -> _Notes:
    data = cast("dict[str, object]", json.loads(text))
    chosen = data.get("chosen")
    return _Notes(chosen if isinstance(chosen, str) else None, _texts(data.get("own")), _texts(data.get("before")))


def _texts(value: object) -> tuple[str, ...]:
    listed = cast("list[object]", value) if isinstance(value, list) else []
    return tuple(item for item in listed if isinstance(item, str))


def _read(state: Path, *, for_change: bool = False) -> _Notes:
    """The notes; before a change that is written back, an unreadable note refuses it (`StateUnreadableError`)."""
    if for_change:
        return load(state / NOTE, "The note of the chosen release wheel", _parse, _Notes)
    try:
        return _parse((state / NOTE).read_text(encoding="utf-8"))
    except (OSError, ValueError, AttributeError):  # no note, or one nobody can read
        return _Notes()


def _write(state: Path, notes: _Notes) -> None:
    private_write(state / NOTE, json.dumps({"chosen": notes.chosen, "own": notes.own, "before": notes.before}))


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
        notes = _read(state, for_change=True)
        earlier = (*notes.before, *([] if notes.chosen is None else [notes.chosen]))
        before = tuple(item for item in earlier if item != url)[-KEPT:]
        _write(state, _Notes(url, tuple(item for item in notes.own if item != url), before))


def note_own(state: Path, source: str) -> None:
    """Note a release wheel hz chose itself, before it is installed.

    Raises:
        HeinzelError: If the state folder is unsafe.
        OSError: If the note can't be written.
    """
    if (url := release_wheel(source)) is not None:
        notes = _read(state, for_change=True)
        own = (*(item for item in notes.own if item != url), url)[-KEPT:]
        before = tuple(item for item in notes.before if item != url)
        _write(state, _Notes(None if notes.chosen == url else notes.chosen, own, before))


def follows(state: Path | None, pin: CorePin | None, channel: str) -> bool:
    """Whether hz is installed from a release's own wheel that hz itself chose, so it is no pin on `channel`."""
    url = None if pin is None or not pin.is_edge else release_wheel(pin.ref or "")
    if url is None:
        return False
    notes = _Notes() if state is None else _read(state)
    if url == notes.chosen or url in notes.before:
        return False
    return url in notes.own or channel in CANDIDATE_CHANNELS or (state is not None and _followed_dev(state))


def _followed_dev(state: Path) -> bool:
    """Whether the updater's saved plan names a release it saw on Dev, as only a computer that followed Dev has."""
    with suppress(OSError, ValueError, AttributeError):
        plan = cast("dict[str, object]", json.loads((state / PLAN).read_text(encoding="utf-8")))
        return isinstance(plan.get("edge_seen"), str)
    return False
