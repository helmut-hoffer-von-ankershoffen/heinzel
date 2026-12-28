"""The skills of the shared folder for the person's own AI over MCP (ADR 0237).

It reads the same copy as a command (`_skill_closed`). Apart from it because only this part needs `SkillFolders`: an hz
that has just updated itself still has the older `heinzel.spec` in memory, and its turns load `_skill_closed`. From
0.9.99rc88 on, an hz whose files are replaced beneath it may hold an older one of this file in memory (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._skill_shelf",
]

import logging
from pathlib import Path
from typing import override

from heinzel import CurrentUser, HeinzelError, Kernel
from heinzel.modules.heinzel._skill_shelf import SkillShelf
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import log_event
from heinzel.spec._skill_declarations import SkillFolders

logger = logging.getLogger(__name__)


class SharedSkills(SkillFolders):
    """The skills of the shared folder, for whatever reads a person's own skills."""

    def __init__(self, kernel: Kernel) -> None:
        """Keep the kernel; who is signed in is asked each time."""
        self._kernel = kernel

    @override
    def ready(self) -> list[Path]:
        """The folder of each skill that counts."""
        try:
            self._kernel.resolve(CurrentUser).context()
        except HeinzelError:
            return []  # nobody is signed in, so there is no folder to look at
        try:
            return list(SkillShelf(self._kernel).lay_out().values())
        except (HeinzelError, OSError) as exc:
            log_event(logger, "heinzel.skills.not.there", level=logging.WARNING, error=broke(exc))
            return []


__all__ = ["SharedSkills"]
