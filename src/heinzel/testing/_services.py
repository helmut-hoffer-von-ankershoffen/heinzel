"""Compose and invoke a head fixture's services through a ServiceSet, without a concrete Kernel."""

import inspect
from collections.abc import Callable, Iterable, Mapping
from typing import Any, cast

from pydantic import ConfigDict, ValidationError, validate_call

from heinzel.kernel import HeinzelError
from heinzel.kernel._compose import ServiceSet, apply_host_services
from heinzel.kernel._identity import PRIVATE_READ, PRIVATE_WRITE, CurrentUser
from heinzel.kernel._injection_types import injected_type as _injected_type
from heinzel.kernel._injection_types import is_caller as _is_caller
from heinzel.kernel._injection_types import service_contract as _service_contract
from heinzel.kernel._lets import OperationLet
from heinzel.kernel._notifications import notice_producer_scope
from heinzel.kernel.ai._agent_writes import Caller, current_caller
from heinzel.kernel.ai._capabilities import capability_of
from heinzel.services.core import _composition

type Supplied = ServiceSet | Mapping[type[object], object] | None


def fixture_services(supplied: Supplied, defaults: Mapping[type[object], Callable[[], object]]) -> ServiceSet:
    """Merge host services with fixture defaults, building only the defaults the host did not supply.

    Composition uses the kernel's own ServiceSet builder, so a supplied instance or factory always wins
    and an overridden default is never constructed.
    """
    host = supplied if isinstance(supplied, ServiceSet) else ServiceSet(instances=supplied or {})
    composed = _composition.build_service_set(host, eager=defaults, lazy={})
    return ServiceSet({**composed.instances, **host.instances}, host.factories)


class FixtureServices:
    """The fake's in-memory binding table: lazy factories, cached instances and validated invocation."""

    def __init__(self, instances: Mapping[type[object], object]) -> None:
        """Copy the kernel-owned bindings; module and host services are added by the owner."""
        self.instances: dict[type[object], object] = dict(instances)
        self.factories: dict[type[object], Callable[..., object]] = {}
        self.callback_owners: dict[int, str] = {}
        self._resolving: set[type[object]] = set()

    def apply(self, services: ServiceSet, protected: frozenset[type[object]]) -> None:
        """Apply host services with the kernel's precedence and protection rules.

        Raises:
            HeinzelError: If the host replaces a kernel-owned binding.
        """
        apply_host_services(services, self.instances, self.factories, {}, protected)

    def provides(self, kind: object) -> bool:
        """Whether a binding, lazy factory or the caller is injected for this annotation."""
        kind = _injected_type(kind)
        return isinstance(kind, type) and (kind in self.instances or kind in self.factories or kind is Caller)

    def bind[T](self, kind: type[T], instance: T) -> None:
        """Replace an injected binding."""
        self.instances[kind] = instance

    def available(self, func: Callable[..., Any]) -> bool:
        """Whether required services exist, including transitive factory dependencies."""
        return self._available(func, frozenset())

    def _available(self, func: Callable[..., Any], seen: frozenset[type[object]]) -> bool:
        for parameter in inspect.signature(func, eval_str=True).parameters.values():
            kind = _injected_type(parameter.annotation)
            if _service_contract(kind, _injected_type) and not self.provides(kind):
                return False
            if (
                isinstance(kind, type)
                and kind in self.factories
                and kind not in self.instances
                and kind not in seen
                and not self._available(self.factories[kind], seen | {kind})
            ):
                return False
        return True

    def resolve[T](self, kind: type[T]) -> T:
        """Resolve and cache an explicit instance or lazy service factory.

        Raises:
            HeinzelError: If a service is missing or its dependencies form a cycle.
        """
        if kind not in self.instances:
            if kind not in self.factories:
                msg = f"No module provides {kind.__name__}"
                raise HeinzelError(msg)
            if kind in self._resolving:
                msg = f"Cyclic fixture service: {kind.__name__}"
                raise HeinzelError(msg)
            self._resolving.add(kind)
            try:
                self.instances[kind] = self.call(self.factories[kind])
            finally:
                self._resolving.remove(kind)
        return cast("T", self.instances[kind])

    def call[R](self, func: Callable[..., R], /, **kwargs: Any) -> R:  # noqa: ANN401 - forwards operation arguments and results
        """Call with injected bindings; the caller is always the head's own."""
        for name, parameter in inspect.signature(func, eval_str=True).parameters.items():
            kind = _injected_type(parameter.annotation)
            if kind is Caller:
                kwargs[name] = current_caller()
            elif name not in kwargs and (self.provides(kind) or _service_contract(kind, _injected_type)):
                kwargs[name] = self.resolve(kind)
        with notice_producer_scope(self.callback_owners.get(id(func))):
            return func(**kwargs)

    def invoke(self, operation: OperationLet, registered: Iterable[OperationLet], /, **kwargs: Any) -> Any:  # noqa: ANN401 - operations return anything
        """Run a registered operation like the kernel: authorize, refuse a forged caller, validate, inject.

        Raises:
            HeinzelError: If the operation is unknown or unauthorized, or an argument is invalid.
        """
        if not any(item is operation for item in registered):
            msg = "Unknown fixture operation"
            raise HeinzelError(msg)
        if operation.private:
            permission = PRIVATE_READ if operation.read_only else PRIVATE_WRITE
            if permission not in self.resolve(CurrentUser).context().permissions:
                msg = "This credential does not permit the requested private operation"
                raise HeinzelError(msg)
        func = operation.func
        signature = inspect.signature(func, eval_str=True)
        # Who calls is what the head established, never an argument: no head, model or request can pass one.
        if forged := [
            n for n, p in signature.parameters.items() if n in kwargs and _is_caller(p.annotation, _injected_type)
        ]:
            msg = f"{operation.name} takes no {', '.join(forged)} argument: the caller is never an argument"
            raise HeinzelError(msg)
        # What the kernel injects is its own and not validated; everything the caller passes is, before anything is
        # injected, so invalid input never builds a service or an adapter. Capability protocols aren't
        # runtime-checkable, so a caller passing one explicitly is validated as Any.
        public = [
            p.replace(annotation=Any) if capability_of(_injected_type(p.annotation)) else p
            for name, p in signature.parameters.items()
            if name in kwargs or not (self.provides(p.annotation) or _service_contract(p.annotation, _injected_type))
        ]

        def collect(**arguments: Any) -> dict[str, Any]:  # noqa: ANN401 - whatever the operation takes
            return arguments

        collect.__signature__ = signature.replace(parameters=public)  # type: ignore[attr-defined]  # pydantic reads it
        collect.__annotations__ = {p.name: p.annotation for p in public if p.annotation is not inspect.Parameter.empty}
        try:
            arguments = validate_call(config=ConfigDict(arbitrary_types_allowed=True))(collect)(**kwargs)
        except ValidationError as exc:
            problems = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'input'}: {e['msg']}" for e in exc.errors())
            msg = f"Invalid arguments for {operation.name}: {problems}"
            raise HeinzelError(msg) from exc
        return self.call(func, **arguments)
