"""One file a Heinzel makes or changes, by the ending of its name (ADR 0236).

What a Heinzel writes is text in every case: Markdown for a letter, CSV for a table, SVG for a drawing. hz makes the
file of it, so there is one way to write each kind, and it opens in the usual programs.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
    "heinzel.modules.heinzel._make_words",
    "heinzel.modules.heinzel._thing_fence",
    "heinzel.modules.heinzel._thing_models",
    "heinzel.modules.heinzel._two_places",
]

import re
from dataclasses import dataclass, field
from typing import Final

from pydantic import ConfigDict, Field, JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel import _make_dates as dates
from heinzel.modules.heinzel import _make_drawing as drawings
from heinzel.modules.heinzel import _make_fence as fence
from heinzel.modules.heinzel import _make_office as office
from heinzel.modules.heinzel import _make_sheet as sheets
from heinzel.modules.heinzel._make_words import clean, parts_of
from heinzel.modules.heinzel._thing_fence import pdf_page
from heinzel.modules.heinzel._thing_models import LOOKS
from heinzel.modules.heinzel._two_places import person_zone
from heinzel.spec._model import BaseModel

TEXTS: Final = frozenset({"txt", "md", "csv", "html", "svg"})
"""What is a text inside, too, so that single words in it can be replaced."""
ENDINGS: Final = ("txt", "md", "csv", "xlsx", "docx", "pdf", "html", "ics", "svg", "png")
_SAME: Final = {"htm": "html", "markdown": "md", "text": "txt", "xls": "xlsx", "doc": "docx"}
MOST_TEXT: Final = 1_000_000
_EDGE: Final = 1600


class Swap(BaseModel):
    """Words that take the place of others."""

    model_config = ConfigDict(extra="forbid")

    old: str = Field(min_length=1, max_length=100_000)
    new: str = Field(max_length=100_000)


class FileAsk(BaseModel):
    """What the model asks for."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="", max_length=2000)
    content: str | None = Field(default=None, max_length=MOST_TEXT)
    chart: dict[str, JsonValue] | None = None
    events: list[dict[str, JsonValue]] | None = None
    file: str = Field(default="", max_length=1000)
    path: str = Field(default="", max_length=1000)
    replace: list[Swap] = Field(default_factory=list[Swap], max_length=50)
    back_to: int | None = Field(default=None, ge=1)
    folder: str = Field(default="", max_length=1000)


@dataclass(slots=True)
class Made:
    """A file, and what the Heinzel sees of it."""

    raw: bytes
    shows: bytes | None = None
    """What a preview shows if hz can't look into the file itself."""
    small: bytes | None = None
    said: dict[str, JsonValue] = field(default_factory=dict[str, JsonValue])


def ending_of(name: str) -> str:
    """The ending of a name, by which hz knows what to make; empty if it is none of them."""
    said = name.rpartition(".")[2].casefold().strip() if "." in name else ""
    said = _SAME.get(said, said)
    return said if said in ENDINGS else ""


def replaced(text: str, swaps: list[Swap]) -> str:
    """The text with these words in the place of the others.

    Raises:
        HeinzelError: If the old words are not there exactly once.
    """
    for swap in swaps:
        many = text.count(swap.old)
        if many != 1:
            msg = (
                f"“{swap.old[:80]}” is not in the file; it says:\n{text[:3000]}"
                if not many
                else f"“{swap.old[:80]}” is there {many} times; write more of what stands around it in `old`"
            )
            raise HeinzelError(msg)
        text = text.replace(swap.old, swap.new)
    return text


def make(ending: str, name: str, asked: FileAsk, content: str | None) -> Made:  # noqa: PLR0911 - one for each kind
    """Make the file.

    Raises:
        HeinzelError: If it can't be made of what was given; the text is for the model.
    """
    if ending == "ics":
        if not asked.events:
            msg = "A calendar file is made of `events`: each with title, start and end, such as 2027-03-26T19:30"
            raise HeinzelError(msg)
        raw, told = dates.calendar_file([dates.Event.model_validate(each) for each in asked.events], person_zone())
        return Made(raw, said={"dates": list(told)})
    if asked.chart is not None and ending in {"svg", "png"}:
        svg, gone, size = drawings.chart_svg(drawings.Chart.model_validate(asked.chart)), list[str](), (1200.0, 750.0)
        return _drawn(ending, svg, gone, size)
    if content is None or not content.strip():
        msg = "Say in `content` what is in it" + (", as SVG, or give a `chart`" if ending in {"svg", "png"} else "")
        raise HeinzelError(msg)
    if ending in {"svg", "png"}:
        return _drawn(ending, *drawings.drawing_svg(content))
    if ending in {"docx", "pdf"}:
        parts = parts_of(content)
        pdf, pages = fence.pdf_file(parts)
        small = pdf_page(pdf, 1, LOOKS).jpeg
        said: dict[str, JsonValue] = {"pages": pages}
        return Made(office.word_file(parts), pdf, small, said) if ending == "docx" else Made(pdf, None, small, said)
    if ending in {"csv", "xlsx"}:
        cells = sheets.sheet_of(content)
        text = sheets.as_csv(cells)
        said = {"rows": len(cells), "columns": max(map(len, cells))}
        if results := list(sheets.formulas(cells)):
            said["formulas"] = [*results]
        return (
            Made(text.encode(), said=said)
            if ending == "csv"
            else Made(office.excel_file(cells), text.encode(), said=said)
        )
    if ending == "html":
        page, gone = drawings.web_page(content, name.rpartition(".")[0])
        said = {"hz took out": [*gone]} if gone else {}
        return Made(
            page.encode(), said=said | {"note": "It works offline. You can't see it, so don't say you looked at it"}
        )
    text = clean(content)
    return Made((text if text.endswith("\n") else f"{text}\n").encode())


def _drawn(ending: str, svg: str, gone: list[str], size: tuple[float, float]) -> Made:
    picture = fence.drawing(svg, size, _EDGE)
    small = fence.work_on([(picture, "png")], [], "jpeg", seen=LOOKS, edge=LOOKS).small
    said: dict[str, JsonValue] = {"hz took out": [*gone]} if gone else {}
    return Made(picture, None, small, said) if ending == "png" else Made(svg.encode(), picture, small, said)


def text_in(raw: bytes, name: str) -> str:
    """The text of a file whose words are to be replaced.

    Raises:
        HeinzelError: If it is no text.
    """
    if ending_of(name) not in TEXTS and (ending_of(name) or not re.fullmatch(r"\w{0,8}", name.rpartition(".")[2])):
        msg = f"In “{name}” no single words can be replaced: give the whole new `content`"
        raise HeinzelError(msg)
    try:
        return raw.decode()
    except UnicodeDecodeError:
        msg = f"“{name}” is no plain text: give the whole new `content`"
        raise HeinzelError(msg) from None


__all__ = ["ENDINGS", "TEXTS", "FileAsk", "Made", "Swap", "ending_of", "make", "replaced", "text_in"]
