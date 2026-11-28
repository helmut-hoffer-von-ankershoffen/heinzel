"""Historical path of the standalone offline removal recovery (ADR 0131), sharing the service module's globals.

The service file stays standalone: the uninstall journal copies its exact bytes beside the recovery record before
the SDK disappears. This facade only keeps the historical import path, patchpoints and class home.
"""

import sys

from heinzel.services.install import _uninstall_recovery

MAX_BYTES = _uninstall_recovery.MAX_BYTES
MAX_FILES = _uninstall_recovery.MAX_FILES
MAX_SDK_BYTES = _uninstall_recovery.MAX_SDK_BYTES
MANAGER_COLUMNS = _uninstall_recovery.MANAGER_COLUMNS
EXPECTED_AUTHORITY = _uninstall_recovery.EXPECTED_AUTHORITY
DAEMON = _uninstall_recovery.DAEMON
WEB = _uninstall_recovery.WEB
identity = _uninstall_recovery.identity
physical = _uninstall_recovery.physical
sync = _uninstall_recovery.sync
read = _uninstall_recovery.read
write = _uninstall_recovery.write
manifest = _uninstall_recovery.manifest
python_continuity = _uninstall_recovery.python_continuity
authority_digest = _uninstall_recovery.authority_digest
MAX_DISCOVERY_ENTRIES = _uninstall_recovery.MAX_DISCOVERY_ENTRIES
MAX_DISCOVERY_SCOPES = _uninstall_recovery.MAX_DISCOVERY_SCOPES
MIN_SYSTEMD_COLUMNS = _uninstall_recovery.MIN_SYSTEMD_COLUMNS
verify_discovery_scopes = _uninstall_recovery.verify_discovery_scopes
managers_absent = _uninstall_recovery.managers_absent
manager_properties = _uninstall_recovery.manager_properties
manager_identity_matches = _uninstall_recovery.manager_identity_matches
gate_paths = _uninstall_recovery.gate_paths
publish_gate = _uninstall_recovery.publish_gate
require_gates = _uninstall_recovery.require_gates
finish_gate_cleanup = _uninstall_recovery.finish_gate_cleanup
recover = _uninstall_recovery.recover

# The recovery script cannot import Heinzel, so its classes (the manifest walker) get their historical home here.
for _value in tuple(vars(_uninstall_recovery).values()):
    if isinstance(_value, type) and _value.__module__ == _uninstall_recovery.__name__:
        _value.__module__ = __name__

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the service module's
# globals, so a patch set at either path reaches every caller, including the journal's copy source.
sys.modules[__name__] = _uninstall_recovery
