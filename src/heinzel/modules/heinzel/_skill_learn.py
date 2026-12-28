"""When a Heinzel makes a skill of what its person says, without being asked for one (ADR 0237).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._models",
]

from pathlib import Path
from typing import TYPE_CHECKING, Final

from pydantic import ValidationError

from heinzel import Config, HeinzelError
from heinzel.modules.heinzel._models import HeinzelSettings

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._skill_models import Learns

BY_ITSELF: Final = "skill.by-itself"
"""The person said in the chat whether this Heinzel makes skills by itself; `says` is what they said."""


def switched_on() -> bool:
    """Whether Settings let Heinzels make skills by themselves; read afresh, and off where it can't be read."""
    try:
        chosen = Config.load(Path.home()).settings(HeinzelSettings, "heinzel")
    except (HeinzelError, OSError, ValidationError, ValueError):
        return False
    return getattr(chosen, "learn_skills", False) is True  # a class from before an update in place has no such field


def learns(crud: "SessionCrud", session: str) -> "Learns":
    """Whether this Heinzel makes skills by itself: `off` for all in Settings, `told` not to in its chat, else `on`."""
    if not switched_on():
        return "off"
    events = crud.repository.control_read(session).events if session else []
    says = (event.data.get("says") for event in reversed(events) if event.kind == BY_ITSELF)
    return "told" if next((each for each in says if each in {"never", "again"}), "") == "never" else "on"


__all__ = ["BY_ITSELF", "learns", "switched_on"]
