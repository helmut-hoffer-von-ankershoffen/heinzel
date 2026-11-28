"""Free-form TOML and JSON a plugin source or catalog holds, read as tables and lists that are empty when absent."""

import tomllib
from typing import cast


def dicts(value: object) -> list[dict[str, object]]:
    """The objects in a free-form JSON or TOML list; anything else yields none."""
    if not isinstance(value, list):
        return []
    return [cast("dict[str, object]", item) for item in cast("list[object]", value) if isinstance(item, dict)]


def toml(text: str | None) -> dict[str, object]:
    """A TOML document as a table; empty if it is absent or invalid."""
    if text is None:
        return {}
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        return {}


def table(document: dict[str, object], key: str) -> dict[str, object]:
    """The table under `key`; empty if there is none."""
    value = document.get(key)
    return cast("dict[str, object]", value) if isinstance(value, dict) else {}
