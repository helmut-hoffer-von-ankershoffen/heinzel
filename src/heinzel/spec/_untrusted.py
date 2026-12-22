"""The frame around text from outside in a model's input: one opening marker, the text as data, one closing marker.

Whoever writes the text wants to close the frame and go on as hz. So the markers are taken out of it here, for every
place that frames something, in every spelling a model may read as one and again until none is left. Where the frame
is used is listed in `tests/unit/kernel/untrusted_frame_test.py`; nothing else writes these markers.
"""

import json
import re
from functools import cache

DATA = "untrusted-data"
"""The name of the frame around what a page, a server or a share says."""

_GAP = r"[\s_\-\u00ad\u200b-\u200d\u2060\ufe00-\ufe0f\ufeff]{0,8}"
"""What may stand between two letters and still read as one word: spaces, dashes and invisible characters. Bounded, so
a long run of them costs linear time."""


@cache
def _marker(name: str) -> re.Pattern[str]:
    letters = _GAP.join(re.escape(letter) for letter in name if letter.isalnum())
    return re.compile(rf"[<\uff1c]{_GAP}[/\uff0f]?{_GAP}{letters}{_GAP}(?:[>\uff1e]|(?=[<\uff1c])|\Z)", re.IGNORECASE)


@cache
def _closing(name: str) -> re.Pattern[str]:
    letters = _GAP.join(re.escape(letter) for letter in name if letter.isalnum())
    return re.compile(rf"[<\uff1c]{_GAP}[/\uff0f]{_GAP}{letters}\b[^<>\uff1c\uff1e]{{0,200}}[>\uff1e]", re.IGNORECASE)


def without_markers(text: str, name: str = DATA) -> str:
    """`text` without the markers of the frame `name`, whatever their case, spacing or width.

    Removed until none is left, so a marker split by another (`</untrusted-</untrusted-data>data>`) can't rejoin.
    """
    while (stripped := _closing(name).sub("", _marker(name).sub("", text))) != text:
        text = stripped
    return text


def framed(text: str, name: str = DATA, attributes: str = "") -> str:
    """`text` between the markers of the frame `name`; `attributes` are hz's own words in the opening one."""
    return f"<{name}{attributes and ' ' + attributes}>\n{without_markers(text, name)}\n</{name}>"


def framed_json(value: object, name: str, attributes: str = "") -> str:
    """`value` as JSON in the frame `name`: a `</` in it gets JSON's escaped slash, so nothing it says is lost."""
    return framed(json.dumps(value, indent=2, ensure_ascii=False).replace("</", "<\\/"), name, attributes)


__all__ = ["DATA", "framed", "framed_json", "without_markers"]
