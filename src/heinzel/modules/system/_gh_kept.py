"""How long an answer counts that the gh CLI keeps on disk (`gh api --cache`), shared by every process of a person.

A look nobody asked for may answer from the last ten minutes. A look a person asks for never does: on 25 December 2026
`hz system update` said "already newest" seven minutes after a release, from what the web server had asked before.

A file of its own: a published hz that finishes its update holds the older `_github` in memory, without these names.
"""

from heinzel._adapter_system import SYSTEM_CLOCK

GH_KEEPS = 600
"""For how many seconds an answer counts in a look nobody asked for."""
_person_asked_at = [float("-inf")]


def person_asks() -> None:
    """A person wants to know now: from here on no answer from before this moment counts."""
    _person_asked_at[0] = SYSTEM_CLOCK.monotonic()


def gh_keeps() -> str:
    """How old an answer on disk may be, as `gh api --cache` takes it.

    One second at least: gh then asks anew and keeps the answer, so the next scheduled look reads it, not an older one.
    """
    return f"{max(1.0, min(GH_KEEPS, SYSTEM_CLOCK.monotonic() - _person_asked_at[0])):.1f}s"
