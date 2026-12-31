"""Which place here the trigger of a Heinzel means that knows it by an id of another workspace (ADR 0267).

Kept for each Heinzel apart, so that what one brings changes nothing for another. A note holds the id, what the place
was called there, and the id of the place here; never a point. While there is none here, the trigger goes by the place
of that name as soon as the person names one.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import json
import os
import secrets
from collections.abc import Iterable
from pathlib import Path
from typing import Final, NamedTuple

from pydantic import TypeAdapter

from heinzel.services.core._durable_state import load
from heinzel.spec._moved_places import called
from heinzel.spec._named_places import NamedPlace

_WHAT: Final = "The list of places that go by another id here"


class Noted(NamedTuple):
    """What a trigger calls a place."""

    name: str
    own: str = ""
    """The id of the place here; empty while there is none."""

    def means(self, places: Iterable[NamedPlace]) -> NamedPlace | None:
        """The one of these places it goes by now; None when none is noted or called so."""
        those = [*places]
        return next((each for each in those if each.id == self.own), None) or called(those, self.name)


type Notes = dict[str, dict[str, Noted]]
"""By the id of the Heinzel, and the id its trigger knows the place by."""
_NOTES: Final = TypeAdapter[Notes](Notes)


class MovedIds:
    """The file. Whoever writes holds the lock of the places."""

    def __init__(self, state: Path) -> None:
        """Beside the places, under the state folder `state`."""
        self._path = state / "place" / "moved.json"

    def read(self) -> Notes:
        """All that is noted.

        Raises:
            StateUnreadableError: If it is there and can't be read.
        """
        return load(self._path, _WHAT, _NOTES.validate_json, dict[str, dict[str, Noted]])

    def write(self, notes: Notes) -> None:
        """Keep these instead, if they are others."""
        notes = {heinzel: its for heinzel, its in notes.items() if its}
        if notes == self.read():
            return
        self._path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        new = self._path.with_name(f".{self._path.name}-{secrets.token_hex(4)}.tmp")
        opened = os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        with contextlib.ExitStack() as after:
            after.callback(new.unlink, missing_ok=True)
            with os.fdopen(opened, "w", encoding="utf-8") as file:
                file.write(json.dumps(notes))
            new.replace(self._path)

    def hold(self, places: Iterable[NamedPlace], place: str) -> None:
        """This place gets another name: whoever goes by it because of its name goes by its id from now on."""
        if not (notes := self.read()):
            return
        those = [*places]
        for its in notes.values():
            for at, each in its.items():
                if (meant := each.means(those)) is not None and meant.id == place:
                    its[at] = each._replace(own=place)
        self.write(notes)


__all__ = ["MovedIds", "Noted"]
