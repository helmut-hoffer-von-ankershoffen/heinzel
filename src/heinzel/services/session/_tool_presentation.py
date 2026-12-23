"""Tool presentation from plain data and caller-owned formatting policy (ADR 0045)."""

import inspect
import json
import shlex
from collections.abc import Callable, Mapping, Sequence
from typing import Any, cast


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


def runnable_command(path: Sequence[str], parameters: Sequence[inspect.Parameter], arguments: Mapping[str, Any]) -> str:
    """The call as one line the CLI takes, for a person to run; `command_words` only describes a call.

    A required parameter is the CLI's argument, any other an option: a switch without a value, a list once per item,
    and nothing at all where the value is the default.
    """
    given = [(p, arguments.get(p.name)) for p in parameters]
    options: list[str] = []
    for parameter, value in given:
        if parameter.default is inspect.Parameter.empty or value is None or value == parameter.default:
            continue
        name = parameter.name.replace("_", "-")
        if isinstance(value, bool):
            options.append(f"--{name}" if value else f"--no-{name}")
        else:
            for item in cast("list[object]", value) if isinstance(value, list) else [value]:
                options += [f"--{name}", shlex.quote(_word(item))]
    words = [_word(value) for p, value in given if p.default is inspect.Parameter.empty and value is not None]
    end = ["--"] if any(word.startswith("-") for word in words) else []
    return " ".join(["hz", *path, *options, *end, *map(shlex.quote, words)])


_SHOWN = object()
"""No value equals it, so an argument with its default is written too."""


def whole_command(path: Sequence[str], parameters: Sequence[inspect.Parameter], arguments: Mapping[str, Any]) -> str:
    """`runnable_command` with every argument the call has, also a default: what a person confirms is the whole call."""
    told = [p if p.default is inspect.Parameter.empty else p.replace(default=_SHOWN) for p in parameters]
    return runnable_command(path, told, arguments)


def _word(value: object) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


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
