"""Implementation-free declarations for external tools, shared by Core and plugin modules (ADR 0112).

Historical import path of `heinzel.spec._prerequisites`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.spec import _prerequisites

PrerequisiteContext = _prerequisites.PrerequisiteContext
PREREQUISITE_CONTEXTS = _prerequisites.PREREQUISITE_CONTEXTS
PrerequisiteStatus = _prerequisites.PrerequisiteStatus
PREREQUISITE_READY = _prerequisites.PREREQUISITE_READY
VERSION_PROBES = _prerequisites.VERSION_PROBES
Homebrew = _prerequisites.Homebrew
ManualInstall = _prerequisites.ManualInstall
PrerequisiteLet = _prerequisites.PrerequisiteLet
PrerequisiteDefinition = _prerequisites.PrerequisiteDefinition
PrerequisiteCheck = _prerequisites.PrerequisiteCheck
PrerequisiteReport = _prerequisites.PrerequisiteReport
PrerequisiteService = _prerequisites.PrerequisiteService

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the moved module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _prerequisites
