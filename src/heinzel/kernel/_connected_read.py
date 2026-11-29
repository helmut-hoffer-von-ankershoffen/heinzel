"""Public contracts for privately reviewed, owner-bound connected reads.

Historical import path of `heinzel.spec._connected_read`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.spec import _connected_read

ConnectedItemIdentity = _connected_read.ConnectedItemIdentity
ConnectedReadReview = _connected_read.ConnectedReadReview
ConnectedReadMethod = _connected_read.ConnectedReadMethod
ConnectedReadLease = _connected_read.ConnectedReadLease
ConnectedReadService = _connected_read.ConnectedReadService

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the moved module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _connected_read
