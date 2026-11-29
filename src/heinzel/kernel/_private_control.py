"""Historical path of the owner-only Unix control (ADR 0117), sharing the service module's globals and patchpoints."""

import sys

from heinzel.services.core import _private_control

LIMIT = _private_control.LIMIT
PrivateControl = _private_control.PrivateControl
private_directory = _private_control.private_directory
private_lock = _private_control.private_lock
private_read = _private_control.private_read
private_socket_directory = _private_control.private_socket_directory
private_write = _private_control.private_write

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the service module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _private_control
