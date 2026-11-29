"""Tool presentation from plain data and caller-owned formatting policy (ADR 0045)."""

from collections.abc import Callable, Mapping, Sequence
from typing import Any


def command_words(
    path: Sequence[str],
    arguments: Mapping[str, Any],
    *,
    dumps: Callable[..., str],
    quote: Callable[[str], str],
) -> str:
    """Render a CLI path and ordered arguments as shell words."""
    words = ["hz", *path]
    for name, value in arguments.items():
        if value is None:
            continue
        text = value if isinstance(value, str) else dumps(value, ensure_ascii=False)
        words += [f"--{name.replace('_', '-')}", quote(text)]
    return " ".join(words)


def result_text(
    result: object,
    *,
    serialize: Callable[..., Any],
    dumps: Callable[..., str],
    redact: Callable[[str], str],
    limit: int,
) -> str:
    """Serialize and redact the complete result before applying the caller's limit."""
    text = redact(dumps(serialize(result, fallback=str), ensure_ascii=False))
    return text[:limit] + ("…(cut)" if len(text) > limit else "")


def pre_parsed(
    arguments: Mapping[str, Any], fields: Mapping[str, Any], *, loads: Callable[[str], Any]
) -> dict[str, Any]:
    """Parse a list or object an agent sent as a JSON string, as the MCP SDK does, so both paths read it alike.

    Decided on the model's field (`fields`, a pydantic model's `model_fields`), as the SDK does, so
    `Annotated[str, Field(...)]` counts as a string and keeps its value; never to a bare string or number either:
    `"5"` stays as it came.
    """
    parsed = dict(arguments)
    for name, value in arguments.items():
        field = fields.get(name)
        if field is None or not isinstance(value, str) or field.annotation is str:
            continue
        try:
            decoded = loads(value)
        except (ValueError, RecursionError):
            continue
        if not isinstance(decoded, str | int | float):
            parsed[name] = decoded
    return parsed
