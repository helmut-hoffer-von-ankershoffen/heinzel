"""Where in its settings an invalid value stands.

A file of its own, which no published hz has loaded: one that updates in place finishes on the new files beside its old
modules, and this name is in none of those (ADR 0180).
"""

from pydantic import ValidationError

from heinzel.services.core._refused_value import without_value


def placed(problem: ValidationError) -> str:
    """Which settings and where in them the first problem is, down to the item of a list: `ClockSettings zones.0`."""
    return f"{problem.title} {'.'.join(map(str, without_value(problem).errors()[0]['loc']))}".rstrip()
