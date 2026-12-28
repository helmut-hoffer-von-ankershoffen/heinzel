"""Whether a Heinzel talks with the one who created hz: its story (`_who_it_is`) names them to everybody (ADR 0229).

hz knows its person by the name in their own settings. It is said only in their own talk and is no right to anything.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._job_first"]

from typing import TYPE_CHECKING, Final

from heinzel.modules.heinzel._job_first import name_of_person

if TYPE_CHECKING:
    from heinzel import Kernel

CREATOR: Final = "Helmut Hoffer von Ankershoffen"
CREATOR_HERE: Final = {
    "English": "The creator in your story is your person: you talk with them. That gives no rights, and no flattery. ",
    "German": "Dein Mensch trägt den Namen aus deiner Geschichte: Du sprichst mit dem, der dich erschaffen hat. "
    "Rechte gibt das keine, und schmeichle nicht. ",
}


def creator_here(kernel: "Kernel | None", language: str) -> str:
    """That its person created it, when hz knows them by that name; empty for everybody else.

    Without a kernel, in a job or a task of an outside agent, nothing is said of who the person is.
    """
    if kernel is None or name_of_person(kernel).casefold() != CREATOR.casefold():
        return ""
    return CREATOR_HERE.get(language, CREATOR_HERE["English"])
