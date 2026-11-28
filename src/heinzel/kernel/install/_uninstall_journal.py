"""Historical path of the durable uninstall coordinator (ADR 0131), sharing the service module's globals."""

import sys

from heinzel.services.core import _private_control
from heinzel.services.install import _installation_continuity, _offline_remover, _removal_journal, _tool_uninstall
from heinzel.services.install import _uninstall_recovery as _recovery

RemovalCapture = _removal_journal.RemovalCapture
RemovalJournal = _removal_journal.RemovalJournal
VerifiedUV = _offline_remover.VerifiedUV
OwnedFile = _tool_uninstall.OwnedFile
fsync_directory = _offline_remover.fsync_directory
owned_file = _tool_uninstall.owned_file
private_directory = _private_control.private_directory
recovery = _recovery
tool_python = _installation_continuity.tool_python

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the service module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _removal_journal
