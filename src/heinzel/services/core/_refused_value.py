"""What pydantic refuses, told without the value: it can be a token, a name or an address.

pydantic's own messages say which kind of value fits. A check of hz's own or of a plugin may quote the value, or that of
another setting. Its words are told when they stay the same for other values (`others`): then they hold none. Else only
that the value is not valid is told, and what is allowed: the choices of the setting, or its example.
"""

import json
import secrets
from collections.abc import Iterable, Mapping
from typing import Annotated, Any, cast, get_args, get_origin

from pydantic import ValidationError, WithJsonSchema
from pydantic.fields import FieldInfo
from pydantic_core import InitErrorDetails, PydanticCustomError
from pydantic_core.core_schema import ErrorType

PLAIN = frozenset(get_args(ErrorType)) - {"value_error", "assertion_error", "union_tag_invalid"}
"""pydantic's own kinds of error whose message never holds the value: not the text of somebody's own check."""
REFUSED = "refused_value"
NOT_VALID = "this value is not valid"


def without_value(
    problem: ValidationError, fields: Mapping[str, FieldInfo] | None = None, others: ValidationError | None = None
) -> ValidationError:
    """The same refusal without what was refused: not in its text, its traceback or its `errors()`.

    `others` is the refusal of the same settings with other values (`other_values`).
    """
    same = [] if others is None else [_words(error) for error in others.errors()]
    lines = [_line(error, fields or {}, constant=_words(error) in same) for error in problem.errors()]
    return ValidationError.from_exception_data(problem.title, lines, hide_input=True)


def other_values(value: object, *, names: bool = True) -> object:
    """`value` in the same shape with every text and number replaced; with `names`, a table's own keys stay."""
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, Mapping):
        table = cast("Mapping[object, object]", value)
        return {key if names else other_values(key): other_values(item, names=False) for key, item in table.items()}
    if isinstance(value, list | tuple | set | frozenset):
        return [other_values(item, names=False) for item in cast("Iterable[object]", value)]
    return secrets.randbelow(10**9) + 10**9 if isinstance(value, int | float) else secrets.token_hex(12)


def _words(error: Mapping[str, Any]) -> tuple[object, ...]:
    return error["loc"][:1], error["type"], error["msg"]


def _line(error: Mapping[str, Any], fields: Mapping[str, FieldInfo], *, constant: bool) -> InitErrorDetails:
    where = error["loc"]
    place = (*where[:1], *(part for part in where[1:] if isinstance(part, int)))  # a table's own keys are values too
    if error["type"] in PLAIN:
        return {"type": error["type"], "loc": place, "input": None, "ctx": error.get("ctx", {})}
    said = NOT_VALID if where else "these settings don't fit together"
    if error["type"] == "path_type":  # pydantic's own as well, in the words of Python
        said = "this is not a path"
    elif error["type"] == REFUSED or constant:  # told without its value before, or the same for any value
        said = str(error["msg"]).removeprefix("Value error, ").removeprefix("Assertion failed, ")
    elif where and (field := fields.get(str(where[0]))) is not None:
        said += _takes(field)
    # The message is a template to pydantic: braces in an example stand for themselves.
    return {"type": PydanticCustomError(REFUSED, "{said}", {"said": said}), "loc": place, "input": None}


def _takes(field: FieldInfo) -> str:
    """What the setting takes, as its declaration says: every choice, else an example."""
    if choices := _choices(field.annotation):
        return f"; one of: {', '.join(map(str, choices))}"
    if not field.examples:
        return ""
    example = field.examples[0]
    return f"; for example {example if isinstance(example, str) else json.dumps(example, ensure_ascii=False)}"


def _choices(annotation: object) -> list[object]:
    """The choices a type lists in its JSON schema (`WithJsonSchema`), also where it may be left out."""
    marked = get_origin(annotation) is Annotated
    for part in get_args(annotation):
        found: list[object] = []
        if not marked:
            found = _choices(part)
        elif isinstance(part, WithJsonSchema) and part.json_schema is not None:
            found = part.json_schema.get("enum", [])
        if found:
            return found
    return []
