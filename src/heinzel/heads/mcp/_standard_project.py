"""Published compatibility path for the coding-tool project installer, now `heinzel.heads._harness_project` (ADR 0171).

A process of an older release imports this path while it finishes its update on the current tree.
"""

import sys

from heinzel.heads import _harness_project as _implementation
from heinzel.heads._harness_project import StandardClient, install_project

__all__ = ["StandardClient", "install_project"]

sys.modules[__name__] = _implementation
