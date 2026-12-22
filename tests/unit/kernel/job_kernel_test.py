"""The kernel of one scheduled run answers alone only what other plugins can't change (ADR 0169)."""

import sys
import threading
import types
from datetime import datetime

import pytest

from heinzel import AccessStatus, AccessTest, Adapters, AiAccess
from heinzel.kernel import CapabilityView, Config, CredentialLet, Credentials, HeinzelError, Kernel, Module, Origin
from heinzel.kernel._boot import ANSWERED_ALONE, JobKernel
from heinzel.kernel._kernel import ModuleRecord
from heinzel.kernel._lets import JobLet, ServiceLet
from heinzel.kernel._settings import Settings
from heinzel.modules.system.credential._models import CredentialSettings
from heinzel.modules.system.credential._service import make_credentials
from heinzel.services.core._job_start import OtherPlugins, loaded_lets

pytestmark = pytest.mark.unit


class Own:
    """A service of the job's plugin."""


class Theirs:
    """A service of another plugin."""


def _record(name, provides):
    module = Module(name, f"The {name} plugin.")
    module.service(provides)
    token = module.credential(name="token", purpose="Sign in")

    @module.job(schedule="@daily", name="run")
    def run(service: provides) -> object:
        """Run."""
        return service

    return ModuleRecord(name, module, Origin(f"heinzel-{name}", "1.0", builtin=False)), run, token


@pytest.fixture
def plugins():
    return {"own": _record("own", Own), "theirs": _record("theirs", Theirs)}


@pytest.fixture
def loads():
    return []


@pytest.fixture
def kernel(plugins, loads):
    def find_all():
        loads.append(threading.get_ident())
        return [record for record, _, _ in plugins.values()], {"broken": "ImportError: gone"}

    return JobKernel(Settings(), ([plugins["own"][0]], {}), Config.empty(), find_all=find_all)


def test_a_job_with_its_own_service_loads_no_other_plugin(kernel, plugins, loads):
    assert isinstance(kernel.call(plugins["own"][1]), Own)
    assert kernel.resolve(Kernel) is kernel
    assert kernel.available(plugins["own"][1])
    assert not kernel.provides(str)
    assert not kernel.provides(datetime)
    assert loads == []


def test_another_plugins_service_loads_all_once_and_keeps_what_was_built(kernel, plugins, loads):
    own = kernel.resolve(Own)
    assert isinstance(kernel.call(plugins["theirs"][1]), Theirs)
    assert kernel.resolve(Own) is own
    assert kernel.resolve(Kernel) is kernel
    assert [record.qualname for record in kernel.modules] == ["own", "theirs"]
    assert kernel.errors == {"broken": "ImportError: gone"}
    assert len(loads) == 1


def test_a_job_reads_through_another_plugins_connector(loads):
    module, connector = Module("own", "Asks."), Module("theirs", "Serves.")

    @connector.provides("ai-access", modes={"read"}, name="alpha")
    class Alpha:
        def status(self) -> AccessStatus:
            return AccessStatus(title="Alpha", summary="For tests", installed=True)

        def test(self) -> AccessTest:
            return AccessTest(ok=True, detail="alpha")

    @module.job(schedule="@daily", name="run", requires=["ai-access:read"])
    def run(options: Adapters[AiAccess]) -> list[str]:
        """List the options."""
        return [options[name].status().title for name in options]

    records = [ModuleRecord(m.name, m, Origin(f"heinzel-{m.name}", "1", builtin=False)) for m in (module, connector)]
    full = Kernel(Settings(), records, {}, Config.empty())

    def find_all():
        loads.append(1)
        return records, {}

    kernel = JobKernel(Settings(), (records[:1], {}), Config.empty(), find_all=find_all)
    assert kernel.call(run) == full.call(run) == ["Alpha"]
    assert len(loads) == 1


def test_a_service_being_built_while_the_others_load_is_built_once(plugins, loads):
    built = []

    class Asking:
        def __init__(self, kernel: Kernel) -> None:
            built.append(self)
            self.modules = kernel.modules

    record, _, _ = _record("own", Asking)

    def find_all():
        loads.append(1)
        return [record, plugins["theirs"][0]], {}

    kernel = JobKernel(Settings(), ([record], {}), Config.empty(), find_all=find_all)
    asking = kernel.resolve(Asking)
    assert len(asking.modules) == 2
    assert kernel.resolve(Asking) is asking
    assert (len(built), len(loads)) == (1, 1)


@pytest.mark.parametrize("name", sorted(n for n in set(dir(Kernel)) - ANSWERED_ALONE if not n.startswith("__")))
def test_every_other_name_of_the_kernel_loads_all(kernel, loads, name):
    getattr(kernel, name)
    assert len(loads) == 1


def test_the_capability_view_shows_every_adapter(kernel, loads):
    kernel.resolve(CapabilityView)
    assert len(loads) == 1


def test_loaded_only_looks_at_what_is_there(kernel, loads):
    assert [record.qualname for record, _ in loaded_lets(kernel, JobLet)] == ["own"]
    assert loads == []
    assert [record.qualname for record, _ in kernel.lets(ServiceLet)] == ["own", "theirs"]


def test_threads_asking_together_load_once(kernel, loads):
    seen = []
    threads = [threading.Thread(target=lambda: seen.append(len(kernel.modules))) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert seen == [2] * 8
    assert len(loads) == 1


def test_loading_that_needs_every_plugin_fails_loudly(plugins):
    kernel = JobKernel(Settings(), ([plugins["own"][0]], {}), Config.empty(), find_all=lambda: (kernel.modules, {}))
    with pytest.raises(HeinzelError, match="asked for modules"):
        _ = kernel.modules


def test_a_plugin_reads_its_own_credential_alone(kernel, plugins, loads, monkeypatch):
    monkeypatch.setenv("HZ_CREDENTIAL_OWN_TOKEN", "x")
    credentials = make_credentials(kernel, CredentialSettings(backend="environment"))
    assert isinstance(credentials, Credentials)
    credentials.has(plugins["own"][2])
    assert loads == []
    assert {found.module for found in credentials.declared} == {"own", "theirs"}
    credentials.has(plugins["theirs"][2])
    with pytest.raises(HeinzelError, match="not declared"):
        credentials.has(CredentialLet(name="token", purpose="Nobody's"))


def test_importing_an_unloaded_plugin_gets_the_module_discovery_loads(monkeypatch):
    real = types.ModuleType("heinzel_never_loaded")
    guard = OtherPlugins({"heinzel_never_loaded": "never"})
    monkeypatch.setattr(sys, "meta_path", [guard, *sys.meta_path])

    with pytest.raises(ModuleNotFoundError):  # the job's plugin itself is still being loaded
        __import__("heinzel_never_loaded")
    assert guard.refused == "heinzel_never_loaded"

    guard.load = lambda name: types.SimpleNamespace(errors={"never": "ValueError: broken"})
    with pytest.raises(ModuleNotFoundError, match="could not be loaded: ValueError: broken"):
        __import__("heinzel_never_loaded")

    def load(name):
        sys.modules[name] = real
        return types.SimpleNamespace(errors={})

    guard.load = load
    try:
        assert __import__("heinzel_never_loaded") is real
        assert sys.modules["heinzel_never_loaded"] is real
    finally:
        sys.modules.pop("heinzel_never_loaded", None)


def test_changed_settings_are_taken_up_by_the_complete_kernel(tmp_path, monkeypatch, plugins, loads):
    monkeypatch.setenv("HZ_CONFIG_HOME", str(tmp_path))

    def find_all():
        loads.append(1)
        return [record for record, _, _ in plugins.values()], {}

    kernel = JobKernel(Settings(), ([plugins["own"][0]], {}), Config.empty(), find_all=find_all)
    assert not kernel.refresh_live_bindings()
    assert loads == []
    kernel._live.stamp = ("changed",)
    kernel.refresh_live_bindings()
    assert loads == [1]
