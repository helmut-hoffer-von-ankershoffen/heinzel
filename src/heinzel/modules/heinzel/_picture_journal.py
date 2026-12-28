"""The pictures from the web that hz keeps for a chat, each with where it is from (ADR 0257).

They are files of the chat like any other (`_thing_journal`): they go with it when it is deleted, and one that stands in
no answer goes after 30 days. So they are there after a reload, on another device and when the page is long gone.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._models",
    "heinzel.modules.heinzel._thing_models",
]

from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final
from urllib.parse import urlsplit

from pydantic import TypeAdapter, ValidationError

from heinzel import Config, HeinzelError
from heinzel.modules.heinzel._models import HeinzelSettings
from heinzel.modules.heinzel._picture_models import WebPicture
from heinzel.modules.heinzel._thing_journal import CAME, PICTURED, ThingJournal
from heinzel.modules.heinzel._thing_models import MOST_ABOUT, Thing
from heinzel.spec._outside_files import file_id, file_name

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.modules.heinzel._picture_find import Picture

FOUND: Final = "pictures.found"
"""Where the pictures are from that a turn has fetched."""
_FOUND: Final = TypeAdapter(list[WebPicture])
_MB: Final = 1024**2


def most_mb() -> int:
    """How much the pictures of one chat may take, as the settings have it at this moment; 0 for no pictures."""
    return Config.load(Path.home()).settings(HeinzelSettings, "heinzel").pictures_max_mb


class WebPictures(ThingJournal):
    """The files of a chat, with its pictures from the web."""

    def room(self, most: int) -> int:
        """How many bytes more they may take, of `most` megabytes."""
        return most * _MB - sum(each.bytes for each in self.all() if each.came_from == "web")

    def keep(self, pictures: "Sequence[Picture]", turn: str) -> list[WebPicture]:
        """Keep pictures hz has drawn, in the order they came; the same one again is the one that is there.

        Raises:
            HeinzelError: If they can't be written.
        """
        here = {each.file for each in self.all() if self._path(each).is_file()}
        kept = list[WebPicture]()
        for each in pictures:
            file = file_id("web", self.session, self.digest(each.jpeg))
            said = each.said
            if file not in here:
                self._take(file, each, turn)
                here.add(file)
            about = WebPicture(file=file, width=each.width, height=each.height, source=said.source, words=said.words)
            kept.append(about.model_copy(update={"by": said.by, "licence": said.licence}))
        if kept:
            told: dict[str, JsonValue] = {"pictures": [each.model_dump(mode="json") for each in kept]}
            with self._crud.repository.control_writer(self.session) as writer:
                self._write(writer, FOUND, told, {}, turn=turn)
        return kept

    def _take(self, file: str, picture: "Picture", turn: str) -> None:
        name = file_name(picture.wanted.of or picture.said.words or "picture")
        thing = Thing(
            file=file,
            name=name,
            kind="picture",
            bytes=len(picture.jpeg),
            width=picture.width,
            height=picture.height,
            came_from="web",
            whose=(urlsplit(picture.said.source).hostname or "")[:MOST_ABOUT],
            came_at=datetime.now(UTC),
        )
        self.has_room(thing.bytes, name)
        try:
            self._store(self._path(thing), picture.jpeg)
        except OSError as exc:
            msg = "hz could not write the pictures on this computer's disk"
            raise HeinzelError(msg) from exc
        with self._crud.repository.control_writer(self.session) as writer:
            self._write(writer, CAME, thing.model_dump(mode="json", exclude={"came_at"}), {"file": file}, turn=turn)

    def known(self, turn: str | None = None) -> dict[str, WebPicture]:
        """Where each picture is from; `turn`: only those this one has fetched."""
        found = dict[str, WebPicture]()
        for event in self._events():
            if event.kind != FOUND or (turn is not None and event.turn != turn):
                continue
            try:
                pictures = _FOUND.validate_python(self._body(event).get("pictures", []))
            except ValidationError:
                continue
            found |= {each.file: each for each in pictures}
        return found

    def shown(self, files: Iterable[str], turn: str) -> None:
        """Keep these as long as the chat: they stand in an answer."""
        if stays := [*files]:
            with self._crud.repository.control_writer(self.session) as writer:
                writer.append(PICTURED, turn=turn, data={"things": [*stays]})


__all__ = ["FOUND", "WebPictures", "most_mb"]
