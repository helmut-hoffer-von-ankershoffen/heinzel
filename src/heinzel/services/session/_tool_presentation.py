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
