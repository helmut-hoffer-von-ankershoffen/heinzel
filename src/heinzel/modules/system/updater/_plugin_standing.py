"""Describe an unchanged plugin in update progress and results."""

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from heinzel.modules.system._models import PluginUpdate


def standing(update: "PluginUpdate") -> str:
    """Describe an unchanged plugin using its check and pin evidence.

    After an in-place update, the renderer passes a plugin model of the old release: this reads only the fields
    0.9.66, the oldest release that updates (ADR 0180), has.
    """
    version = update.after or "version unknown"
    if update.status == "skipped":
        return f"skipped, kept at {version}: its repository was not read"
    if not update.checked:
        return f"not updated ({version}): the plugin update stopped before it; newer releases not checked"
    if update.pinned is not None:
        return f"kept at {version} (pinned to {update.pinned}; newer releases not checked)"
    return f"already newest ({version})"
