"""Whether outside agents are let in at all: on for the programs of this person on this Mac, off for tokens (ADR 0247).

Both are settings of the person's own files, read afresh at every call; a project's can't say them.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from pathlib import Path

from heinzel import HeinzelError, ModuleSettings
from heinzel.services.core._config import Config

_SECTION = "heinzel"


class _Switches(ModuleSettings):
    """The two settings alone, so that a mistake in another one of the section does not answer for them."""

    outside_agents: bool = True
    outside_agents_over_http: bool = False


def lets_in(*, token: bool = False) -> bool:
    """Whether they count now; `token`: for one that comes over HTTP. Off when the settings can't be read."""
    try:
        now = Config.load(Path.home()).settings(_Switches, _SECTION)
    except (HeinzelError, OSError, ValueError):
        return False
    return now.outside_agents and (now.outside_agents_over_http or not token)


__all__ = ["lets_in"]
