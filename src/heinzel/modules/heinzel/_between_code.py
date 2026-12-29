"""The code one workspace shows and another one reads, to connect the two (ADR 0219).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._between_call",
    "heinzel.modules.heinzel._between_keys",
    "heinzel.modules.heinzel._this_workspace",
]

from typing import Final

from pydantic import ValidationError

from heinzel import HeinzelError
from heinzel.modules.heinzel._between_call import place
from heinzel.modules.heinzel._between_keys import unb64
from heinzel.modules.heinzel._between_models import Code
from heinzel.modules.heinzel._this_workspace import as_folder

CODE_LASTS: Final = 600.0
PREFIX: Final = "hz-connect-"
_LONGEST_CODE: Final = 1_200
_NO_CODE: Final = "This is no code of another workspace. Copy all of it, from hz-connect- on"


def read_code(text: str) -> Code:
    """What a code says.

    Raises:
        HeinzelError: If it is none, or leads to no workspace.
    """
    said = "".join(text.split())
    if len(said) > _LONGEST_CODE or not said.startswith(PREFIX):
        raise HeinzelError(_NO_CODE)
    try:
        code = Code.model_validate_json(unb64(said.removeprefix(PREFIX)))
    except (ValueError, ValidationError):
        raise HeinzelError(_NO_CODE) from None  # the error of a parser would repeat the code
    place(code.address)
    if not as_folder(code.name):
        raise HeinzelError(_NO_CODE)
    return code


__all__ = ["CODE_LASTS", "PREFIX", "read_code"]
