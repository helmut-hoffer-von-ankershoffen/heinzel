"""What a Heinzel hears of its person before every talk, and a call may not carry out of hz (ADR 0218).

The rights of the turn know what that is (`TurnDataRights.repeats`); a turn without rights has no tool that goes out.
Nothing is marked for it: the text is no data that was read, and leaving it out is always possible.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Callable, Collection, Iterator, Mapping
from typing import Final, cast

from heinzel.services.session._data_guard import keep_in
from heinzel.spec._chat_tool_contracts import ChatToolError
from heinzel.spec._private_data import DataRights

NOT_SENT: Final = "Not sent: this repeats your person's private profile. Leave that out and try again."


def _texts(value: object) -> Iterator[str]:
    if isinstance(value, Mapping):
        for key, each in cast("Mapping[object, object]", value).items():
            yield str(key)
            yield from _texts(each)
    elif isinstance(value, (list, tuple, set, frozenset)):
        for each in cast("Collection[object]", value):
            yield from _texts(each)
    elif value is not None:
        yield str(value)


def keep_private(rights: DataRights | None, arguments: object, *, contained: bool) -> None:
    """Refuse a call that goes out without a card and could carry private data, or repeats the profile.

    Raises:
        ChatToolError: If it does, or could; the text is for the model.
    """
    keep_in(rights, contained=contained)
    if not contained:
        keep_profile(rights, arguments)


def keep_profile(rights: DataRights | None, arguments: object) -> None:
    """Refuse a call that goes out without a card and repeats the profile.

    Raises:
        ChatToolError: If it does; the text is for the model.
    """
    repeats: Callable[[str], bool] | None = getattr(rights, "repeats", None)
    if repeats is not None and repeats("\n".join(_texts(arguments))):
        raise ChatToolError(NOT_SENT)


__all__ = ["NOT_SENT", "keep_private", "keep_profile"]
