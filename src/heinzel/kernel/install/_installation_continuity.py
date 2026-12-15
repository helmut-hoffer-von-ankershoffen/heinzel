"""Historical continuity namespace, sharing all policy, caches and patchpoints."""

import sys

from heinzel.services.install import _installation_continuity

clear_stale_pending = _installation_continuity.clear_stale_pending
content_fingerprint = _installation_continuity.content_fingerprint
external_python = _installation_continuity.external_python
fingerprint = _installation_continuity.fingerprint
kept_records = _installation_continuity.kept_records
matches = _installation_continuity.matches
put_back_records = _installation_continuity.put_back_records
read_fingerprint = _installation_continuity.read_fingerprint
record = _installation_continuity.record
replace_receipt = _installation_continuity.replace_receipt
tool_python = _installation_continuity.tool_python

# Explicit re-exports advertise the historical API to static consumers. Runtime
# imports still share the service module's globals, caches and patchpoints.
sys.modules[__name__] = _installation_continuity
