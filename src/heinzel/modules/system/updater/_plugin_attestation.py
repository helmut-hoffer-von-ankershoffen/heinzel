"""What hz up to 0.9.98 asks here about a plugin's build, kept only so that it can go on after it replaced its files.

Nothing in this release uses it: a release's own digests say the same (ADR 0137, amended 18 Dec). An hz up to 0.9.98
that takes every early release asks it before it installs a plugin released minutes ago, so the module and its two names
stay until updates no longer start from a release that imports them (`tests/unit/cross_version_imports_test.py`).
"""

from collections.abc import Callable
from typing import Any

BASE = "repos/helmut-hoffer-von-ankershoffen/heinzel-plugins"


def attested(github: Callable[[str], Any], digest: str) -> bool:
    """No: nothing is proven here any more, so that hz lets the release grow old enough first."""
    del github, digest
    return False
