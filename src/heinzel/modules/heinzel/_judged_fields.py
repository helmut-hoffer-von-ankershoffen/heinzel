"""What a wish says about the model a new job runs on.

A file of its own, which no published hz has loaded (ADR 0180): `_crew_schemas` of an older hz, still
in memory after an update, lacks it.
"""

from typing import Final

JUDGED: Final = frozenset({"model", "version", "effort", "why_model"})
"""What a new job runs on (`_job_judged`)."""
