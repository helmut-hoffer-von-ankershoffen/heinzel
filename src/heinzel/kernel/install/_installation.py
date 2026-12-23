"""Historical path of the installer (ADR 0006), sharing the service module's globals, classes and patch points.

How Heinzelmännchen is installed and the uv commands that change it live in `heinzel.services.install._installation`
(K2b). This module keeps every historical import, the classes' home for pickles and resident generations, and one
namespace, so a patch set at either path reaches every caller and the leaves the installer was split into.
"""

import sys

from heinzel.services.install import _installation

CORE_DISTRIBUTION = _installation.CORE_DISTRIBUTION
EDGE_WHEEL_PREFIX = _installation.EDGE_WHEEL_PREFIX
CorePin = _installation.CorePin
IndexPluginPin = _installation.IndexPluginPin
Installation = _installation.Installation
PinKind = _installation.PinKind
RECEIPT_FILENAME = _installation.RECEIPT_FILENAME
Runner = _installation.Runner
COMMAND_TIMEOUT = _installation.COMMAND_TIMEOUT
HZ_TIMEOUT = _installation.HZ_TIMEOUT
ToolConstraintPolicy = _installation.ToolConstraintPolicy
field = _installation.field
pin_from_receipt = _installation.pin_from_receipt
requirement_from_receipt = _installation.requirement_from_receipt

# Explicit re-exports advertise the public historical API to static consumers; private names resolve at runtime,
# since runtime imports share the service module.
sys.modules[__name__] = _installation
