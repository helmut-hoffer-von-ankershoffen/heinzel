"""Independent head inventory parity against explicit production records."""

import pytest

from heinzel.kernel import Config, HeinzelError, Kernel, Module, ModuleRecord, Origin
from heinzel.kernel._exposure import exposed
from heinzel.kernel._lets import Let, OperationLet
from heinzel.kernel._spec import hookimpl
from heinzel.testing._head_registry import HeadRegistry, fixture_records
from heinzel.testing.heads import HEADS, FakeKernel, OperationNotExposedError, operate

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("head", HEADS)
@pytest.mark.parametrize("dry_run", [False, True])
def test_overridden_hook_inventory_surface_and_invocation_parity(settings, head, dry_run):
    calls = []
    advertised = Module("advertised", "Hook declarations.")

    @advertised.operation
    def selected(dry_run: bool = False) -> str:
        """Return whether this call is a preview."""
        calls.append(dry_run)
        return "preview" if dry_run else "applied"

    @advertised.operation(heads={"cli"})
    def restricted() -> str:
        """Expose only on the CLI."""
        return "restricted"

    class HookModule(Module):
        @hookimpl
        def heinzel_lets(self):
            return tuple(reversed(advertised.lets))

    module = HookModule("sample", "Overridden inventory.")

    @module.operation
    def omitted() -> str:
        """Remain absent from the hook inventory."""
        pytest.fail("The omitted callback must never run")

    records = [record("zebra"), ModuleRecord("sample", module, Origin("fixture", "0", builtin=False))]
    real = Kernel(settings, records, config=Config.empty())
    fake = FakeKernel(settings=settings, records=records)
    for kind in (Let, OperationLet):
        assert fake.lets(kind) == real.lets(kind)
    assert [let.name for _, let in fake.lets(OperationLet)] == ["restricted", "selected", "ping"]
    assert exposed(fake, head) == exposed(real, head)
    expected_paths = [("sample", "selected"), ("zebra", "ping")]
    if head == "cli":
        expected_paths.insert(0, ("sample", "restricted"))
    assert [item.path for item in exposed(fake, head)] == expected_paths
    for kernel in (real, fake):
        with pytest.raises(OperationNotExposedError):
            operate(head, kernel, "sample.omitted")
        if head != "cli":
            with pytest.raises(OperationNotExposedError):
                operate(head, kernel, "sample.restricted")
    expected = operate(head, real, "sample.selected", dry_run=dry_run)
    actual = operate(head, fake, "sample.selected", dry_run=dry_run)
    assert actual.error_kind is expected.error_kind is None
    assert actual.status == expected.status
    result = "preview" if dry_run else "applied"
    assert actual.payload == expected.payload == ({"result": result} if head == "mcp" else result)
    assert calls == [dry_run, dry_run]


def test_default_installation_is_unmanaged_and_fails_closed(settings, monkeypatch):
    from heinzel.kernel import Installation

    monkeypatch.setattr(Installation, "__init__", lambda *a, **kw: pytest.fail("Real installation construction"))
    kernel = FakeKernel(settings=settings)
    installation = kernel.resolve(Installation)
    assert kernel.provides(Installation)
    assert installation.is_tool is False
    assert installation.core_pin() is None
    for name in ("prefix", "run", "attempt", "hz", "installed_core_version"):
        with pytest.raises(HeinzelError, match="Unmanaged fixture installation"):
            getattr(installation, name)


@pytest.mark.parametrize("factory", [False, True])
def test_installation_override_is_preserved(settings, factory):
    from heinzel.kernel import Installation
    from heinzel.kernel._compose import ServiceSet

    override = object()
    services = ServiceSet(factories={Installation: lambda: override}) if factory else {Installation: override}
    kernel = FakeKernel(settings=settings, services=services)
    assert kernel.resolve(Installation) is override


def record(name, *, builtin=False, essential=False):
    module = Module(name.rsplit(".", 1)[-1], "Fixture.", essential=essential)

    @module.operation
    def ping() -> str:
        """Return a fixed response."""
        return "pong"

    return ModuleRecord(name, module, Origin("fixture", "0", builtin=builtin))


@pytest.mark.parametrize("disabled", [[], ["tree"], ["tree.child"]])
def test_inventory_and_exposure_parity(settings, disabled):
    settings = settings.model_copy(update={"disabled_modules": disabled})
    records = [record("tree.child"), record("zebra"), record("tree", essential=True), record("tree.child.leaf")]
    real = Kernel(settings, records, config=Config.empty())
    fake = FakeKernel(settings=settings, records=records)
    assert fake.modules == real.modules
    assert fake.lets(Let) == real.lets(Let)
    for parent in [None, "tree", "tree.child", "absent"]:
        assert fake.children(parent) == real.children(parent)
    for item in real.modules:
        assert fake.module(item.qualname) is item
    for head in HEADS:
        assert [item.path for item in exposed(fake, head)] == [item.path for item in exposed(real, head)]
    with pytest.raises(KeyError) as actual:
        fake.module("absent")
    with pytest.raises(KeyError) as expected:
        real.module("absent")
    assert str(actual.value) == str(expected.value)


@pytest.mark.parametrize("builtin", [False, True])
@pytest.mark.parametrize("child", [False, True])
def test_collision_error_parity(settings, builtin, child):
    clash = "tree.ping" if child else "tree"
    records = [record("tree", builtin=True), record(clash, builtin=builtin), record(f"{clash}.below")]
    if builtin:
        with pytest.raises(HeinzelError) as expected:
            Kernel(settings, records, config=Config.empty())
        with pytest.raises(HeinzelError) as actual:
            HeadRegistry(records)
        assert str(actual.value) == str(expected.value)
    else:
        real = Kernel(settings, records, config=Config.empty())
        fake = FakeKernel(settings=settings, records=records)
        assert fake.modules == real.modules
        assert fake.errors == real.errors


def test_fixture_constructor_and_independent_reads(settings):
    declarations = record("sample").module.lets
    fake = FakeKernel(settings=settings, lets={"sample": declarations})
    assert fake.module("sample").module.lets == declarations
    assert not hasattr(fake, "_kernel")
    assert [item.qualname for item in fake.modules] == ["sample"]
    assert fake.children(None) == fake.modules
    assert fake.lets(Let) == [(fake.module("sample"), item) for item in declarations]
    with pytest.raises(ValueError, match="Supply records or lets"):
        FakeKernel(settings=settings, records=[record("sample")], lets={})


def test_rejected_service_keeps_module_inventory_parity(settings):
    class Service:
        pass

    records = [record("first"), record("second")]
    for item in records:
        item.module.service(Service)
    real = Kernel(settings, records, config=Config.empty())
    fake = FakeKernel(settings=settings, records=records)
    assert "second" in real.errors
    assert fake.errors == real.errors
    assert fake.modules == real.modules
    assert fake.lets(Let) == real.lets(Let)
    assert fake.settings_of() == real.settings_of()
    for head in HEADS:
        assert [item.path for item in exposed(fake, head)] == [item.path for item in exposed(real, head)]


def test_reused_fixture_callback_keeps_backend_ownership_parity(settings):
    declarations = record("sample").module.lets
    supplied = {"first": declarations, "second": declarations}
    real = Kernel(settings, fixture_records(supplied), config=Config.empty())
    fake = FakeKernel(settings=settings, lets=supplied)
    assert "second" in real.errors
    assert fake.errors == real.errors
    assert [item.qualname for item in fake.modules] == [item.qualname for item in real.modules]
    assert fake._operation_owners[declarations[0].func] == "first ping"
    assert real._capabilities._owners[declarations[0].func].label == "first ping"
    for head in HEADS:
        assert [item.path for item in exposed(fake, head)] == [item.path for item in exposed(real, head)]
    for (_, actual), (_, expected) in zip(fake.lets(Let), real.lets(Let), strict=True):
        assert actual is expected


def test_independent_invocation_refuses_unknown_and_unauthenticated(settings, monkeypatch):
    from heinzel.kernel import CurrentUser

    module = Module("private", "Private fixture.")
    calls = []

    @module.operation(private=True)
    def secret(kernel: Kernel) -> str:
        """Return a secret only to an authenticated caller."""
        assert kernel.module("private").module.lets == module.lets
        calls.append("secret")
        return "allowed"

    monkeypatch.setattr(Kernel, "__init__", lambda *a, **kw: pytest.fail("Concrete Kernel construction"))
    fake = FakeKernel(settings=settings, lets={"private": module.lets})
    operation = fake.lets(OperationLet)[0][1]
    with pytest.raises(HeinzelError, match="authenticated"):
        fake.invoke(operation)
    unknown = record("unknown").module.lets[0]
    with pytest.raises(HeinzelError, match="Unknown fixture operation"):
        fake.invoke(unknown)
    assert calls == []
    with fake.resolve(CurrentUser).local("cli"):
        assert fake.invoke(operation) == "allowed"
    assert calls == ["secret"]


def test_independent_factory_failure_is_lazy_and_retryable(settings, monkeypatch):
    from heinzel.kernel._compose import ServiceSet

    class Service:
        pass

    calls = []

    def factory():
        calls.append("attempt")
        if len(calls) == 1:
            msg = "try again"
            raise HeinzelError(msg)
        return Service()

    monkeypatch.setattr(Kernel, "__init__", lambda *a, **kw: pytest.fail("Concrete Kernel construction"))
    fake = FakeKernel(settings=settings, services=ServiceSet(factories={Service: factory}))
    assert calls == []
    with pytest.raises(HeinzelError, match="try again"):
        fake.resolve(Service)
    assert fake.resolve(Service) is fake.resolve(Service)
    assert calls == ["attempt", "attempt"]


def test_independent_settings_are_explicit_models(settings):
    from heinzel.kernel._config import ModuleSettings

    module = Module("configured", "Settings fixture.")

    @module.settings
    class Options(ModuleSettings):
        greeting: str = "default"

    supplied = Options(greeting="fixture")
    fake = FakeKernel(settings=settings, lets={"configured": module.lets}, services={Options: supplied})
    assert fake.resolve(Options) is supplied
    assert fake.settings_of()[0] == ("hz", settings)
    assert fake.settings_of()[-1] == ("configured", supplied)
    defaults = FakeKernel(settings=settings, lets={"configured": module.lets})
    assert defaults.resolve(Options).greeting == "default"
    real = Kernel(settings, fixture_records({"configured": module.lets}), config=Config.empty())
    assert defaults.settings_of() == real.settings_of()


@pytest.mark.parametrize("backend", [Kernel, FakeKernel])
def test_kernel_annotation_injection_method_parity(settings, backend):
    from typing import Annotated

    module = Module("sample", "Structural kernel fixture.")

    @module.operation
    def inventory(kernel: Annotated[Kernel, "injected"]) -> list[str]:
        """Read the registered module names."""
        return [record.qualname for record in kernel.modules]

    records = fixture_records({"sample": module.lets})
    kernel = (
        Kernel(settings, records, config=Config.empty())
        if backend is Kernel
        else FakeKernel(settings=settings, records=records)
    )
    operation = kernel.lets(OperationLet)[0][1]
    assert kernel.provides(Kernel)
    assert kernel.provides(Annotated[Kernel, "injected"])
    assert kernel.resolve(Kernel) is kernel
    assert kernel.available(inventory)
    assert kernel.call(inventory) == ["sample"]
    assert kernel.invoke(operation) == ["sample"]
    with pytest.raises(HeinzelError, match="Invalid arguments"):
        kernel.invoke(operation, kernel=object())


@pytest.mark.parametrize(
    ("method", "reason"),
    [
        ("layer_stack", "Filesystem configuration layers"),
        ("resolve_builtin_service", "Built-in service provenance"),
        ("resolve_registered_service", "selected registered service"),
    ],
)
def test_injected_fake_refuses_concrete_capabilities(settings, method, reason):

    module = Module("sample", "Concrete capability refusal.")

    @module.operation
    def concrete(kernel: Kernel) -> None:
        """Request a concrete capability unavailable to the fake."""
        if method == "layer_stack":
            kernel.layer_stack()
        elif method == "resolve_builtin_service":
            kernel.resolve_builtin_service(object, "sample")
        else:
            kernel.resolve_registered_service(object, kernel.module("sample"))

    kernel = FakeKernel(settings=settings, lets={"sample": module.lets})
    operation = kernel.lets(OperationLet)[0][1]
    for invoke in (lambda: kernel.call(concrete), lambda: kernel.invoke(operation)):
        with pytest.raises(HeinzelError, match=rf"{reason} (?:is|are) unavailable; use RealKernelFixture"):
            invoke()


def test_host_cannot_replace_structurally_injected_kernel(settings):
    from heinzel.kernel._compose import ServiceSet

    for services in ({Kernel: object()}, ServiceSet(factories={Kernel: object})):
        with pytest.raises(HeinzelError, match="Host services cannot replace"):
            FakeKernel(settings=settings, services=services)


@pytest.mark.parametrize("fixture", ["fake", "real"])
@pytest.mark.parametrize("factory", [False, True])
def test_supplied_identity_skips_the_default_on_both_backends(settings, monkeypatch, fixture, factory):
    from heinzel.kernel import CurrentUser
    from heinzel.kernel._compose import ServiceSet
    from heinzel.testing import heads

    monkeypatch.setattr(heads._MemoryUser, "__init__", lambda *a, **kw: pytest.fail("Overridden default built"))
    user = CurrentUser(settings.state_dir / "identity")
    services = ServiceSet(factories={CurrentUser: lambda: user}) if factory else {CurrentUser: user}
    backend = FakeKernel if fixture == "fake" else heads.RealKernelFixture
    assert backend(settings=settings, services=services).resolve(CurrentUser) is user


def test_fixture_services_compose_through_the_kernel_service_set():
    from heinzel.kernel._compose import ServiceSet
    from heinzel.testing._services import fixture_services

    class Default:
        pass

    class Other:
        pass

    built = []

    def default():
        built.append("default")
        return Default()

    composed = fixture_services(None, {Default: default})
    assert isinstance(composed, ServiceSet)
    assert isinstance(composed.instances[Default], Default)
    override = Default()
    assert fixture_services({Default: override}, {Default: default}).instances[Default] is override
    lazy = fixture_services(ServiceSet(factories={Default: Default}), {Default: default, Other: Other})
    assert Default not in lazy.instances
    assert lazy.factories == {Default: Default}
    assert isinstance(lazy.instances[Other], Other)
    assert built == ["default"]
