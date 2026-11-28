"""Host-owned configured API identity and one-use provider construction contract.

Historical import path of `heinzel.spec._api_access`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.spec import _api_access

ConfiguredApiSnapshot = _api_access.ConfiguredApiSnapshot
ConfiguredApiLease = _api_access.ConfiguredApiLease
ConfiguredApiAccess = _api_access.ConfiguredApiAccess

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the moved module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _api_access
