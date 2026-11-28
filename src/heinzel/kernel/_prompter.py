"""Published compatibility path for the shared prompter service."""

import sys

from heinzel.services.core import _prompter as _implementation
from heinzel.services.core._prompter import (
    INTERRUPT,
    NO,
    NONE,
    SECRET_KEY,
    YES,
    Prompter,
    ScriptedPrompter,
    ScriptExhausted,
    Validate,
    _bounds,
    _check_options,
    _index,
    _parts,
    _pick,
    _prompt,
    _typed,
    _unknown,
)

__all__ = [
    "INTERRUPT",
    "NO",
    "NONE",
    "SECRET_KEY",
    "YES",
    "Prompter",
    "ScriptExhausted",
    "ScriptedPrompter",
    "Validate",
    "_bounds",
    "_check_options",
    "_index",
    "_parts",
    "_pick",
    "_prompt",
    "_typed",
    "_unknown",
]

# Both import paths share globals, including hooks read by existing instances.
_implementation.__name__ = __name__
sys.modules[__name__] = _implementation
