"""A plugin's own icons, for the heads and modules; the code is `heinzel.services.look._plugin_icons` (ADR 0056).

A module of its own, not names of `heinzel.kernel`: a running older hz that loads the new web head during its update
holds the older `heinzel.kernel`, and loads this file fresh.
"""

from heinzel.services.look._plugin_icons import (
    ICON_CSP,
    ICON_ROUTE,
    MAX_ICON_BYTES,
    icon_digest,
    icons_package,
    plugin_icon_problems,
    plugin_icon_url,
    read_plugin_icon,
)

__all__ = [
    "ICON_CSP",
    "ICON_ROUTE",
    "MAX_ICON_BYTES",
    "icon_digest",
    "icons_package",
    "plugin_icon_problems",
    "plugin_icon_url",
    "read_plugin_icon",
]
