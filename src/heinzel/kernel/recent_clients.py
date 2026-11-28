"""Public, ephemeral evidence for one workspace server, independent of pairing.

Historical import path of `heinzel.services.core._recent_clients`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.services.core import _recent_clients

FRESH_FOR = _recent_clients.FRESH_FOR
RETAIN_FOR = _recent_clients.RETAIN_FOR
MAX_OBSERVATIONS = _recent_clients.MAX_OBSERVATIONS
MAX_HEADER = _recent_clients.MAX_HEADER
MAX_FIELD = _recent_clients.MAX_FIELD
ClientLabels = _recent_clients.ClientLabels
parse_client_labels = _recent_clients.parse_client_labels
Platform = _recent_clients.Platform
platform_of = _recent_clients.platform_of
ClientObservation = _recent_clients.ClientObservation
RecentClient = _recent_clients.RecentClient
RecentUse = _recent_clients.RecentUse
recent_clients = _recent_clients.recent_clients

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the moved module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _recent_clients
