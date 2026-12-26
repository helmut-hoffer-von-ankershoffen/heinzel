"""The JSON Schema of an operation's arguments, built once in a process and given anew to whoever asks.

Every turn offers its model all the tools of its chat, and building their schemas took more of hz's time than anything
else in it. A schema follows from the operation's name and its parameters alone, so it is built when one of them is
another than before, and never else. Whoever asks gets a schema of their own, for some of them write into it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import inspect
import json
import types
import weakref
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class _Built:
    build: Callable[[Any], dict[str, Any]]
    name: str
    parameters: tuple[inspect.Parameter, ...]
    text: str


_BUILT: "weakref.WeakKeyDictionary[types.FunctionType, _Built]" = weakref.WeakKeyDictionary()
"""By the operation's function: it goes when a plugin that is replaced lets go of it."""


def schema_of(item: Any, build: Callable[[Any], dict[str, Any]]) -> dict[str, Any]:  # noqa: ANN401 - the kernel's `Exposed`
    """What `build` makes of `item`, an exposed operation."""
    func = getattr(getattr(item, "operation", None), "func", None)
    if not isinstance(func, types.FunctionType):
        return build(item)
    known = _BUILT.get(func)
    if known is None or (known.build, known.name, known.parameters) != (build, item.name, item.parameters):
        known = _BUILT[func] = _Built(build, item.name, item.parameters, json.dumps(build(item)))
    schema: dict[str, Any] = json.loads(known.text)
    return schema
