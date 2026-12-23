"""The texts every place that names a meeting has in common, and how to find an age in one again.

A file of its own: a published hz that has replaced its files still holds its older `_meeting_events` in memory, which
lacks these names (`tests/unit/cross_version_imports_test.py`).
"""

import re

AS_OF = " \u00b7 as of "
"""Between a title and the time its calendar was read, while that can't be read; the apps know it too."""

PRIVATE_TITLE = "Private meeting"
"""What a notification calls a meeting the calendar marks private: it stands on a locked or shared screen."""

_AGE = re.compile(r"as of (?:\w+ )?\d\d:\d\d")


def age_in(line: str | None) -> str | None:
    """The "as of 09:40" a title ends with or a place line begins with; a title that says "as of March" has none."""
    parts = (line or "").split(" \u00b7 ")
    return next((part for part in (parts[0], parts[-1]) if _AGE.fullmatch(part)), None)


def without_age(title: str) -> str:
    """The title as the calendar has it."""
    age = age_in(title)
    return title if age is None else title.removesuffix(f" \u00b7 {age}")
