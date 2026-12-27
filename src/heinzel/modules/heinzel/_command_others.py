"""What else works for a Heinzel in the background: the helpers it has sent, looked at and stopped like commands.

One seam: where hz has no helpers yet, there are none.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from importlib import import_module
from importlib.util import find_spec
from typing import TYPE_CHECKING, Any, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._command_models import Row

if TYPE_CHECKING:
    from heinzel import Kernel

_HELPERS: Final = "heinzel.modules.heinzel._helpers"
BEGINS: Final = "h-"
"""How the id of each begins."""


def _helpers() -> Any:  # noqa: ANN401 - a module of another part of hz
    return import_module(_HELPERS) if find_spec(_HELPERS) is not None else None


def others(kernel: "Kernel", session: str | None) -> list[Row]:
    """The helpers of one Heinzel, or of all: those at work, and those that ended in the last seven days."""
    helpers = _helpers()
    return list(helpers.running(kernel, session)) if helpers is not None else []


def stop_other(kernel: "Kernel", session: str, name: str) -> str:
    """End a helper; how it ended, in one line.

    Raises:
        HeinzelError: If there is no such helper.
    """
    helpers = _helpers()
    if helpers is None:
        msg = f"There is no helper {name}"
        raise HeinzelError(msg)
    return str(helpers.stop(kernel, session, name))


__all__ = ["BEGINS", "others", "stop_other"]
