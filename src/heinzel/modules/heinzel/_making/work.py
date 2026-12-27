"""The one thing that was asked of this process (ADR 0236)."""

__lazy_modules__ = [
    "heinzel.modules.heinzel._making.pages",
    "heinzel.modules.heinzel._making.picture",
]

import base64
from typing import Any

from heinzel.modules.heinzel._making.pages import drawing, pdf
from heinzel.modules.heinzel._making.picture import decoded, work_on


def do(asked: dict[str, Any]) -> dict[str, object]:
    """Do it, and say what came of it."""
    if "parts" in asked:
        raw, pages = pdf(asked["parts"])
        return {"file": base64.b64encode(raw).decode("ascii"), "pages": pages}
    if "svg" in asked:
        return {"file": drawing(asked["svg"], asked["wide"], asked["high"], asked["edge"])}
    return work_on(asked, decoded(asked.get("files", [])))


__all__ = ["do"]
