"""Kernel settings: the `[hz]` table of the configuration files and `HZ_*` environment variables (published path).

`Settings` lives in `heinzel.services.core._settings` and keeps this module as its `__module__`; its default folders
read `platformdirs` here at call time, so setting it here (a test's `monkeypatch`) still applies.
"""

import platformdirs

from heinzel.services.core._settings import Settings
from heinzel.spec._config import APP_NAME, ModuleSettings

__all__ = ["APP_NAME", "ModuleSettings", "Settings", "platformdirs"]
