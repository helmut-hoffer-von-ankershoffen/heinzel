"""What Claude Code's model writes as a text: words for people, or JSON that was meant for hz (ADR 0252).

Beside an action a sentence goes along, as an API's model writes it in front of its call. JSON in that place is no
sentence: most often it is the arguments, in the wrong field.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import json
import re
from typing import Any, Final, cast

from pydantic_ai.messages import TextPart

_FENCE: Final = "```"
_OBJECT: Final = re.compile(r'\{\s*"')


def written_out(text: str) -> dict[str, Any] | None:
    """The JSON object `text` is, also in a code fence; empty for one that is broken, None when it is anything else.

    An object with words behind it is an example in an answer.
    """
    bare = text.strip()
    opening, _, inside = bare.partition("\n")
    if opening.rstrip() in {_FENCE, f"{_FENCE}json"} and inside.endswith(_FENCE):
        bare = inside.removesuffix(_FENCE).strip()
    if _OBJECT.match(bare) is None:
        return None
    try:
        found, end = json.JSONDecoder().raw_decode(bare)
    except ValueError:
        return {}
    return cast("dict[str, Any]", found) if end == len(bare) else None


def is_sentence(text: str | None) -> bool:
    """Whether the words beside an action are for people."""
    return text is not None and bool(text.strip()) and written_out(text) is None


def beside(text: str | None) -> list[TextPart]:
    """What the model said beside an action."""
    return [TextPart(text.strip())] if text is not None and is_sentence(text) else []


__all__ = ["beside", "is_sentence", "written_out"]
