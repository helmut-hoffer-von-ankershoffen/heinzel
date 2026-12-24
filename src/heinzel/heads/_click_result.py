"""A click operation's answer for what its module says about it: the words on a terminal, the exit code (ADR 0186).

The answer of a click reaches every head as plain data, made while the click ran, so nothing lazy it carried runs later.
A renderer or an exit code expects the type the operation declares. It is built from that data alone, never from the
original. By then the click has saved, so an answer that cannot be read costs only the words.
"""

import inspect
import logging
from collections.abc import Callable
from enum import Enum
from typing import Any, Final

from pydantic import TypeAdapter, ValidationError
from pydantic_core import to_json

from heinzel.kernel import OperationLet
from heinzel.kernel._logging import log_event
from heinzel.services.core._error_kind import broke

logger = logging.getLogger(__name__)


class Unreadable(Enum):
    """What `read` returns for a click whose answer its own module could not read."""

    UNREADABLE = "unreadable"


UNREADABLE: Final = Unreadable.UNREADABLE


def read[T](operation: OperationLet, reader: Callable[[Any], T], result: object) -> T | Unreadable:
    """What `reader`, a renderer or an exit code of the operation, makes of its `result`.

    A click's result is read as the declared type. When it does not fit that type, or `reader` fails on it, the log
    gets a warning without a word of the answer, and the head goes on.

    Raises:
        Exception: Whatever `reader` raises, unless the operation is a click.
    """
    if operation.consent != "click":
        return reader(result)
    try:
        return reader(_declared(operation, result))
    except Exception as exc:  # noqa: BLE001 - a type's validators and a renderer may raise anything
        log_event(
            logger, "click.result.unreadable", level=logging.WARNING, operation=operation.name, problem=broke(exc)
        )
        return UNREADABLE


def exit_code(operation: OperationLet, result: object) -> int:
    """The operation's code for `result`: 0 without one, and for a click whose answer cannot be read, since it saved."""
    code = 0 if operation.exit_code is None else read(operation, operation.exit_code, result)
    return 0 if code is UNREADABLE else code


def _declared(operation: OperationLet, data: object) -> object:
    returns = operation.signature().return_annotation
    if returns is inspect.Signature.empty:
        return data
    adapter, text = TypeAdapter[object](returns), to_json(data)
    try:
        return adapter.validate_json(text, by_alias=True, by_name=True)
    except ValidationError:  # a model that forbids extra fields gives out its computed ones, but takes none
        return adapter.validate_json(text, extra="ignore", by_alias=True, by_name=True)
