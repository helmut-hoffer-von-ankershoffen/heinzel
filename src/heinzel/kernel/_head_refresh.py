"""After an update, each installed long-running head reports whether it now runs the installed version (ADR 0116).

Historical import path of `heinzel.spec._head_refresh`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.spec import _head_refresh

HeadName = _head_refresh.HeadName
HeadState = _head_refresh.HeadState
HeadRefresh = _head_refresh.HeadRefresh
NotifierHeadRefresh = _head_refresh.NotifierHeadRefresh
WebHeadRefresh = _head_refresh.WebHeadRefresh

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the moved module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _head_refresh
