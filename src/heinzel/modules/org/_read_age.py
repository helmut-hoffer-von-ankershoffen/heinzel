"""How old a calendar's read may be to act by it.

A file of its own: a published hz that has replaced its files still holds its older `_steady` in memory, which lacks
this name (`tests/unit/cross_version_imports_test.py`).
"""

from datetime import timedelta

FRESH = timedelta(minutes=2)
"""How old a failing calendar's last good read may be to send or move something by it."""
