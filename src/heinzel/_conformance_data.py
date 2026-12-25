"""The conformance kit's look at operations that need the person's data but don't say which (ADR 0193)."""

from typing import TYPE_CHECKING

from heinzel.spec._lets import OperationLet, RequirementLet
from heinzel.spec._private_data import data_of, kinds_of

if TYPE_CHECKING:
    from heinzel.conformance import Finding
    from heinzel.kernel import Module


def unnamed_kinds(module: "Module") -> "list[Finding]":
    """A warning for each operation of `module` that a Heinzel is asked about by what it requires, not by its word."""
    from heinzel.conformance import Finding  # noqa: PLC0415 - the kit imports this module

    own = [let.requirement for let in module.lets if isinstance(let, RequirementLet)]
    silent = [let for let in module.lets if isinstance(let, OperationLet) and data_of(let) is None]
    return [
        Finding(
            f"{module.name} {let.name}",
            "data",
            f"requires a capability with the person's data and names no kind; say data={kind!r}, so that a private one "
            "is offered to their Heinzel. hz asks them about it either way",
            "warn",
        )
        for let in silent
        for kind in kinds_of(let, (*let.requires, *own))
    ]
