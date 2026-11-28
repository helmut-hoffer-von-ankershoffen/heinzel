"""Historical path of the offline tool removal, sharing the service module's globals and patchpoints."""

import sys

from heinzel.services.install import _tool_uninstall

physical_directory = _tool_uninstall.physical_directory
OwnedFile = _tool_uninstall.OwnedFile
owned_file = _tool_uninstall.owned_file
remove_owned_file = _tool_uninstall.remove_owned_file

# Explicit re-exports advertise the historical API to static consumers. Runtime imports share the service module's
# globals, so a patch set at either path reaches every caller.
sys.modules[__name__] = _tool_uninstall
