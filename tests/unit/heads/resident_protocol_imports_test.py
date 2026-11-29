"""Runtime imports after an installation changes files beneath a resident process."""

import builtins
import importlib
import importlib.util
import inspect
import pickle
from typing import get_type_hints

import pytest

pytestmark = pytest.mark.unit

MODULES = (
    "heinzel.heads._compose",
    "heinzel.heads._served_tools",
    "heinzel.heads._stream",
    "heinzel.heads.api",
    "heinzel.heads.api._app",
    "heinzel.heads.api._routes",
    "heinzel.heads.cli",
    "heinzel.heads.cli._app",
    "heinzel.heads.cli._chat",
    "heinzel.heads.cli._command",
    "heinzel.heads.cli._join",
    "heinzel.heads.cli._mount",
    "heinzel.heads.cli._overview",
    "heinzel.heads.cli._serve",
    "heinzel.heads.cli._setup",
    "heinzel.heads.cli._update",
    "heinzel.heads.daemon",
    "heinzel.heads.mcp",
    "heinzel.heads.mcp._app",
    "heinzel.heads.web",
    "heinzel.heads.web._assets",
    "heinzel.heads.web._browser_bridge",
    "heinzel.heads.web._chatgpt_signin",
    "heinzel.heads.web._factory",
    "heinzel.heads.web._lifecycle",
    "heinzel.heads.web._mcp",
    "heinzel.heads.web._stream",
    "heinzel.heads.web._updates",
    "heinzel.heads.web._widget",
    "heinzel.heads.web._workspace_version",
    "heinzel.kernel._exposure",
    "heinzel.kernel._paths",
    "heinzel.kernel.session._chat_tools",
    "heinzel.kernel.session._presence_marks",
    "heinzel.modules.system.client._workspace_version",
    "heinzel.modules.system.lifecycle._verify",
    "heinzel.modules.system.updater._schedule",
    "heinzel.modules.system.updater._schedule_kernel",
)


def _updated_module(name):
    original = importlib.import_module(name)
    spec = importlib.util.spec_from_file_location(name, original.__file__)
    return spec, importlib.util.module_from_spec(spec)


@pytest.mark.parametrize("name", MODULES)
def test_updated_consumer_loads_without_resident_protocol_exports(name, monkeypatch):
    from heinzel.kernel import _kernel

    spec, updated = _updated_module(name)
    real_import = builtins.__import__

    def resident_import(module, *args, **kwargs):
        if module in {"heinzel.kernel._head_view", "heinzel.spec._kernel_view", "heinzel.spec"}:
            raise ModuleNotFoundError(name=module)
        return real_import(module, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.delattr(_kernel, "__getattr__")
        patch.setattr(builtins, "__import__", resident_import)
        spec.loader.exec_module(updated)
    for annotation in ("HeadKernel", "KernelView"):
        if annotation in vars(updated):
            assert vars(updated)[annotation] is _kernel.Kernel
    if name.endswith(("updater._schedule", "updater._schedule_kernel")):
        assert updated.UpdateKernel._is_protocol
    elif "OperationKernel" in vars(updated):
        assert updated.OperationKernel is _kernel.Kernel
    if name in FACTORIES:
        assert get_type_hints(updated.build)["kernel"] is _kernel.Kernel


@pytest.mark.parametrize("name", MODULES)
@pytest.mark.parametrize("failure", [ImportError, ModuleNotFoundError])
def test_protocol_import_does_not_hide_dependency_failure(name, failure, monkeypatch):
    spec, updated = _updated_module(name)
    real_import = builtins.__import__

    def broken_import(module, *args, **kwargs):
        if module == "heinzel.kernel" and ("_kernel" in args[2] or name.endswith("updater._schedule_kernel")):
            message = "broken dependency"
            raise failure(message, name="broken_dependency")
        return real_import(module, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(builtins, "__import__", broken_import)
        if name in RUNTIME_KERNEL_CONSUMERS:
            with pytest.raises(failure) as error:
                spec.loader.exec_module(updated)
            assert error.value.name == "broken_dependency"
        else:
            # Annotation-only consumers load without the optional runtime protocol.
            spec.loader.exec_module(updated)


FACTORIES = ("heinzel.heads.cli", "heinzel.heads.api._app", "heinzel.heads.mcp._app", "heinzel.heads.web._factory")
PUBLIC_FACTORIES = (*FACTORIES, "heinzel.heads.api", "heinzel.heads.mcp", "heinzel.heads.web")
RUNTIME_KERNEL_CONSUMERS = (
    *FACTORIES,
    "heinzel.heads.web",
    "heinzel.heads.mcp",
    "heinzel.kernel.session._chat_tools",
    "heinzel.modules.system.updater._schedule_kernel",
)


def test_update_kernel_uses_public_runtime_types(monkeypatch):
    from heinzel.kernel import Config, ModuleRecord, OperationLet, Settings

    spec, updated = _updated_module("heinzel.modules.system.updater._schedule_kernel")
    real_import = builtins.__import__

    def public_import(module, *args, **kwargs):
        if module.startswith(("heinzel.kernel._", "heinzel.spec")):
            raise AssertionError(module)
        if module == "heinzel.kernel":
            assert all(not name.startswith("_") for name in args[2])
        return real_import(module, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(builtins, "__import__", public_import)
        spec.loader.exec_module(updated)

    contract = updated.UpdateKernel
    assert contract._is_protocol
    assert get_type_hints(contract.config.fget)["return"] is Config
    assert get_type_hints(contract.settings.fget)["return"] is Settings
    assert get_type_hints(contract.lets)["return"] == list[tuple[ModuleRecord, OperationLet]]
    assert get_type_hints(contract.invoke)["operation"] is OperationLet
    assert get_type_hints(contract.resolve)["return"] is contract.resolve.__type_params__[0]


@pytest.mark.parametrize("name", PUBLIC_FACTORIES)
def test_public_factory_annotations_preserve_protocol(name):
    from heinzel.kernel._head_view import HeadKernel

    assert get_type_hints(importlib.import_module(name).build)["kernel"] is HeadKernel


def test_public_runtime_annotations_resolve():
    from heinzel.kernel._head_view import HeadKernel
    from heinzel.kernel.session._chat_tools import ChatTool, write_budget
    from heinzel.spec import KernelView

    assert get_type_hints(ChatTool)["kernel"] is HeadKernel
    assert get_type_hints(write_budget)["kernel"] is KernelView


@pytest.mark.parametrize("name", ["HeadKernel", "OperationKernel", "KernelView"])
def test_kernel_facade_exports_original_protocol(name):
    from heinzel.kernel import _kernel

    source = "heinzel.spec._kernel_view" if name == "KernelView" else "heinzel.kernel._head_view"
    assert getattr(_kernel, name) is getattr(importlib.import_module(source), name)


def test_kernel_facade_rejects_unknown_export():
    from heinzel.kernel import _kernel

    with pytest.raises(AttributeError, match="unknown_export"):
        _ = _kernel.unknown_export


@pytest.mark.parametrize("failure", [ImportError, ModuleNotFoundError])
def test_facade_propagates_protocol_dependency_failure(failure, monkeypatch):
    from heinzel.kernel import _kernel

    real_import = _kernel.import_module

    def broken_import(module, *args, **kwargs):
        if module == "heinzel.spec._kernel_view":
            message = "broken dependency"
            raise failure(message, name="broken_dependency")
        return real_import(module, *args, **kwargs)

    monkeypatch.setattr(_kernel, "import_module", broken_import)
    with pytest.raises(failure) as error:
        getattr(_kernel, "KernelView", _kernel.Kernel)
    assert error.value.name == "broken_dependency"


@pytest.mark.parametrize("name", ["heinzel.heads.api", "heinzel.heads.mcp", "heinzel.heads.web"])
def test_public_factory_is_implementation_factory(name):
    facade = importlib.import_module(name)
    suffix = "_factory" if name == "heinzel.heads.web" else "_app"
    implementation = importlib.import_module(f"{name}.{suffix}")

    assert facade.build is implementation.build
    assert inspect.getsourcefile(facade.build) == implementation.__file__
    hints = get_type_hints(facade.build)
    if name == "heinzel.heads.mcp":
        from mcp.server import MCPServer

        assert facade.MCPServer is MCPServer
        assert hints["tokens"] == facade.McpTokens | None
        payload = pickle.dumps(facade.build, protocol=0)
        assert payload == b"cheinzel.heads.mcp\nbuild\np0\n."
        assert pickle.loads(payload) is implementation.build  # noqa: S301 - asserted literal above
    else:
        assert hints["return"] is facade.FastAPI
    if name == "heinzel.heads.web":
        assert facade.build.__module__ == name
        assert pickle.loads(pickle.dumps(facade.build)) is facade.build  # noqa: S301 - our own callable
        assert hints["devices"] == facade.Devices | None
        assert hints["mcp_tokens"] == facade.McpTokens | None
