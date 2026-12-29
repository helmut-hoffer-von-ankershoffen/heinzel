"""Whether a day is one of those of the month on which something comes.

A file of its own, which no published hz has loaded (ADR 0180): `_one_day` of an older hz, still
in memory after an update, lacks it.
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._own_months",
]

from datetime import date
from typing import TYPE_CHECKING

from heinzel.modules.heinzel._own_months import is_one_of

if TYPE_CHECKING:
    from heinzel.modules.heinzel._job_models import JobWhen


def in_its_month(when: "JobWhen", day: date) -> bool:
    """Whether this is one of the days of the month it comes on; every day is where none are named."""
    named = getattr(when, "of_month", None)
    return not named or is_one_of(named, day)
