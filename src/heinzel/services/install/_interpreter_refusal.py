"""What an interpreter refusal says: the cause and the fix that keeps the plugins (25i3)."""

from pathlib import Path

RESTORE = "hz system plugin restore"
"""Adds back the plugins a rebuilt tool environment dropped (25i3); every interpreter refusal names it."""


def unverified(path: Path | str, cause: str) -> str:
    """Why an interpreter can't be verified: what it is, the cause, and the fix that keeps the plugins."""
    return (
        f"The original tool interpreter {path} {cause}, so it cannot be verified; inspect the installation before "
        "updating. To move to a uv-managed Python: uv tool install --reinstall --python-preference only-managed "
        f"heinzel, then add the plugins back: {RESTORE}"
    )
