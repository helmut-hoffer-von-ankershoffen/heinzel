"""Historical tool Python namespace sharing policy, cache writes and patchpoints."""

import sys

from heinzel.services.install import _tool_python

HIGHEST_MINOR = _tool_python.HIGHEST_MINOR
NEED_FILENAME = _tool_python.NEED_FILENAME
PATCHES = _tool_python.PATCHES
PythonNeed = _tool_python.PythonNeed
Runner = _tool_python.Runner
managed_python = _tool_python.managed_python
managed_root = _tool_python.managed_root
newer_python = _tool_python.newer_python

sys.modules[__name__] = _tool_python
