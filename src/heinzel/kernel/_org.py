"""Where the person's team repository is checked out, and what it recommends: what modules ask for by type.

Historical import path of `heinzel.spec._org`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.spec import _org

RecommendationKind = _org.RecommendationKind
Recommendation = _org.Recommendation
OrgContext = _org.OrgContext
CalendarSpeaker = _org.CalendarSpeaker
CalendarHeinzel = _org.CalendarHeinzel
TeamPromise = _org.TeamPromise
TeamPromises = _org.TeamPromises

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the moved module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _org
