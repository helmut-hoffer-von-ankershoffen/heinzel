"""What a tool of hz needs and nobody has connected (ADR 0215).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Iterable

from heinzel.services.core._capabilities import CapabilityView
from heinzel.spec._capability_types import CAPABILITIES, Requirement
from heinzel.spec._kernel_view import KernelView


def unserved(kernel: KernelView, requirements: Iterable[Requirement], module: str | None = None) -> str:
    """What is missing for a tool that needs a connector, as a person calls it; empty when nothing is.

    Asked anew each time: a connector somebody has just connected counts from the next look on. `module`: whose tool it
    is, for its own setting may name another connector (ADR 0141).
    """
    view = kernel.resolve(CapabilityView)
    for requirement in requirements:
        adapter, problem = view.serves(requirement, module)
        if adapter is None or problem is not None:
            return CAPABILITIES[requirement.capability].title
    return ""


__all__ = ["unserved"]
