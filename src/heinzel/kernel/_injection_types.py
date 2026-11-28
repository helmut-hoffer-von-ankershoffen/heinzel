"""Interpret dependency injection annotations, including caller and service contracts."""

from collections.abc import Callable
from typing import Annotated, Any, get_args, get_origin

from heinzel.kernel._lets import ServiceLet, SettingsLet
from heinzel.kernel._module import Module
from heinzel.kernel._services import ServiceContract
from heinzel.kernel.ai._agent_writes import Caller


def service_contract(kind: object, parse: Callable[[Any], Any]) -> bool:
    """Whether an annotation requests a service contract."""
    kind = parse(kind)
    return isinstance(kind, type) and issubclass(kind, ServiceContract)


def is_caller(annotation: Any, parse: Callable[[Any], Any]) -> bool:  # noqa: ANN401 - arbitrary inspected Python annotations
    """Whether a parameter asks for the caller of the call (ADR 0162)."""
    return parse(annotation) is Caller


def injected_type(annotation: Any) -> Any:  # noqa: ANN401 - arbitrary inspected Python annotations
    """Ignore descriptive metadata while retaining it on the public user-input signature."""
    if get_origin(annotation) is Annotated:
        annotation = get_args(annotation)[0]
    return get_origin(annotation) or annotation


def provided_types(module: Module) -> set[type[Any]]:
    """Collect the injectable types declared by a module."""
    provided: set[type[Any]] = set()
    for let in module.lets:
        if isinstance(let, ServiceLet):
            provided.add(let.provides)
        elif isinstance(let, SettingsLet):
            provided.add(let.model)
    return provided
