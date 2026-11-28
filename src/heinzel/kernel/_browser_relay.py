"""How a process without the desktop's bridge reaches the one that has it (ADR 0162, with ADR 0117's rules).

Historical import path of `heinzel.services.core._browser_relay`, sharing its globals, classes and patch points.
"""

import sys

from heinzel.services.core import _browser_relay

REQUEST_LIMIT = _browser_relay.REQUEST_LIMIT
ANSWER_LIMIT = _browser_relay.ANSWER_LIMIT
RECORD = _browser_relay.RECORD
CONNECTIONS = _browser_relay.CONNECTIONS
CONNECT_SECONDS = _browser_relay.CONNECT_SECONDS
REQUEST_SECONDS = _browser_relay.REQUEST_SECONDS
ANSWER_SECONDS = _browser_relay.ANSWER_SECONDS
RelayHandler = _browser_relay.RelayHandler
serving = _browser_relay.serving
peer_uid = _browser_relay.peer_uid
BrowserRelay = _browser_relay.BrowserRelay
relay = _browser_relay.relay

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the service module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _browser_relay
