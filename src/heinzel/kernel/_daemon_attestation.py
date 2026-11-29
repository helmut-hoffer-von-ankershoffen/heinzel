"""Read-only daemon status and separate trusted installation handover contracts.

Historical import path of `heinzel.spec._daemon_attestation`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.spec import _daemon_attestation

DaemonStatusAttestation = _daemon_attestation.DaemonStatusAttestation
DaemonAttestation = _daemon_attestation.DaemonAttestation
DaemonHandoverPlan = _daemon_attestation.DaemonHandoverPlan
DaemonHandoverRequest = _daemon_attestation.DaemonHandoverRequest
DaemonHandoverObservation = _daemon_attestation.DaemonHandoverObservation
DaemonHandoverAssessment = _daemon_attestation.DaemonHandoverAssessment
DaemonMutationScope = _daemon_attestation.DaemonMutationScope
DaemonLifecycleWait = _daemon_attestation.DaemonLifecycleWait
DaemonInstallationLifecycle = _daemon_attestation.DaemonInstallationLifecycle

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the moved module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _daemon_attestation
