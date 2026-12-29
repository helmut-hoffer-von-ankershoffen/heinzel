"""The model an entry of a Heinzel's own schedule wakes on, beside the entry in its record.

A file of its own, which no published hz has loaded (ADR 0180): `_own_journal` of an older hz, still
in memory after an update, lacks these.
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_model",
    "heinzel.modules.heinzel._own_models",
]

from typing import TYPE_CHECKING, Any

from heinzel.modules.heinzel._job_model import as_chosen
from heinzel.modules.heinzel._own_models import OwnEntry

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import JsonValue


def model_beside(entry: OwnEntry) -> "dict[str, JsonValue]":
    """What the entry wakes on, for the record that holds its text."""
    chosen = getattr(entry, "runs_on", None)  # an entry of an older hz has none
    return {"runs_on": chosen.model_dump(mode="json")} if chosen is not None else {}


def with_its_model(body: object, beside: "Mapping[str, Any]") -> OwnEntry:
    """An entry as its record holds it, with the model that stands beside it."""
    entry = OwnEntry.model_validate(body)
    if "runs_on" not in OwnEntry.model_fields:
        return entry
    return entry.model_copy(update={"runs_on": as_chosen(beside.get("runs_on"))})
