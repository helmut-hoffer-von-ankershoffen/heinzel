"""Feature flags: big work merges dark and stays off until someone switches it on by name (ADR 0115, published path).

The flags and their checks live in `heinzel.spec._feature_flags`: register a flag there. The functions read `FEATURES`
and `RETIRED_FEATURES` here at call time, so setting one here (a test's `monkeypatch`) still applies.
"""

from heinzel.kernel._settings import Settings
from heinzel.spec._feature_flags import (
    FEATURES,
    RETIRED_FEATURES,
    feature_catalog,
    feature_enabled,
    unknown_features,
)

__all__ = ["FEATURES", "RETIRED_FEATURES", "Settings", "feature_catalog", "feature_enabled", "unknown_features"]
