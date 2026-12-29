"""The tools with which a Heinzel works on pictures and makes files (ADR 0236).

`picture_change` does a list of steps with a picture in one call. The picture itself is never changed: the result is a
file of its own, and the Heinzel gets it back to look at before it says that it is done.

`file_make` makes a file of what the Heinzel writes, changes one, or brings an earlier version back.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
    "heinzel.modules.heinzel._make_place",
    "heinzel.modules.heinzel._thing_journal",
    "heinzel.modules.heinzel._thing_models",
]

import json
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Final, Literal, cast

from pydantic import BeforeValidator, ConfigDict, Field, JsonValue, PrivateAttr, ValidationError

from heinzel import CurrentUser, HeinzelError
from heinzel.modules.heinzel import _make_fence as fence
from heinzel.modules.heinzel import _make_file as files
from heinzel.modules.heinzel._make_place import Places, Saved, Source, name_for
from heinzel.modules.heinzel._thing_fence import Opens, can_open
from heinzel.modules.heinzel._thing_journal import told_by_its_bytes
from heinzel.modules.heinzel._thing_models import LOOKS, switched_on
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._thing_tools import Things

PICTURE: Final = "picture_change"
FILE: Final = "file_make"
NAMES: Final = frozenset({PICTURE, FILE})
MOST_STEPS: Final = 30
BESIDE: Final = 9
"""The most pictures one sheet takes."""
_PLACED: Final = frozenset({"circle", "arrow", "words", "black_out"})
_COLOURS: Final = ("red", "orange", "yellow", "green", "blue", "black", "white")
_DO: Final = (
    "turn", "mirror", "straighten", "crop", "size", "light", "contrast", "gray", "circle", "arrow", "words",
    "black_out", "together",
)  # fmt: skip


def _numbers(said: object) -> object:
    """Numbers a model wrote as text, such as "10, 20"."""
    if isinstance(said, str):
        return [each for each in said.strip("[]() ").replace(",", " ").split() if each]
    if isinstance(said, dict):
        return list(cast("dict[str, object]", said).values())
    return said


type _Dot = Annotated[list[float], BeforeValidator(_numbers), Field(min_length=2, max_length=2)]
type _Box = Annotated[list[float], BeforeValidator(_numbers), Field(min_length=4, max_length=4)]


class _Step(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    do: Literal[
        "turn", "mirror", "straighten", "crop", "size", "light", "contrast", "gray", "circle", "arrow", "words",
        "black_out", "together",
    ]  # fmt: skip
    box: _Box | None = None
    start: _Dot | None = Field(default=None, alias="from")
    to: _Dot | None = None
    at: _Dot | None = None
    text: str = Field(default="", max_length=600)
    degrees: float | None = Field(default=None, ge=-360, le=360)
    amount: float | None = Field(default=None, ge=-100, le=100)
    pixels: int | None = Field(default=None, ge=16, le=4000)
    color: Literal["red", "orange", "yellow", "green", "blue", "black", "white"] = "red"
    letters: Literal["small", "medium", "large"] = "medium"
    files: list[str] = Field(default_factory=list, max_length=BESIDE)
    _first: int = PrivateAttr(default=0)
    """Before how many of the others the picture itself stands."""
    captions: list[str] = Field(default_factory=list, max_length=BESIDE)
    layout: Literal["row", "column", "grid"] = "row"

    def without(self, file: str) -> None:
        """Take the picture itself from those beside it: a model that names all of them means that order."""
        if file in self.files:
            self._first = self.files.index(file)
            self.files = [each for each in self.files if each != file]

    def told(self) -> dict[str, Any]:
        """The step for the process that draws."""
        return self.model_dump(by_alias=True, exclude_none=True) | {"first": self._first}


class _Picture(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file: str = Field(max_length=1000)
    path: str = Field(default="", max_length=1000)
    steps: list[_Step] = Field(min_length=1, max_length=MOST_STEPS)
    name: str = Field(default="", max_length=2000)
    folder: str = Field(default="", max_length=1000)


class MakeTools:
    """The tools of one turn for pictures and files."""

    def __init__(  # noqa: PLR0913 - one turn, and what it may
        self,
        kernel: "Kernel | None",
        crud: "SessionCrud",
        session: str,
        things: "Things",
        *,
        turn: str | None,
        heard: Callable[[int], None],
        outside: Callable[[], int],
        read: Callable[[], bool],
        watched: bool,
    ) -> None:
        """`heard`, `outside`, `read`: as for `Places`."""
        self._things, self._pending, self._lock = things, list[tuple[str, bytes]](), threading.Lock()
        self._places = (
            Places(kernel, crud, session, turn, things, heard=heard, outside=outside, read=read, watched=watched)
            if kernel is not None and turn and _its_owners(kernel, crud)
            else None
        )

    @property
    def places(self) -> Places | None:
        """How a file is found by its name; None where this Heinzel makes no files."""
        return self._places

    @property
    def names(self) -> frozenset[str]:
        """Its tools, where they are offered."""
        return NAMES if self._places is not None and switched_on() and can_open() else frozenset()

    def knows(self, name: str) -> bool:
        """Whether it is one of its tools, and offered now."""
        return name in self.names

    def schemas(self) -> list[dict[str, JsonValue]]:
        """How the model sees them."""
        if self._places is None or not self.names:
            return []
        folders = self._places.to_change()
        gave = f"They gave you to change: {', '.join(folders)}." if folders else "They gave you none to change."
        where: JsonValue = {
            "type": "string",
            "description": f"Only if your person says where: a folder they gave you, or one in `Files`. {gave}",
        }
        return [_picture_schema(where), _file_schema(where)]

    def dispatch(self, name: str, arguments: dict[str, JsonValue]) -> str:
        """Do what one of them says; a picture of the result waits for `take`.

        Raises:
            HeinzelError: If it can't be done; the text is for the model.
        """
        if self._places is None:
            msg = "hz makes no files here"
            raise HeinzelError(msg)
        try:
            if name == FILE:
                return self._file(self._places, files.FileAsk.model_validate(arguments))
            return self._picture(self._places, _Picture.model_validate(arguments))
        except ValidationError as exc:
            raise HeinzelError(_wrong(exc)) from None

    def places_of(self, arguments: dict[str, JsonValue]) -> Iterator[Path]:
        """Where in given folders the file of a call lies, and where its result goes.

        Yields:
            Each such place.

        Raises:
            HeinzelError: If two folders have such a name.
        """
        ways = [(arguments.get("file"), arguments.get("path")), (arguments.get("folder"), arguments.get("name"))]
        for folder, way in ways if self._places is not None else ():
            if isinstance(folder, str) and self._places is not None and (at := self._places.given(folder)) is not None:
                yield Path(*at, way.strip("/") if isinstance(way, str) else "")

    def take(self) -> list[tuple[str, bytes]]:
        """The pictures that go with the last answer."""
        with self._lock:
            pictures, self._pending = self._pending, []
            return pictures

    # A picture --------------------------------------------------------------------------------------------------------

    def _picture(self, places: Places, asked: _Picture) -> str:
        source = places.source(asked.file, asked.path, asked.folder)
        raws: list[tuple[bytes, Opens]] = [(source.raw, _kind(source))]
        for step in asked.steps:
            step.without(asked.file)
            _whole(step)
            for file in step.files:
                other = places.source(file, folder=asked.folder)
                raws.append((other.raw, _kind(other)))
        if len([step for step in asked.steps if step.do == "together"]) > 1:
            msg = "Put pictures together once in a call, with all of them in `files`"
            raise HeinzelError(msg)
        edge = self._things.seen.get(source.key)
        if edge is None and any(step.do in _PLACED or step.box for step in asked.steps):
            return self._not_seen(source, raws[0])
        said = asked.name or source.name
        form: Literal["jpeg", "png"] = "png" if said.casefold().endswith(".png") else "jpeg"
        own = said.casefold().rpartition(".")[2]
        name = name_for(said, "png" if form == "png" else own if own in {"jpg", "jpeg"} else "jpg")
        steps = [step.told() for step in asked.steps]
        try:
            made = fence.work_on(raws, steps, form, seen=edge or LOOKS, edge=LOOKS)
        except HeinzelError as exc:
            msg = f"“{source.name}”: {exc}"
            raise HeinzelError(msg) from None
        # A picture that somebody gave stays as it is, wherever it lies; one of this talk's own gets a new version.
        own_work = source.where is not None and bool(places.kept.versions(*source.where))
        saved = places.save(
            made.raw,
            name,
            of=source,
            folder=asked.folder or (source.where[0] if source.where and source.newest else ""),
            replace=own_work and places.is_there(source, asked.folder),
            shows=made.raw,
            what=f"changed “{source.name}”",
        )
        self._things.seen[saved.thing] = LOOKS
        with self._lock:
            self._pending.append((f"{saved.thing}, the result as it is now", made.small))
        entry: dict[str, JsonValue] = {
            "file": saved.thing,
            "is in": saved.place,
            "version": saved.version,
            "pixels": f"{made.width} x {made.height}",
        }
        if made.said:
            entry["hz"] = [*made.said]
        entry["next"] = (
            "Look at the picture that follows: is everything where it should be, and nothing covered that should be "
            f"seen? If not, call again with file {asked.file} and better steps: that takes the place of this result. "
            f"{_for_them(saved)}."
        )
        return json.dumps(entry, ensure_ascii=False)

    def _not_seen(self, source: Source, picture: tuple[bytes, Opens]) -> str:
        """Give the picture first: a place on one that the model has not seen would be a guess.

        Raises:
            HeinzelError: If it can't be opened.
        """
        try:
            seen = fence.work_on([picture], [], "jpeg", seen=LOOKS, edge=LOOKS)
        except HeinzelError as exc:
            msg = f"“{source.name}”: {exc}"
            raise HeinzelError(msg) from None
        self._things.seen[source.key] = LOOKS
        with self._lock:
            self._pending.append((f"“{source.name}”", seen.small))
        return (
            "Nothing is done yet: you had not seen this picture, so your places would be guesses. Here it is. Find the "
            "places in it, then call again."
        )

    # A file ---------------------------------------------------------------------------------------------------------

    def _file(self, places: Places, asked: "files.FileAsk") -> str:
        source = places.source(asked.file, asked.path, asked.folder) if asked.file or asked.path else None
        if source is None and (asked.back_to or asked.replace):
            msg = "Say in `file` which file: its id, or its name in `Files`"
            raise HeinzelError(msg)
        if source is not None and asked.back_to:
            return self._back(places, source, asked.back_to)
        ending = files.ending_of(asked.name or (source.name if source else ""))
        content = asked.content
        if source is not None and asked.replace:
            if content is not None:
                msg = "Give `replace` or the whole new `content`, not both"
                raise HeinzelError(msg)
            content = files.replaced(files.text_in(source.raw, source.name), asked.replace)
        elif not ending and asked.name and "." not in asked.name[-6:]:
            ending = "txt"
        if not ending and not (source is not None and asked.replace):
            kinds = ", ".join(f".{each}" for each in files.ENDINGS)
            msg = f"`name` says with its ending what to make. hz makes {kinds}"
            raise HeinzelError(msg)
        name = name_for(asked.name, ending) if asked.name else source.name if source else ""
        made = files.make(ending or "txt", name, asked, content)
        saved = places.save(
            made.raw,
            name,
            of=source,
            folder=asked.folder,
            replace=source is not None and places.is_there(source, asked.folder),
            shows=made.shows,
            what=f"{'changed' if source else 'made'} “{name}”",
        )
        new = saved.place.rpartition("/")[2]
        taken: dict[str, JsonValue] = (
            {"note": f"There was a “{name}” already, so this one is “{new}”"} if source is None and new != name else {}
        )
        return self._told(saved, made.said | taken, made.small)

    def _back(self, places: Places, source: Source, number: int) -> str:
        """Bring back what a file was; what it is now is kept as well.

        Raises:
            HeinzelError: If it has no such version.
        """
        states = places.kept.versions(*source.where) if source.where is not None else []
        found = next((each for each in states if each.number == number), None)
        if found is None:
            have = ", ".join(str(each.number) for each in states) or "none"
            msg = f"“{source.name}” has no version {number}; it has {have}"
            raise HeinzelError(msg)
        raw = places.kept.whole(places.kept.get(found.thing))
        saved = places.save(raw, source.name, of=source, replace=True, what=f"back to version {number}")
        said: dict[str, JsonValue] = {"is again": f"version {number}"}
        if files.ending_of(source.name) in files.TEXTS:
            said["says"] = raw.decode(errors="replace")[:2000]
        return self._told(saved, said, None)

    def _told(self, saved: Saved, said: dict[str, JsonValue], small: bytes | None) -> str:
        entry: dict[str, JsonValue] = {"file": saved.thing, "is in": saved.place, "version": saved.version}
        entry |= said
        if saved.same:
            entry["note"] = "It was like this before; nothing has changed"
        if small is not None:
            self._things.seen[saved.thing] = LOOKS
            with self._lock:
                self._pending.append((f"{saved.thing}, how it looks", small))
            entry["next"] = "Look at the picture that follows, and make it again with this `file` if something is wrong"
        entry["for your person"] = _for_them(saved)
        return json.dumps(entry, ensure_ascii=False)


def _for_them(saved: Saved) -> str:
    can = "open, save and undo it" if saved.undo else "open and save it"
    return f"Your person sees it under your answer and can {can} there: name it, no path"


def _its_owners(kernel: "Kernel", crud: "SessionCrud") -> bool:
    """Whether it is a Heinzel of the owner of this hz, whose folders these are."""
    try:
        return kernel.provides(CurrentUser) and crud.repository.principal_id == kernel.resolve(CurrentUser).owner().id
    except HeinzelError:
        return False


its_owners = _its_owners
"""The same, for the files of a run (`_run_files`)."""


def _kind(source: Source) -> Opens:
    """What kind of picture it is.

    Raises:
        HeinzelError: If it is none.
    """
    try:
        kind = told_by_its_bytes(source.raw, source.name) if source.raw else None
    except HeinzelError as exc:
        msg = f"“{source.name}”: {exc}"
        raise HeinzelError(msg) from None
    if kind is None:
        msg = f"“{source.name}” is empty"
        raise HeinzelError(msg)
    if kind not in {"jpeg", "png", "webp"}:
        msg = f"“{source.name}” is no picture"
        raise HeinzelError(msg)
    return cast("Opens", kind)


def _whole(step: _Step) -> None:
    """Hold a step to what it needs.

    Raises:
        HeinzelError: If something is missing; the text says what.
    """
    lacks = {
        "circle": "" if step.box else "`box`",
        "black_out": "" if step.box else "`box`",
        "arrow": "" if step.start and step.to else "`from` and `to`",
        "words": "" if step.at and step.text.strip() else "`at` and `text`",
        "together": "" if step.files else "`files`: the other pictures",
        "turn": "" if step.degrees else "`degrees`",
    }.get(step.do, "")
    if lacks:
        msg = f"The step “{step.do}” needs {lacks}"
        raise HeinzelError(msg)


def _wrong(exc: ValidationError) -> str:
    """What is wrong with the first thing that is, in words a model can act on."""
    first = exc.errors()[0]
    where = ".".join(str(each) for each in first["loc"])
    return f"`{where}`: {first['msg']}"


def _picture_schema(where: JsonValue) -> dict[str, JsonValue]:
    def some(kind: str, said: str, **more: JsonValue) -> JsonValue:
        return {"type": kind, "description": said, **more}

    def places(many: int, said: str) -> JsonValue:
        return some("array", said, items={"type": "number"}, minItems=many, maxItems=many)

    step: dict[str, JsonValue] = {
        "do": some(
            "string",
            "turn: by `degrees`. straighten and crop: hz finds the slant and the sheet of paper itself; or say "
            "`degrees`, `box`. size: longer side in `pixels`. light, contrast: `amount`. circle: around `box`. arrow: "
            "`from`, `to`. words: `text` with its middle `at`. black_out: `box`, gone for good. together: with the "
            "pictures in `files`.",
            enum=[*_DO],
        ),
        "box": places(4, "[left, top, right, bottom] in pixels of the picture as you saw it, close around the thing."),
        "from": places(2, "[x, y] where the arrow begins."),
        "to": places(2, "[x, y] what it points at."),
        "at": places(2, "[x, y] the middle of the words; beside the thing, not on it."),
        "text": some("string", "The words."),
        "degrees": some("number", "To the right; to the left with a minus."),
        "amount": some("number", "-100 to 100; lighter above 0.", minimum=-100, maximum=100),
        "pixels": some("integer", "Such as 1200.", minimum=16, maximum=4000),
        "color": some("string", "Red if you say nothing.", enum=[*_COLOURS]),
        "letters": some("string", "How large the words are.", enum=["small", "medium", "large"]),
        "files": some("array", "The other pictures, in order.", items={"type": "string"}, maxItems=BESIDE),
        "captions": some("array", "A line below each picture, the first one too.", items={"type": "string"}),
        "layout": some("string", "Side by side if you say nothing.", enum=["row", "column", "grid"]),
    }
    return {
        "name": PICTURE,
        "description": "Work on a photo or picture: turn, straighten, crop, lighten, mark, write on it, black out, put "
        "several together, or save it as another format. Put all steps into one call; they are done in order. Every "
        "place is in the picture as you saw it, whatever was turned or cropped before. The picture itself stays as it "
        "is; the result is a new file, without place and camera, and you get it back to look at. It can't paint "
        "something new into a photo: say so.",
        "schema": {
            "type": "object",
            "properties": {
                "file": some("string", "The id of the picture, such as f-7k2m9q, or its name in `Files`."),
                "path": some("string", "Only for a folder: which file in it."),
                "steps": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": MOST_STEPS,
                    "items": {
                        "type": "object",
                        "properties": step,
                        "required": ["do"],
                        "additionalProperties": False,
                    },
                },
                "name": some("string", "What to call the result; .jpg or .png says the format. Else as before."),
                "folder": where,
            },
            "required": ["file", "steps"],
            "additionalProperties": False,
        },
    }


def _file_schema(where: JsonValue) -> dict[str, JsonValue]:
    def words(said: str) -> JsonValue:
        return {"type": "string", "description": said}

    def some(said: str, needs: list[JsonValue], **fields: JsonValue) -> JsonValue:
        return {
            "type": "object",
            "description": said,
            "properties": fields,
            "required": [*needs],
            "additionalProperties": False,
        }

    numbers: JsonValue = {"type": "array", "items": {"type": ["number", "null"]}}
    row = some("One row of numbers.", ["values"], name=words("What it is."), values=numbers)
    chart = some(
        "For a chart instead of content: hz draws it.",
        ["kind", "labels", "series"],
        kind={"type": "string", "enum": ["bar", "line", "pie"]},
        title=words("Its heading."),
        unit=words("Such as € or mm."),
        labels={"type": "array", "items": {"type": "string"}, "description": "One for each value."},
        series={"type": "array", "items": row, "maxItems": 8},
    )
    event = some(
        "One date.",
        ["title", "start"],
        title=words("What it is."),
        start=words("On the clock there, such as 2027-03-26T19:30; 2027-03-26 for a whole day."),
        end=words("Alike; an hour later if you say nothing."),
        place=words("Where."),
        note=words("More about it."),
    )
    swap = some("", ["old", "new"], old=words("Word for word as it is there."), new=words("What stands there then."))
    return {
        "name": FILE,
        "description": "Make a file, or change one. The ending of `name` says what: .txt .md .csv .xlsx .docx .pdf "
        ".html .ics .svg .png. Write `content` as text: Markdown for .docx and .pdf (A4, line breaks stay), a table "
        "as CSV for .csv and .xlsx with formulas such as =B2*C2 and =SUM(D2:D9), HTML without scripts for "
        ".html, SVG for a drawing as .svg or .png. For a chart give `chart`, for a calendar file `events`. One call "
        "for each file. To change a file give `file`, and the whole new `content`, or `replace` for a few words in it. "
        "Every earlier version is kept: `back_to` brings one back.",
        "schema": {
            "type": "object",
            "properties": {
                "name": words("Its name with its ending. When you change a file, leave it out to keep the name."),
                "content": words("All that is in it."),
                "chart": chart,
                "events": {"type": "array", "items": event},
                "file": words("Only to change a file: its id, such as f-7k2m9q, or its name in `Files`."),
                "replace": {"type": "array", "items": swap, "description": "Words to replace, each there once."},
                "back_to": {
                    "type": "integer",
                    "minimum": 1,
                    "description": "The version to bring back; 1 is the first.",
                },
                "folder": where,
            },
            "additionalProperties": False,
        },
    }


__all__ = ["FILE", "NAMES", "PICTURE", "MakeTools"]
