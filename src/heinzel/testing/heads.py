"""Exercise the installed head factories in-process with explicit test operations."""

import inspect
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, Never, cast
from uuid import uuid4

from pydantic import ConfigDict, ValidationError, validate_call

from heinzel.kernel import Config, CurrentUser, HeinzelError, Installation, Kernel, ModuleRecord, Principal, Settings
from heinzel.kernel._bindings import CAPABILITIES_SECTION, CapabilitySettings, CapabilityView
from heinzel.kernel._compose import ServiceSet
from heinzel.kernel._config import KERNEL_SECTION, ModuleSettings
from heinzel.kernel._exposure import Exposed, command_words, exposed
from heinzel.kernel._head_view import HeadKernel
from heinzel.kernel._identity import PRIVATE_READ, PRIVATE_WRITE
from heinzel.kernel._injection_types import injected_type as _injected_type
from heinzel.kernel._injection_types import is_caller as _is_caller
from heinzel.kernel._injection_types import service_contract as _service_contract
from heinzel.kernel._layers import LayerStack
from heinzel.kernel._lets import JobLet, Let, OperationLet, ServiceLet, SettingsLet
from heinzel.kernel._local_web import LocalWebRuntime
from heinzel.kernel._notifications import notice_producer_scope
from heinzel.kernel.ai._agent_writes import Caller, current_caller
from heinzel.kernel.ai._capabilities import capability_of
from heinzel.testing._head_registry import HeadRegistry, fixture_records

type Head = Literal["cli", "api", "mcp", "web"]

HEADS: tuple[Head, ...] = ("cli", "api", "mcp", "web")


class OperationNotExposedError(LookupError):
    """The requested public operation is unavailable on this head."""


@dataclass(frozen=True, slots=True)
class Outcome:
    """A head's native status, decoded payload and failure detail, if any."""

    status: int
    payload: object
    error_kind: Head | None = None
    detail: str = ""


class _MemoryUser(CurrentUser):
    """The actual head authentication context with a disposable in-memory owner."""

    def __init__(self, settings: Settings) -> None:
        super().__init__(settings.state_dir / "identity")
        self._principal = Principal("u-" + "0" * 32)

    def owner(self) -> Principal:
        return self._principal


class _UnmanagedInstallation:
    """In-memory installation facts; all other installation access fails closed."""

    is_tool = False

    def core_pin(self) -> None:
        """An unmanaged fixture has no verified update source."""
        return

    def __getattr__(self, name: str) -> Never:
        """Refuse installation probes and mutations unless a test supplies a service.

        Raises:
            HeinzelError: Always; the default fixture cannot manage installations.
        """
        msg = f"Unmanaged fixture installation: supply an explicit Installation service for {name}"
        raise HeinzelError(msg)


class FakeKernel:
    """Operate on explicitly supplied records and fakes without discovery or user identity storage.

    Services resolve lazily in memory. Concrete capabilities, on-disk settings loading and
    provenance checks require RealKernelFixture; no fallback is implicit.
    """

    def __init__(
        self,
        *,
        settings: Settings,
        records: Sequence[ModuleRecord] = (),
        lets: Mapping[str, Sequence[Let]] | None = None,
        services: ServiceSet | Mapping[type[object], object] | None = None,
    ) -> None:
        """Register records or a qualified-name mapping of lets, without discovery.

        The narrow ``lets=`` fixture form creates only explicitly named modules.

        Raises:
            ValueError: If both records and lets are supplied.
            HeinzelError: If declarations conflict or host services replace reserved bindings.
        """
        if lets is not None and records:
            msg = "Supply records or lets, not both"
            raise ValueError(msg)
        records = fixture_records(lets) if lets is not None else records
        self._registry = HeadRegistry(records, settings.disabled_modules)
        supplied = services if isinstance(services, ServiceSet) else ServiceSet(instances=services or {})
        instances = dict(supplied.instances)
        # Retain eager identity unless the host supplies its own lifetime.
        if CurrentUser not in instances and CurrentUser not in supplied.factories:
            instances[CurrentUser] = _MemoryUser(settings)
        if Installation not in instances and Installation not in supplied.factories:
            instances[Installation] = _UnmanagedInstallation()
        if LocalWebRuntime not in instances and LocalWebRuntime not in supplied.factories:
            instances[LocalWebRuntime] = LocalWebRuntime()
        self._settings = settings
        self._config = Config.empty()
        # Operations may request Kernel while using only the fixture's structural surface.
        # Concrete/provenance-dependent methods below still fail closed.
        self._instances: dict[type[object], object] = {Kernel: self, Settings: settings, Config: self._config}
        self._factories: dict[type[object], Callable[..., object]] = {}
        self._errors = dict(self._registry.errors)
        self._resolving: set[type[object]] = set()
        self._register_services()
        if {Kernel, Settings, Config, CapabilityView} & (instances.keys() | supplied.factories.keys()):
            msg = "Host services cannot replace the kernel, configuration, settings, or capability view."
            raise HeinzelError(msg)
        for _, declared in self.lets(SettingsLet):
            if declared.model not in self._instances and declared.model not in self._factories:
                self._factories[declared.model] = declared.model
        self.capability_settings = CapabilitySettings()
        self._operation_owners: dict[Callable[..., Any], str] = {}
        self._register_operation_owners()
        callback_owners: dict[int, set[str]] = {}
        callbacks: list[tuple[ModuleRecord, OperationLet | JobLet]] = [*self.lets(OperationLet), *self.lets(JobLet)]
        for record, declaration in callbacks:
            callback_owners.setdefault(id(declaration.func), set()).add(
                f"{record.origin.distribution}:{record.qualname}"
            )
        self._callback_owners = {
            callback: next(iter(owners)) for callback, owners in callback_owners.items() if len(owners) == 1
        }
        self._factories.update(supplied.factories)
        self._instances.update(instances)

    def _register_services(self) -> None:
        """Register module factories in precedence order without constructing services.

        Raises:
            HeinzelError: If a built-in service duplicates an existing binding.
        """
        for record, service in sorted(
            self.lets(ServiceLet), key=lambda pair: (not pair[0].origin.builtin, pair[0].path)
        ):
            kind = service.provides
            if kind in self._instances or kind in self._factories:
                problem = f"{kind.__name__} is already provided by another module"
                if record.origin.builtin:
                    msg = f"Built-in module {record.qualname!r}: {problem}"
                    raise HeinzelError(msg)
                self._errors[record.qualname] = f"Service skipped: {problem}"
            else:
                self._factories[kind] = service.factory

    def _register_operation_owners(self) -> None:
        """Associate each operation function with its owning declaration.

        Raises:
            HeinzelError: If built-in declarations give one function multiple owners.
        """
        for record, declaration in self.lets(Let):
            if not isinstance(declaration, (OperationLet, JobLet)):
                continue
            label = f"{record.qualname} {declaration.name}"
            earlier = self._operation_owners.setdefault(declaration.func, label)
            if earlier != label:
                name = declaration.func.__qualname__
                problem = f"{name} is registered for {earlier} and {label}; a function acts for one only"
                if record.origin.builtin:
                    msg = f"Built-in module {record.qualname!r}: {problem}"
                    raise HeinzelError(msg)
                self._errors[record.qualname] = f"Requirement skipped: {problem}"

    @property
    def settings(self) -> Settings:
        """Return the composed kernel's settings."""
        return self._settings

    @property
    def config(self) -> Config:
        """Return the composed kernel's config."""
        return self._config

    @property
    def modules(self) -> tuple[ModuleRecord, ...]:
        """Return the independent registry's modules."""
        return self._registry.modules

    @property
    def errors(self) -> dict[str, str]:
        """Return the composed kernel's errors."""
        return self._errors

    def provides(self, kind: object) -> bool:
        """Implement provides with explicit in-memory bindings."""
        kind = _injected_type(kind)
        return isinstance(kind, type) and (kind in self._instances or kind in self._factories or kind is Caller)

    def bind[T](self, kind: type[T], instance: T) -> None:
        """Implement bind with explicit in-memory bindings."""
        self._instances[kind] = instance

    def available(self, func: Callable[..., Any]) -> bool:
        """Implement available with explicit in-memory bindings."""
        return self._available(func, frozenset())

    def _available(self, func: Callable[..., Any], seen: frozenset[type[object]]) -> bool:
        for parameter in inspect.signature(func, eval_str=True).parameters.values():
            kind = _injected_type(parameter.annotation)
            if _service_contract(kind, _injected_type) and not self.provides(kind):
                return False
            if (
                isinstance(kind, type)
                and kind in self._factories
                and kind not in self._instances
                and kind not in seen
                and not self._available(self._factories[kind], seen | {kind})
            ):
                return False
        return True

    def resolve[T](self, kind: type[T]) -> T:
        """Resolve and cache an explicit instance or lazy service factory.

        Raises:
            HeinzelError: If a service is missing or its dependencies form a cycle.
        """
        if kind not in self._instances:
            if kind not in self._factories:
                msg = f"No module provides {kind.__name__}"
                raise HeinzelError(msg)
            if kind in self._resolving:
                msg = f"Cyclic fixture service: {kind.__name__}"
                raise HeinzelError(msg)
            self._resolving.add(kind)
            try:
                self._instances[kind] = self.call(self._factories[kind])
            finally:
                self._resolving.remove(kind)
        return cast("T", self._instances[kind])

    def call[R](self, func: Callable[..., R], /, **kwargs: Any) -> R:  # noqa: ANN401 - forwards operation arguments and results
        """Implement call with explicit in-memory bindings."""
        for name, parameter in inspect.signature(func, eval_str=True).parameters.items():
            kind = _injected_type(parameter.annotation)
            if kind is Caller:
                kwargs[name] = current_caller()
            elif name not in kwargs and (self.provides(kind) or _service_contract(kind, _injected_type)):
                kwargs[name] = self.resolve(kind)
        with notice_producer_scope(self._callback_owners.get(id(func))):
            return func(**kwargs)

    def invoke(self, operation: OperationLet, /, **kwargs: Any) -> Any:  # noqa: ANN401 - operations return anything
        """Run an operation for a head: inject dependencies and validate the arguments against their annotations.

        `Annotated[int, Field(ge=1)]` and the like are enforced here, so every head behaves the same.

        Raises:
            HeinzelError: If an argument is invalid, with a message naming it.
        """
        if not any(item is operation for _, item in self.lets(OperationLet)):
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

    def lets[L: Let](self, kind: type[L]) -> list[tuple[ModuleRecord, L]]:
        """Collect declarations from the independent registry."""
        return self._registry.lets(kind)

    def children(self, qualname: str | None) -> tuple[ModuleRecord, ...]:
        """Return direct children from the independent registry."""
        return self._registry.children(qualname)

    def module(self, qualname: str) -> ModuleRecord:
        """Look up a module in the independent registry."""
        return self._registry.module(qualname)

    def settings_of(self) -> list[tuple[str, ModuleSettings]]:
        """Return in-memory defaults and explicitly bound settings model fixtures."""
        return [
            (KERNEL_SECTION, self.settings),
            (CAPABILITIES_SECTION, self.capability_settings),
            *((record.qualname, self.resolve(let.model)) for record, let in self.lets(SettingsLet)),
        ]

    def fresh_settings(self) -> Settings:
        """Implement fresh_settings with explicit in-memory bindings."""
        return self.settings

    def layer_stack(self, layer: str | None = None) -> LayerStack:
        """Refuse filesystem configuration layers.

        Raises:
            HeinzelError: Always; the fake has only in-memory settings.
        """
        del layer  # Retain the protocol parameter names for keyword callers.
        msg = "Filesystem configuration layers are unavailable; use RealKernelFixture"
        raise HeinzelError(msg)

    def resolve_builtin_service[T](self, kind: type[T], owner: str) -> T:
        """Refuse provenance checks for explicit fixture bindings.

        Raises:
            HeinzelError: Always; the fake cannot verify service provenance.
        """
        del kind, owner  # Retain the protocol parameter names for keyword callers.
        msg = "Built-in service provenance is unavailable; use RealKernelFixture"
        raise HeinzelError(msg)

    def resolve_registered_service[T](self, kind: type[T], record: ModuleRecord) -> T:
        """Refuse provenance checks for explicit fixture bindings.

        Raises:
            HeinzelError: Always; the fake cannot verify service provenance.
        """
        del kind, record  # Retain the protocol parameter names for keyword callers.
        msg = "The selected registered service is unavailable; use RealKernelFixture for provenance checks"
        raise HeinzelError(msg)


class RealKernelFixture:
    """Operate on explicitly supplied records and fakes without discovery or user identity storage.

    Explicit backstop for concrete services, files, logging, plugins and settings.
    """

    def __init__(
        self,
        *,
        settings: Settings,
        records: Sequence[ModuleRecord] = (),
        lets: Mapping[str, Sequence[Let]] | None = None,
        services: ServiceSet | Mapping[type[object], object] | None = None,
    ) -> None:
        """Register records or a qualified-name mapping of lets, without discovery.

        The narrow ``lets=`` fixture form creates only explicitly named modules.

        Raises:
            ValueError: If both records and lets are supplied.
        """
        if lets is not None and records:
            msg = "Supply records or lets, not both"
            raise ValueError(msg)
        records = fixture_records(lets) if lets is not None else records
        self._registry = HeadRegistry(records, settings.disabled_modules)
        supplied = services if isinstance(services, ServiceSet) else ServiceSet(instances=services or {})
        instances = dict(supplied.instances)
        # Retain eager identity unless the host supplies its own lifetime.
        if CurrentUser not in instances and CurrentUser not in supplied.factories:
            instances[CurrentUser] = _MemoryUser(settings)
        self._kernel = Kernel(
            settings, records, config=Config.empty(), services=ServiceSet(instances, supplied.factories)
        )

        # Bound methods preserve the concrete signatures without a dynamic fallback.
        self.provides = self._kernel.provides
        self.bind = self._kernel.bind
        self.available = self._kernel.available
        self.resolve = self._kernel.resolve
        self.call = self._kernel.call
        self.invoke = self._kernel.invoke
        self.settings_of = self._kernel.settings_of
        self.fresh_settings = self._kernel.fresh_settings
        self.layer_stack = self._kernel.layer_stack
        self.resolve_builtin_service = self._kernel.resolve_builtin_service
        self.resolve_registered_service = self._kernel.resolve_registered_service
        self.lets = self._registry.lets
        self.children = self._registry.children
        self.module = self._registry.module

    @property
    def settings(self) -> Settings:
        """Return the composed kernel's settings."""
        return self._kernel.settings

    @property
    def config(self) -> Config:
        """Return the composed kernel's config."""
        return self._kernel.config

    @property
    def modules(self) -> tuple[ModuleRecord, ...]:
        """Return the independent registry's modules."""
        return self._registry.modules

    @property
    def errors(self) -> dict[str, str]:
        """Return the composed kernel's errors."""
        return {**self._kernel.errors, **self._registry.errors}


def operate(head: Head, kernel: HeadKernel, operation: str, /, **arguments: object) -> Outcome:
    """Call a dotted operation path over the selected head's real local transport.

    Raises:
        OperationNotExposedError: If the head does not expose this operation.
    """
    path = tuple(operation.split("."))
    item = next((item for item in exposed(kernel, head) if item.path == path), None)
    if item is None:
        msg = f"{operation} is not exposed by {head}"
        raise OperationNotExposedError(msg)
    if head == "cli":
        return _cli(kernel, item, arguments)
    if head == "mcp":
        return _mcp(kernel, item, arguments)
    return _http(head, kernel, item, arguments)


def _cli(kernel: HeadKernel, item: Exposed, arguments: Mapping[str, object]) -> Outcome:
    from typer.testing import CliRunner  # noqa: PLC0415 - load only the selected transport

    from heinzel.heads.cli import build  # noqa: PLC0415 - load only the selected transport

    options = ["--json"]
    positionals: list[str] = []
    names = {parameter.name for parameter in item.parameters}
    for parameter in item.parameters:
        if parameter.name not in arguments:
            continue
        value = arguments[parameter.name]
        if parameter.default is inspect.Parameter.empty:
            positionals.extend(_wire_values(value))
        else:
            option = parameter.name.replace("_", "-")
            if isinstance(value, bool):
                options.append(f"--{option}" if value else f"--no-{option}")
            else:
                options.extend(f"--{option}={text}" for text in _wire_values(value))
    options.extend(f"--{name.replace('_', '-')}={value}" for name, value in arguments.items() if name not in names)
    if positionals:
        options.extend(("--", *positionals))
    result = CliRunner().invoke(build(kernel), [*command_words(item.path), *options])
    payload = json.loads(result.stdout) if result.stdout.strip() else None
    return Outcome(result.exit_code, payload, "cli" if result.exit_code else None, result.output)


def _wire_values(value: object) -> list[str]:
    if isinstance(value, (tuple, list)):
        parts = cast("Sequence[object]", value)
        if all(isinstance(part, (str, int, float, bool)) for part in parts):
            return [str(part) for part in parts]
    return [value if isinstance(value, str) else json.dumps(value)]


def _mcp(kernel: HeadKernel, item: Exposed, arguments: Mapping[str, object]) -> Outcome:
    import anyio  # noqa: PLC0415 - load only the selected transport
    from mcp import Client  # noqa: PLC0415 - load only the selected transport

    from heinzel.heads.mcp import build  # noqa: PLC0415 - load only the selected transport

    async def call() -> Outcome:
        async with Client(build(kernel)) as client:
            response = await client.call_tool(item.name, dict(arguments))
        return Outcome(
            int(response.is_error),
            response.structured_content,
            "mcp" if response.is_error else None,
            str(response.content) if response.is_error else "",
        )

    return anyio.run(call)


def _http(head: Literal["api", "web"], kernel: HeadKernel, item: Exposed, arguments: Mapping[str, object]) -> Outcome:
    from fastapi.testclient import TestClient  # noqa: PLC0415 - load only the selected transport

    if head == "web":
        from heinzel.heads.web import build  # noqa: PLC0415 - the API driver does not use the web head
        from heinzel.modules.system.client import Devices, McpTokens  # noqa: PLC0415 - web-only storage

        bearer = uuid4().hex
        directory = kernel.settings.state_dir / "web"
        app = build(
            kernel, port=None, token=bearer, static=None, devices=Devices(directory), mcp_tokens=McpTokens(directory)
        )
        path = "/api/" + "/".join(item.path)
        headers = {"Authorization": f"Bearer {bearer}"}
    else:
        from heinzel.heads.api import build as api  # noqa: PLC0415 - local in-process API only

        app = api(kernel)
        path = "/" + "/".join(item.path)
        headers = {}
    method = item.operation.http_method
    request_body = item.operation.private and method == "POST"
    with TestClient(app, base_url="http://localhost") as client:
        response = client.request(
            method,
            path,
            headers=headers,
            json=dict(arguments) if request_body else None,
            params=None if request_body else _query(arguments),
        )
    return Outcome(response.status_code, response.json(), head if response.is_error else None, response.text)


def _query(arguments: Mapping[str, object]) -> tuple[tuple[str, str], ...]:
    return tuple((name, text) for name, value in arguments.items() for text in _wire_values(value))
