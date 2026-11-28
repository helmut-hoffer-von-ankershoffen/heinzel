"""Portable installation declarations shared by receipt policy and host mutation (ADR 0006)."""

import sys as _sys
from dataclasses import dataclass, field
from typing import Any, cast


def published[T](contract: type[T]) -> type[T]:
    """Keep the historical installer path as the class's home; reuse the class a resident generation holds."""
    contract.__module__ = "heinzel.kernel.install._installation"
    resident = _sys.modules.get(contract.__module__)
    if resident is None:
        return contract
    return cast("type[T]", vars(resident).get(contract.__name__, contract))


@published
@dataclass(frozen=True, slots=True)
class ToolConstraintPolicy:
    """Opaque snapshot of the validated pre-mutation receipt constraints."""

    present: bool
    entries: tuple[str, ...] = field(repr=False)


def validate_receipt_policy(data: dict[str, Any]) -> dict[str, Any]:
    """Return the original tool table after checking the supported resolver policy.

    Raises:
        KeyError: If the receipt omits its tool table.
        TypeError: If the tool table is malformed.
        ValueError: If the receipt asks for an unsupported policy.
    """
    tool = data["tool"]
    if not isinstance(tool, dict):
        msg = "The receipt policy is malformed."
        raise TypeError(msg)
    tool = cast("dict[str, Any]", tool)
    known = {
        "requirements",
        "constraints",
        "overrides",
        "excludes",
        "build-constraint-dependencies",
        "python",
        "entrypoints",
        "options",
    }
    if set(tool) - known:
        msg = "The receipt has an unsupported policy field."
        raise ValueError(msg)
    for key in ("overrides", "excludes", "build-constraint-dependencies"):
        value = tool.get(key, [])
        if not isinstance(value, list) or value:
            msg = "The receipt has unsupported resolver policy."
            raise ValueError(msg)
    options = tool.get("options", {})
    if not isinstance(options, dict) or options:
        msg = "The receipt has unsupported tool options."
        raise ValueError(msg)
    return tool
