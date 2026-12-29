"""The tags of a Heinzel in the list of changes, and how Undo writes them back (ADR 0194, 0218, 0220).

The tags stand on its page among the notes, which its person can change there and in the Finder. So a record holds both:
the tags that stood on the page before and the ones after. An Undo writes the page again, and only while it still has
the tags that change gave it: what somebody has written there since is theirs, and no press here takes it away.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._note_models",
    "heinzel.modules.heinzel._note_profile",
    "heinzel.modules.heinzel._session_bodies",
]

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, Final

from pydantic import Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._note_models import NoteBy
from heinzel.modules.heinzel._note_profile import Profiles
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel import Kernel, SessionEvent, SessionWriter

TAGGED: Final = "crew.tagged"
"""A Heinzel goes by other tags; an hz from before there was this record passes it over."""
_FROM_A_READ: Final = "stood_after_reading"
"""The page may have repeated what a Heinzel read, also in the tags that stood there before."""


class _Tagged(BaseModel):
    before: list[str] = Field(default_factory=list[str])
    after: list[str] = Field(default_factory=list[str])


def _in_words(tags: list[str]) -> dict[str, tuple[Any, str]]:
    return {"tags": (tags, ", ".join(tags))}


def words_of_tags(first: object, last: object) -> tuple[dict[str, tuple[Any, str]], dict[str, tuple[Any, str]]]:
    """The tags before the `first` record of a change and after the `last` one: as they are kept, and in words."""
    return _in_words(_Tagged.model_validate(first).before), _in_words(_Tagged.model_validate(last).after)


def stood_after_reading(event: "SessionEvent") -> bool:
    """Whether the tags before this record may be words that came from a read."""
    return event.data.get(_FROM_A_READ) is True


def write_tags(  # noqa: PLR0913 - whose tags, which, who says so and what they were taken for
    kernel: "Kernel | None",
    writer: "SessionWriter",
    session: str,
    tags: Sequence[str],
    marks: "dict[str, JsonValue]",
    *,
    by: NoteBy | None = None,
    turn: str | None = None,
    instead_of: list[str] | None = None,
) -> list[str]:
    """Give a Heinzel these tags on its page and write that down; what they are now. The same again writes nothing.

    The `writer` holds its records meanwhile, so the page and the list of changes say the same. `instead_of`: the tags
    that an Undo takes away.

    Raises:
        HeinzelError: If there are no notes here, or the page has other tags than `instead_of` by now.
    """
    if kernel is None:
        msg = "This hz has no notes, so nobody has tags"
        raise HeinzelError(msg)
    pages = Profiles(kernel)
    page = pages.of(session)
    before = page.tags if page is not None else []
    if instead_of is not None and before != instead_of:
        marked = page is not None and page.marked  # they may be a stranger's words
        there = "others" if marked else ", ".join(before)
        now = f"The tags are {there} by now" if before else "There are no tags any more"
        msg = f"{now}, so nothing was undone"
        raise HeinzelError(msg)
    after = pages.own(session, tags=tags, by=by or NoteBy(), instead_of=before).tags
    if after != before:
        body = immutable_body(writer, "tags", {"before": [*before], "after": [*after]}, control=True)
        read: dict[str, JsonValue] = {_FROM_A_READ: True} if page is not None and page.marked else {}
        writer.append(TAGGED, turn=turn, data={**body.model_dump(mode="json"), **marks, **read})
    return after


__all__ = ["TAGGED", "stood_after_reading", "words_of_tags", "write_tags"]
