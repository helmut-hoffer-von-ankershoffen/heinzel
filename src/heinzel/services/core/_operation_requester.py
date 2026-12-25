"""Who an operation asks for capabilities as."""

from heinzel.spec._capability_bindings import Requester
from heinzel.spec._capability_types import Requirement
from heinzel.spec._lets import OperationLet
from heinzel.spec._private_data import data_of


def operation_requester(
    module: str, let: OperationLet, inherited: tuple[Requirement, ...], inspects: tuple[Requirement, ...]
) -> Requester:
    """The requester of the operation `let` of `module`, with what its module declared."""
    return Requester(
        module,
        "operation",
        let.name,
        let.requires,
        inherited,
        publishes=not let.read_only,
        optional=let.optional,
        health_on_demand=let.health_on_demand,
        health_feature=let.health_feature,
        inspects=inspects,
        data=data_of(let) or "",
    )
