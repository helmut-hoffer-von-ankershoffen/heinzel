"""The form of a typed answer: from a JSON schema to what a small model on this Mac is held to, and the check after it.

Only what both the model of macOS and an open one can be held to: objects, lists, texts, whole numbers, numbers, yes or
no and a choice of words. A schema that wants more is refused before anybody is asked.
"""

from collections.abc import Mapping, Sequence
from math import isfinite
from typing import Any, Final, cast

from heinzel.spec._errors import HeinzelError

_DEEP: Final = 4
_QUIET: Final = frozenset({"title", "description", "additionalProperties", "$schema", "default", "examples"})
"""Words of a schema that say nothing a small model must be held to."""


class UnfitShapeError(HeinzelError):
    """A schema that asks for more than a small model can be held to."""


def _bounds(schema: Mapping[str, Any], least: str, most: str) -> dict[str, Any]:
    return {name: schema[key] for name, key in (("least", least), ("most", most)) if schema.get(key) is not None}


def shape_of(schema: Mapping[str, Any], deep: int = 0) -> dict[str, Any]:  # noqa: C901 - one case for each kind
    """What the small program understands of this schema.

    Raises:
        UnfitShapeError: If there is a part it can't be held to; the message names it.
    """
    if deep > _DEEP:
        msg = "The answer's form is nested too deeply for the small model."
        raise UnfitShapeError(msg)
    if words := schema.get("enum"):
        if not all(isinstance(word, str) for word in words):
            msg = "A choice for the small model can only be made of words."
            raise UnfitShapeError(msg)
        return {"kind": "choice", "of": list(words)}
    kind = schema.get("type")
    allowed: dict[str, frozenset[str]] = {
        "string": frozenset({"maxLength"}),
        "integer": frozenset({"minimum", "maximum"}),
        "number": frozenset({"minimum", "maximum"}),
        "boolean": frozenset(),
        "array": frozenset({"items", "minItems", "maxItems"}),
        "object": frozenset({"properties", "required"}),
    }
    if not isinstance(kind, str) or kind not in allowed:
        msg = f"The small model can't be held to “{kind}”."
        raise UnfitShapeError(msg)
    if more := set(schema) - allowed[kind] - _QUIET - {"type"}:
        msg = f"The small model can't be held to “{min(more)}”."
        raise UnfitShapeError(msg)
    match kind:
        case "string":
            return {"kind": "text", **_bounds(schema, "minLength", "maxLength")}
        case "integer" | "number":
            return {"kind": "whole" if kind == "integer" else "number", **_bounds(schema, "minimum", "maximum")}
        case "boolean":
            return {"kind": "yes"}
        case "array":
            items = cast("Mapping[str, Any]", schema.get("items") or {"type": "string"})
            return {"kind": "list", "of": shape_of(items, deep + 1), **_bounds(schema, "minItems", "maxItems")}
        case _:
            required = set(cast("Sequence[str]", schema.get("required", ())))
            fields = [
                {
                    "name": name,
                    "about": str(part.get("description", "")),
                    "shape": shape_of(part, deep + 1),
                    "optional": name not in required,
                }
                for name, part in cast("Mapping[str, Mapping[str, Any]]", schema.get("properties", {})).items()
            ]
            if not fields:
                msg = "The answer's form has no fields."
                raise UnfitShapeError(msg)
            return {"kind": "object", "fields": fields}


def schema_of(shape: Mapping[str, Any]) -> dict[str, Any]:
    """The same form as a JSON schema, for an open model that is held to one."""
    match shape["kind"]:
        case "text":
            return {"type": "string", **({"maxLength": shape["most"]} if "most" in shape else {})}
        case "choice":
            return {"enum": list(shape["of"])}
        case "yes":
            return {"type": "boolean"}
        case "whole" | "number" as kind:
            bounds = {word: shape[name] for word, name in (("minimum", "least"), ("maximum", "most")) if name in shape}
            return {"type": "integer" if kind == "whole" else "number", **bounds}
        case "list":
            bounds = {
                word: shape[name] for word, name in (("minItems", "least"), ("maxItems", "most")) if name in shape
            }
            return {"type": "array", "items": schema_of(shape["of"]), **bounds}
        case _:
            return {
                "type": "object",
                "properties": {
                    field["name"]: schema_of(field["shape"])
                    | ({"description": field["about"]} if field["about"] else {})
                    for field in shape["fields"]
                },
                "required": [field["name"] for field in shape["fields"] if not field.get("optional")],
                "additionalProperties": False,
            }


def _within(value: float, shape: Mapping[str, Any]) -> bool:
    least, most = shape.get("least"), shape.get("most")
    return (least is None or value >= least) and (most is None or value <= most)


def holds(value: object, shape: Mapping[str, Any]) -> bool:  # noqa: PLR0911 - one answer for each kind
    """Whether an answer has exactly this form."""
    match shape["kind"]:
        case "text":
            return isinstance(value, str) and _within(len(value), shape)
        case "choice":
            return value in shape["of"]
        case "yes":
            return isinstance(value, bool)
        case "whole":
            return isinstance(value, int) and not isinstance(value, bool) and _within(value, shape)
        case "number":
            if isinstance(value, bool) or not isinstance(value, int | float):
                return False
            return (isinstance(value, int) or isfinite(value)) and _within(value, shape)
        case "list":
            if not isinstance(value, list):
                return False
            several = cast("list[object]", value)
            return _within(len(several), shape) and all(holds(one, shape["of"]) for one in several)
        case _:
            if not isinstance(value, dict):
                return False
            fields = {field["name"]: field for field in shape["fields"]}
            given = cast("dict[str, object]", value)
            return set(given) <= set(fields) and all(
                holds(given[name], field["shape"]) if given.get(name) is not None else bool(field.get("optional"))
                for name, field in fields.items()
            )


__all__ = ["UnfitShapeError", "holds", "schema_of", "shape_of"]
