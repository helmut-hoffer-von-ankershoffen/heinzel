"""Pictures in what hz sends to Claude Code: each stands right behind the text that names it (ADR 0214).

The input of one request is one line of JSON with a block of text for each message (`_claude_wire.sent`). Claude Code
takes pictures between them in the form the Claude API has for them; no option of it is needed for that.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import base64
import json
from collections.abc import Mapping, Sequence
from typing import Any, Final

PLACE: Final = "[picture {number} of this message, shown right after it]"
"""What stands in a message where its picture was."""


def with_pictures(line: str, blocks: int, pictures: Mapping[int, Sequence[tuple[str, bytes]]]) -> str:
    """The `line` with the pictures of each of its last `blocks` texts behind it, by their number from 0.

    A picture is its media type and its bytes. The unchanging part, if it is a text here too, stands in front.
    """
    if not pictures:
        return line
    sent: dict[str, Any] = json.loads(line)
    texts: list[dict[str, Any]] = sent["message"]["content"]
    ahead = len(texts) - blocks
    content = list[dict[str, Any]]()
    for number, text in enumerate(texts, -ahead):
        content.append(text)
        for kind, raw in pictures.get(number, ()):
            source = {"type": "base64", "media_type": kind, "data": base64.b64encode(raw).decode("ascii")}
            content.append({"type": "image", "source": source})
    sent["message"]["content"] = content
    return json.dumps(sent, separators=(",", ":")) + "\n"


__all__ = ["PLACE", "with_pictures"]
