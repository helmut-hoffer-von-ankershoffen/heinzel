"""Built-in kernel services and injected host services use the same resolver."""

from typing import TYPE_CHECKING

import pytest

from heinzel.kernel import Config, CurrentUser, HeinzelError, Kernel, Module, ModuleRecord, Origin, Progress, Settings
from heinzel.kernel._bindings import CapabilityView
from heinzel.kernel._compose import ServiceSet
from heinzel.testing.heads import FakeKernel

if TYPE_CHECKING:
    from heinzel.kernel._head_view import HeadKernel
    from heinzel.spec import KernelView

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("kernel_type", [Kernel, FakeKernel])
def test_host_installed_factory_is_lazy_and_uses_the_normal_resolver(settings, kernel_type):
    created: list[Progress] = []

    def make_progress(config: Settings) -> Progress:
        assert config is settings
        progress = Progress()
        created.append(progress)
        return progress

    services = ServiceSet(factories={Progress: make_progress})
    first: HeadKernel = kernel_type(settings=settings, services=services)
    second: KernelView = kernel_type(settings=settings, services=services)
    assert not created
    assert first.resolve(Progress) is first.resolve(Progress)
    assert first.resolve(Progress) is not second.resolve(Progress)
    assert created == [first.resolve(Progress), second.resolve(Progress)]


@pytest.mark.parametrize("kernel_type", [Kernel, FakeKernel])
def test_host_override_does_not_claim_a_registered_service(settings, kernel_type):
    class Contract:
        pass

    class Implementation(Contract):
        pass

    module = Module("example", "Example")
    module.service(Contract, Implementation)
    record = ModuleRecord("example", module, Origin("heinzel", "1", builtin=True))
    fake = Contract()
    kernel = kernel_type(settings=settings, records=[record], services=ServiceSet(instances={Contract: fake}))
    assert kernel.resolve(Contract) is fake
    with pytest.raises(HeinzelError, match="selected registered service is unavailable"):
        kernel.resolve_registered_service(Contract, record)


@pytest.mark.parametrize("kernel_type", [Kernel, FakeKernel])
@pytest.mark.parametrize("kind", [Kernel, Settings, Config, CapabilityView])
@pytest.mark.parametrize("factory", [False, True])
def test_host_services_cannot_replace_protected_bindings(settings, kernel_type, kind, factory):
    services = ServiceSet(factories={kind: object}) if factory else ServiceSet(instances={kind: object()})
    with pytest.raises(HeinzelError, match="Host services cannot replace"):
        kernel_type(settings=settings, services=services)


def test_fake_identity_default_is_eager_and_overrides_suppress_it(settings, monkeypatch):
    from heinzel.testing import heads

    created: list[CurrentUser] = []

    def memory_user(settings: Settings) -> CurrentUser:
        user = CurrentUser(settings.state_dir / "identity")
        created.append(user)
        return user

    monkeypatch.setattr(heads, "_MemoryUser", memory_user)
    first = FakeKernel(settings=settings)
    second = FakeKernel(settings=settings)
    assert len(created) == 2
    assert first.resolve(CurrentUser) is created[0]
    assert second.resolve(CurrentUser) is created[1]
    supplied = CurrentUser(settings.state_dir / "supplied")
    legacy = FakeKernel(settings=settings, services={CurrentUser: supplied})
    lazy = FakeKernel(settings=settings, services=ServiceSet(factories={CurrentUser: memory_user}))
    assert len(created) == 2
    assert legacy.resolve(CurrentUser) is supplied
    assert lazy.resolve(CurrentUser) is lazy.resolve(CurrentUser)
    assert len(created) == 3


@pytest.mark.parametrize("kernel_type", [Kernel, FakeKernel])
def test_identity_instance_precedes_factory(settings, kernel_type):
    user = CurrentUser(settings.state_dir / "identity")

    def forbidden() -> CurrentUser:
        pytest.fail("An instance must suppress its factory")

    kernel = kernel_type(
        settings=settings, services=ServiceSet(instances={CurrentUser: user}, factories={CurrentUser: forbidden})
    )
    assert kernel.resolve(CurrentUser) is user


def test_defaults_and_explicit_services_have_injection_parity(settings):
    default = Kernel(settings)
    injected_progress = Progress()
    injected = Kernel(settings, services=ServiceSet(instances={Progress: injected_progress}))

    def use_progress(progress: Progress) -> Progress:
        return progress

    assert default.call(use_progress) is default.resolve(Progress)
    assert injected.call(use_progress) is injected_progress
    assert injected.resolve(Progress) is injected_progress
    assert default.resolve(Progress) is not injected_progress


def test_service_set_retains_published_identity_and_pickle_reference():
    import pickle

    from heinzel.services.core._composition import ServiceSet as CoreServiceSet

    assert CoreServiceSet is ServiceSet
    assert ServiceSet.__module__ == "heinzel.kernel._compose"
    assert pickle.dumps(ServiceSet, protocol=0) == b"cheinzel.kernel._compose\nServiceSet\np0\n."


def test_service_set_builds_eager_defaults_in_order_and_retains_lazy_factories():
    from heinzel.services.core._composition import build_service_set

    calls = []
    first, second, deferred = object(), object(), object()

    def create(kind, value):
        calls.append(kind)
        return value

    eager = {str: lambda: create(str, first), int: lambda: create(int, second)}
    lazy = {bytes: lambda: create(bytes, deferred)}
    result = build_service_set(ServiceSet(), eager=eager, lazy=lazy)
    assert calls == [str, int]
    assert result.instances == {str: first, int: second}
    assert result.factories[bytes] is lazy[bytes]
    lazy.clear()
    assert result.factories[bytes]() is deferred
    assert calls == [str, int, bytes]


@pytest.mark.parametrize("as_factory", [False, True])
def test_overrides_prevent_default_construction(as_factory):
    from heinzel.services.core._composition import build_service_set

    def forbidden():
        pytest.fail("An overridden default must never be constructed")

    supplied = ServiceSet(factories={str: forbidden}) if as_factory else ServiceSet(instances={str: "host"})
    result = build_service_set(supplied, eager={str: forbidden}, lazy={})
    assert str not in result.instances


def test_eager_factory_failure_retains_exception_identity_and_stops_construction():
    from heinzel.services.core._composition import build_service_set

    failure = LookupError("factory failed")

    def fail():
        raise failure

    def forbidden():
        pytest.fail("Construction must stop at the first failure")

    with pytest.raises(LookupError) as raised:
        build_service_set(ServiceSet(), eager={str: fail, int: forbidden}, lazy={})
    assert raised.value is failure


def test_lazy_host_dependencies_resolve_before_consumer_and_cache(settings):
    order = []

    def dependency() -> Progress:
        order.append("dependency")
        return Progress()

    def consumer(progress: Progress) -> str:
        order.append("consumer")
        assert progress is kernel.resolve(Progress)
        return "ready"

    kernel = Kernel(settings, services=ServiceSet(factories={str: consumer, Progress: dependency}))
    assert order == []
    assert kernel.resolve(str) == "ready"
    assert kernel.resolve(str) == "ready"
    assert order == ["dependency", "consumer"]
