"""What pydantic refuses, told without the value: it can be a token, a name or an address.

pydantic's own messages say which kind of value fits. A check of hz's own or of a plugin often quotes the value, so of
those only that the value is not valid is told, and an example if the setting has one.
"""

import json
from collections.abc import Mapping
from typing import Any, get_args

from pydantic import ValidationError
from pydantic.fields import FieldInfo
from pydantic_core import InitErrorDetails, PydanticCustomError
from pydantic_core.core_schema import ErrorType

PLAIN = frozenset(get_args(ErrorType)) - {"value_error", "assertion_error", "union_tag_invalid"}
"""pydantic's own kinds of error whose message never holds the value: not the text of somebody's own check."""
REFUSED = "refused_value"
NOT_VALID = "this value is not valid"


def without_value(problem: ValidationError, fields: Mapping[str, FieldInfo] | None = None) -> ValidationError:
    """The same refusal without what was refused: not in its text, its traceback or its `errors()`."""
    lines = [_line(error, fields or {}) for error in problem.errors()]
    return ValidationError.from_exception_data(problem.title, lines, hide_input=True)


def _line(error: Mapping[str, Any], fields: Mapping[str, FieldInfo]) -> InitErrorDetails:
    where = error["loc"]
    place = (*where[:1], *(part for part in where[1:] if isinstance(part, int)))  # a table's own keys are values too
    if error["type"] in PLAIN:
        return {"type": error["type"], "loc": place, "input": None, "ctx": error.get("ctx", {})}
    said = NOT_VALID if where else "these settings don't fit together"
    if error["type"] == REFUSED:  # told without its value before
        said = str(error["msg"])
    elif where and (field := fields.get(str(where[0]))) is not None and field.examples:
        example = field.examples[0]
        said += f"; for example {example if isinstance(example, str) else json.dumps(example, ensure_ascii=False)}"
    # The message is a template to pydantic: braces in an example stand for themselves.
    return {"type": PydanticCustomError(REFUSED, "{said}", {"said": said}), "loc": place, "input": None}
