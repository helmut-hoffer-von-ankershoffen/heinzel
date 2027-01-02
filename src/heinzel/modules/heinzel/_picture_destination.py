"""The named destination a person chose when attaching a picture to their chat."""

import hashlib
import json
import re
from typing import TYPE_CHECKING, Annotated, Final, NamedTuple

from pydantic import Field

if TYPE_CHECKING:
    from heinzel.kernel import AiModelsSource


class PictureDestination(NamedTuple):
    """What the person sees, and the identity checked before their picture is read."""

    label: str
    id: str


def _identity(*parts: str) -> str:
    """Bind the complete, separately encoded provider and recipient fields without disclosing their contents."""
    encoded = json.dumps(parts, ensure_ascii=False).encode("utf-8", errors="surrogatepass")
    return "v1-" + hashlib.sha256(encoded).hexdigest()


CLAUDE_FILES: Final = PictureDestination("Claude", _identity("builtin", "claude-code", "Anthropic"))
UNKNOWN: Final = PictureDestination("", "")
_ID: Final = r"^v1-[0-9a-f]{64}$"

DestinationId = Annotated[
    str | None,
    Field(
        pattern=_ID,
        description="Opaque identity of the provider and its exact recipient.",
        exclude_if=lambda value: value is None,
    ),
]


def destination_of(source: "AiModelsSource") -> PictureDestination:
    """Capture one declaration from the selected adapter, including its full recipient and installation identity."""
    label, raw = source.recipient()
    if not label or not all((source.distribution, source.module, source.name)):
        return PictureDestination(label or source.name, "")
    return PictureDestination(label, _identity("plugin", source.distribution, source.module, source.name, raw))


ExpectedDestination = Annotated[
    str | None,
    Field(
        min_length=1,
        max_length=300,
        description="The only AI destination allowed to see this picture.",
        exclude_if=lambda value: value is None,
    ),
]


def may_read_picture(expected: object, selected: object) -> bool:
    """Whether a model can read a picture bound to a named destination."""
    return isinstance(expected, str) and re.fullmatch(_ID, expected) is not None and expected == selected
