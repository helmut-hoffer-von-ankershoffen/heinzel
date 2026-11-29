"""A private, comparable snapshot of the owning runner module's current configuration.

Historical import path of `heinzel.services.core._runner_snapshot`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.services.core import _runner_snapshot

RunnerSnapshot = _runner_snapshot.RunnerSnapshot
RunnerSnapshotProvider = _runner_snapshot.RunnerSnapshotProvider

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the moved module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _runner_snapshot
