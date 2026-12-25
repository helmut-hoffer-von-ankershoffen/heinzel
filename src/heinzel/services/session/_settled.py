"""What a proposal leaves to the person's settings is settled when it is made, not when they press (ADR 0193).

Otherwise the card could only say that the settings decide, and a setting changed in between would send it elsewhere.
A parameter names its setting with `json_schema_extra={"x-from-setting": "projects"}`, a field of its own module's
settings; of a list the first counts.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import inspect
from collections.abc import Iterable, Mapping
from typing import Annotated, Any, Final, cast, get_args, get_origin

from pydantic.fields import FieldInfo

from heinzel.spec._kernel_view import KernelView
from heinzel.spec._lets import SettingsLet

FROM_SETTING: Final = "x-from-setting"


def _setting(annotation: object) -> str | None:
    for extra in get_args(annotation)[1:] if get_origin(annotation) is Annotated else ():
        more: object = cast("object", extra.json_schema_extra) if isinstance(extra, FieldInfo) else None
        if isinstance(more, dict) and isinstance(name := cast("dict[str, object]", more).get(FROM_SETTING), str):
            return name
    return None


def settled(
    kernel: KernelView, lets: Iterable[object], parameters: Iterable[inspect.Parameter], arguments: Mapping[str, Any]
) -> dict[str, Any]:
    """`arguments`, and for each left to a setting of the module (`lets`) what that says now."""
    models = [let.model for let in lets if isinstance(let, SettingsLet)]
    chosen = dict(arguments)
    for parameter in parameters:
        name = _setting(parameter.annotation)
        if name is None or chosen.get(parameter.name) is not None:
            continue
        for model in (each for each in models if name in each.model_fields):
            value: object = getattr(kernel.resolve(model), name)
            chosen[parameter.name] = next(iter(cast("list[object]", value)), None) if isinstance(value, list) else value
    return chosen


__all__ = ["FROM_SETTING", "settled"]
