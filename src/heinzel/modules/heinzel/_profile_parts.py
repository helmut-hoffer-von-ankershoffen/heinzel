"""A press that says which parts of a Heinzel it changes: only those are put on what stands now.

Who presses "blue hat" has decided about the hat. So a name somebody else gave it meanwhile, or a level, is no reason to
refuse the hat, and the press does not write an older name over the new one either. Who names no parts replaces all of
it, and that only over the revision they have seen.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._personal_profile"]

from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._personal_profile import PersonalProfile
from heinzel.modules.heinzel._session_models import HeinzelAppearance

if TYPE_CHECKING:
    from heinzel.modules.heinzel._levels import LevelChange

NAME: Final = "name"


def require_seen(seen: int | None, newest: int, level: "LevelChange | None") -> None:
    """Let what replaces all of it through only over the `newest` revision.

    Raises:
        HeinzelError: If the revision that was `seen` is another one.
    """
    if type(seen) is not int or seen != newest:
        what = "saving your appearance" if level is None else "setting its level"
        msg = f"This Heinzel's profile changed; reload before {what}"
        raise HeinzelError(msg)


def put_on(
    stands: PersonalProfile,
    name: str | None,
    look: HeinzelAppearance | None,
    level: "LevelChange | None",
    parts: Sequence[str] | None,
) -> PersonalProfile:
    """The profile with what was pressed; without `parts` a look replaces the whole one.

    Raises:
        HeinzelError: If a part is none a Heinzel has, or is named without a value.
    """
    if parts is not None:
        worn = [part for part in parts if part != NAME]
        if not parts or not set(worn) <= set(HeinzelAppearance.model_fields):
            msg = f"Name what you change: {NAME}, {', '.join(HeinzelAppearance.model_fields)}"
            raise HeinzelError(msg)
        if (NAME in parts and name is None) or (worn and look is None):
            msg = "Say what each part you name shall be"
            raise HeinzelError(msg)
        name = name if NAME in parts else None
        chosen: dict[str, Any] = {part: getattr(look, part) for part in worn}
        look = stands.appearance.model_copy(update=chosen)
    return PersonalProfile(
        name=stands.name if name is None else name,
        appearance=stands.appearance if look is None else look,
        intelligence=stands.intelligence if level is None else level.applied(stands.intelligence),
    )


__all__ = ["put_on", "require_seen"]
