"""The record that an update promised to install the desktop app when it is quit.

Historical import path of `heinzel.services.core._desktop_update_promise`, sharing its globals, classes and patch
points.
"""

import sys

from heinzel.services.core import _desktop_update_promise

UPDATE_ON_QUIT = _desktop_update_promise.UPDATE_ON_QUIT
promise_update_on_quit = _desktop_update_promise.promise_update_on_quit
update_on_quit_promised = _desktop_update_promise.update_on_quit_promised
update_on_quit_done = _desktop_update_promise.update_on_quit_done

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the moved module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _desktop_update_promise
