"""Historical import path of `heinzel.heads._harness_project` (ADR 0171).

The published 0.9.52 to 0.9.57 `hz system serve` and setup import `StandardClient` and `install_project` from here
inside functions, after a wheel swap too; this path re-exports the very same objects.
"""

from heinzel.heads._harness_project import StandardClient, install_project

__all__ = ["StandardClient", "install_project"]
