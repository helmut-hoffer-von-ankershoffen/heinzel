"""Interpret dependency injection annotations, including caller and service contracts.

Historical import path of `heinzel.services.core._injection_types`, sharing its globals, functions and patch points.
"""

import sys

from heinzel.services.core import _injection_types

service_contract = _injection_types.service_contract
is_caller = _injection_types.is_caller
injected_type = _injection_types.injected_type
provided_types = _injection_types.provided_types

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the moved module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _injection_types
