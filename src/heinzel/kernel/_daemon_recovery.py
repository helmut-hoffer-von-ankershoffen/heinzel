"""Narrow explicit owner recovery of legacy daemon integration (ADR 0132).

Historical import path of `heinzel.spec._daemon_recovery`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.spec import _daemon_recovery

DaemonRecoverySelection = _daemon_recovery.DaemonRecoverySelection
DaemonRecoveryPlan = _daemon_recovery.DaemonRecoveryPlan
DaemonRecoveryResult = _daemon_recovery.DaemonRecoveryResult
DaemonLegacyRecovery = _daemon_recovery.DaemonLegacyRecovery
DaemonPackageHandoverRecovery = _daemon_recovery.DaemonPackageHandoverRecovery
DaemonInterruptedUpdateRecovery = _daemon_recovery.DaemonInterruptedUpdateRecovery

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the moved module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _daemon_recovery
