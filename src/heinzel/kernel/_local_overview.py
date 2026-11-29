"""Local overview contracts and inert extension records (ADR 0119).

Historical import path of `heinzel.services.core._local_overview`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.services.core import _local_overview

ObservationState = _local_overview.ObservationState
STATES = _local_overview.STATES
MAX_RECORD_BYTES = _local_overview.MAX_RECORD_BYTES
MAX_RECORDS = _local_overview.MAX_RECORDS
LocalObservation = _local_overview.LocalObservation
DaemonOverview = _local_overview.DaemonOverview
WebOverview = _local_overview.WebOverview
CachedOverviewLet = _local_overview.CachedOverviewLet
cached_observation = _local_overview.cached_observation

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the moved module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _local_overview
