"""Interpret dependency injection annotations, including caller and service contracts.

`heinzel.kernel._injection_types` stays the published path and is this very module: every function keeps it as its
`__module__`, a setting made at either path (a test's `monkeypatch`) is seen by both, and a module loaded fresh beneath
a process that held the published module serves that resident namespace. A service never imports the kernel, so a
module is read by what it declares (`lets`), which the kernel's `Module` has.
"""

from collections.abc import Callable, Iterable
from typing import Annotated, Any, Protocol, get_args, get_origin

from heinzel.services import _resident
from heinzel.spec._agent_write_policy import Caller
from heinzel.spec._basic_lets import Let, ServiceLet
from heinzel.spec._lets import SettingsLet
from heinzel.spec._services import ServiceContract


class _Declaring(Protocol):
    """What injection reads of a module: the kernel's `Module` and every test double that stands in for it."""

    @property
    def lets(self) -> Iterable[Let]: ...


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


def provided_types(module: _Declaring) -> set[type[Any]]:
    """Collect the injectable types declared by a module."""
    provided: set[type[Any]] = set()
    for let in module.lets:
        if isinstance(let, ServiceLet):
            provided.add(let.provides)
        elif isinstance(let, SettingsLet):
            provided.add(let.model)
    return provided


# The kernel path stays the home of every class and function (pickles, resident processes).
_resident.publish(globals(), "heinzel.kernel._injection_types")
