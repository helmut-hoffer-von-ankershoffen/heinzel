"""Which capability a parameter `Adapters[P]` asks for."""

from collections.abc import Callable
from typing import Annotated, Any, get_args, get_origin

from heinzel.spec._capability_types import Capability
from heinzel.spec._errors import HeinzelError


def wanted_by(
    annotation: Any,  # noqa: ANN401 - an annotation
    capability_of: Callable[[Any], Capability | None],
) -> Capability:
    """The capability of `Adapters[P]`: the one whose protocol is `P`, as `capability_of` finds it.

    Raises:
        HeinzelError: If `P` is missing or is no capability's protocol.
    """
    if get_origin(annotation) is Annotated:
        annotation = get_args(annotation)[0]
    args = get_args(annotation)
    capability = capability_of(args[0]) if args else None
    if capability is None:
        msg = (
            f"Ask for `Adapters[<protocol>]` with a capability's protocol, e.g. `Adapters[AiAccess]`, not {annotation}"
        )
        raise HeinzelError(msg)
    return capability


__all__ = ["wanted_by"]
