"""Pluggy hook specifications. Modules implement them; most module authors never need to know (published path).

`Spec` and the markers live in `heinzel.spec._lets`; `Spec` keeps this module as its `__module__`.
"""

from collections.abc import Sequence

import pluggy

from heinzel.kernel._lets import Let
from heinzel.spec._lets import PROJECT_NAME, Spec, hookimpl, hookspec

__all__ = ["PROJECT_NAME", "Let", "Sequence", "Spec", "hookimpl", "hookspec", "pluggy"]
