"""Host execution marker for source-captured plugin initialization.

Historical import path of `heinzel.services.core._captured_source`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.services.core import _captured_source

executing_captured_source = _captured_source.executing_captured_source
captured_source_active = _captured_source.captured_source_active

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the moved module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _captured_source
