"""Why a job can't go by its skill now: it is in the trash, or switched off for this Heinzel (ADR 0237).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._skill_shelf",
    "heinzel.modules.heinzel._skill_tools",
]

import logging
from typing import TYPE_CHECKING

from heinzel import HeinzelError
from heinzel.modules.heinzel._skill_shelf import SkillShelf
from heinzel.modules.heinzel._skill_tools import real_name
from heinzel.services.core._error_kind import broke
from heinzel.services.core._logging import get_logger, log_event

if TYPE_CHECKING:
    from heinzel import Kernel

_log = get_logger("skills")


def why_away(kernel: "Kernel", session: str, skill: str) -> str:
    """Why no run of a job gets to its skill, for the model; empty when it does, or when nobody can tell."""
    try:
        real_name(kernel, session, skill)
    except HeinzelError:
        shelf = SkillShelf(kernel)
        known = next((each for each in shelf.all() if each.name == skill), None)
        if known is None:
            return "not there any more, so this job can't run; it needs another skill or none"
        if known.state == "retired":
            return "in the trash, so this job can't run; the person can bring it back on the page Skills"
        if known.state == "waits":
            return "waiting for the person's yes on the page Skills, so this job can't run"
        return "switched off for this one, so this job can't run; the person can switch it on on its page, under skills"
    except (OSError, ValueError) as exc:
        log_event(_log, "heinzel.skills.not.there", level=logging.WARNING, error=broke(exc))
    return ""


__all__ = ["why_away"]
