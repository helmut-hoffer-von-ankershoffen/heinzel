"""The record of an automatic desktop app update that did not end well.

Published import path of `heinzel.services.core._desktop_update_failure`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.services.core import _desktop_update_failure

DesktopUpdateFailure = _desktop_update_failure.DesktopUpdateFailure
may_replace_app = _desktop_update_failure.may_replace_app
desktop_update_failure = _desktop_update_failure.desktop_update_failure
desktop_update_started = _desktop_update_failure.desktop_update_started
desktop_update_failed = _desktop_update_failure.desktop_update_failed
desktop_update_succeeded = _desktop_update_failure.desktop_update_succeeded

# Explicit re-exports advertise the API to static consumers. Runtime imports share the moved module's globals.
sys.modules[__name__] = _desktop_update_failure
