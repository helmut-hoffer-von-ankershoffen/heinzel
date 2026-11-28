"""Portable provider text validation with historical patch points (ADR 0028)."""

import sys
import unicodedata
from types import ModuleType
from typing import cast

__all__ = ["provider_bounded", "provider_one_line"]


def _unicode_data() -> ModuleType:
    # A resident facade remains authoritative when its globals have been patched.
    resident = sys.modules.get("heinzel.kernel._protocols")
    return cast("ModuleType", getattr(resident, "unicodedata", unicodedata))


def provider_one_line(value: str | None, what: str, limit: int) -> str | None:
    """Validate a provider title or location as bounded single-line text.

    Raises:
        ValueError: If the text contains controls or exceeds the limit.
    """
    if value is None:
        return None
    multiline = len(value.splitlines()) > 1
    if not multiline and value:
        category = _unicode_data().category
        has_controls = any(category(c) == "Cc" for c in value)
    else:
        has_controls = False
    if multiline or has_controls:
        msg = f"{what} must be one line, without control characters"
        raise ValueError(msg)
    if len(value) > limit:
        msg = f"{what} has more than {limit} characters"
        raise ValueError(msg)
    return value.strip()


def provider_bounded(value: str | None, what: str, limit: int) -> str | None:
    """Validate a provider text length.

    Raises:
        ValueError: If the text exceeds the limit.
    """
    if value is not None and len(value) > limit:
        msg = f"{what} has more than {limit:,} characters"
        raise ValueError(msg)
    return value


provider_one_line.__module__ = "heinzel.kernel._protocols"
provider_bounded.__module__ = "heinzel.kernel._protocols"

# Old installations may still own either callable, including a patched one.
# Preserve those objects for leaf imports as well as the historical facade.
_resident = sys.modules.get("heinzel.kernel._protocols")
provider_one_line = getattr(_resident, "provider_one_line", getattr(_resident, "_one_line", provider_one_line))
provider_bounded = getattr(_resident, "provider_bounded", getattr(_resident, "_bounded", provider_bounded))
