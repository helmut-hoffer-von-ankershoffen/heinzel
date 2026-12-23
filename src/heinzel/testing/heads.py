"""Exercise the installed head factories in-process with explicit test operations."""

import inspect
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Any, Literal, Never, cast
from uuid import uuid4

from heinzel.kernel import Config, CurrentUser, HeinzelError, Installation, Kernel, ModuleRecord, Principal, Settings
from heinzel.kernel._bindings import CAPABILITIES_SECTION, CapabilitySettings, CapabilityView
from heinzel.kernel._compose import ServiceSet
from heinzel.kernel._config import KERNEL_SECTION, ModuleSettings
from heinzel.kernel._exposure import Exposed, command_words, exposed
from heinzel.kernel._head_view import HeadKernel
from heinzel.kernel._layers import LayerStack
from heinzel.kernel._lets import JobLet, Let, OperationLet, ServiceLet, SettingsLet
from heinzel.kernel._local_web import LocalWebRuntime
from heinzel.testing._head_registry import HeadRegistry, fixture_records
from heinzel.testing._services import FixtureServices, fixture_services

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
        # Retain eager identity unless the host supplies its own lifetime; installation access fails closed.
        supplied = fixture_services(
            services,
            {
                CurrentUser: partial(_MemoryUser, settings),
                Installation: _UnmanagedInstallation,
                LocalWebRuntime: LocalWebRuntime,
            },
        )
        self._settings = settings
        self._config = Config.empty()
        # Operations may request Kernel while using only the fixture's structural surface.
        # Concrete/provenance-dependent methods below still fail closed.
        self._services = FixtureServices({Kernel: self, Settings: settings, Config: self._config})
        self._errors = dict(self._registry.errors)
        self._register_services()
        for _, declared in self.lets(SettingsLet):
            bound = self._services.instances.keys() | self._services.factories.keys()
            if declared.model not in bound:
                self._services.factories[declared.model] = declared.model
        self.capability_settings = CapabilitySettings()
        self._operation_owners: dict[Callable[..., Any], str] = {}
        self._register_operation_owners()
        callback_owners: dict[int, set[str]] = {}
        callbacks: list[tuple[ModuleRecord, OperationLet | JobLet]] = [*self.lets(OperationLet), *self.lets(JobLet)]
        for record, declaration in callbacks:
            callback_owners.setdefault(id(declaration.func), set()).add(
                f"{record.origin.distribution}:{record.qualname}"
            )
        self._services.callback_owners = {
            callback: next(iter(owners)) for callback, owners in callback_owners.items() if len(owners) == 1
        }
        self._services.apply(supplied, frozenset({Kernel, Settings, Config, CapabilityView}))

    def _register_services(self) -> None:
        """Register module factories in precedence order without constructing services.

        Raises:
            HeinzelError: If a built-in service duplicates an existing binding.
        """
        bindings = self._services
        for record, service in sorted(
            self.lets(ServiceLet), key=lambda pair: (not pair[0].origin.builtin, pair[0].path)
        ):
            kind = service.provides
            if kind in bindings.instances or kind in bindings.factories:
                problem = f"{kind.__name__} is already provided by another module"
                if record.origin.builtin:
                    msg = f"Built-in module {record.qualname!r}: {problem}"
                    raise HeinzelError(msg)
                self._errors[record.qualname] = f"Service skipped: {problem}"
            else:
                bindings.factories[kind] = service.factory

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
        return self._services.provides(kind)

    def bind[T](self, kind: type[T], instance: T) -> None:
        """Implement bind with explicit in-memory bindings."""
        self._services.bind(kind, instance)

    def available(self, func: Callable[..., Any]) -> bool:
        """Implement available with explicit in-memory bindings."""
        return self._services.available(func)

    def resolve[T](self, kind: type[T]) -> T:
        """Resolve and cache an explicit instance or lazy service factory.

        Raises:
            HeinzelError: If a service is missing or its dependencies form a cycle.
        """
        return self._services.resolve(kind)

    def call[R](self, func: Callable[..., R], /, **kwargs: Any) -> R:  # noqa: ANN401 - forwards operation arguments and results
        """Implement call with explicit in-memory bindings."""
        return self._services.call(func, **kwargs)

    def invoke(self, operation: OperationLet, /, **kwargs: Any) -> Any:  # noqa: ANN401 - operations return anything
        """Run an operation for a head: inject dependencies and validate the arguments against their annotations.

        `Annotated[int, Field(ge=1)]` and the like are enforced here, so every head behaves the same.

        Raises:
            HeinzelError: If the operation is unknown, unauthorized or an argument is invalid.
        """
        registered = (item for _, item in self.lets(OperationLet))
        return self._services.invoke(operation, registered, **kwargs)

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
        # Retain eager identity unless the host supplies its own lifetime.
        supplied = fixture_services(services, {CurrentUser: partial(_MemoryUser, settings)})
        self._kernel = Kernel(settings, records, config=Config.empty(), services=supplied)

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


def command_tree(kernel: HeadKernel) -> Any:  # noqa: ANN401 - Typer's own click, which it names nowhere
    """The whole command line of `kernel` as it is parsed, for a test about the commands themselves; runs none."""
    from typer.main import get_command  # noqa: PLC0415 - load only the selected transport

    from heinzel.heads.cli import build  # noqa: PLC0415 - load only the selected transport

    return get_command(build(kernel))


def typed(kernel: HeadKernel, words: Sequence[str], answers: str = "") -> Outcome:
    """What a person sees who types `hz` and these words, and then `answers`: any text, no JSON is expected."""
    from typer.testing import CliRunner  # noqa: PLC0415 - load only the selected transport

    from heinzel.heads.cli import build  # noqa: PLC0415 - load only the selected transport

    result = CliRunner().invoke(build(kernel), list(words), input=answers)
    return Outcome(result.exit_code, None, "cli" if result.exit_code else None, result.output)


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
