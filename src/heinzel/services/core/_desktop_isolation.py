"""Whether a disposable session excludes the Mac's managed desktop app (`HZ_DESKTOP_ISOLATED=1`).

Heads take it through the `heinzel.kernel._desktop_isolation` facade; `heinzel.kernel._desktop_app` re-exports the
same function for its older callers.
"""

import os


def desktop_isolated() -> bool:
    """Whether this disposable session excludes the Mac's managed desktop app."""
    return os.environ.get("HZ_DESKTOP_ISOLATED") == "1"
