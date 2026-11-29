"""The installer keeps its published path, class home and patch seams after moving to services (K2b)."""

import contextlib
import pickle
import subprocess
import sys
from pathlib import Path

import pytest

import heinzel.kernel
from heinzel.kernel.install import _installation as published
from heinzel.services.install import _installation as service
from heinzel.services.install import _receipt_pins, _receipt_policy, _tool_commands

pytestmark = pytest.mark.unit


class _Quiet:
    def task(self, _activity: str) -> contextlib.AbstractContextManager[None]:
        return contextlib.nullcontext()


def test_the_historical_path_is_the_service_module():
    assert published is service
    assert heinzel.kernel.Installation is service.Installation
    assert heinzel.kernel.ToolConstraintPolicy is _receipt_policy.ToolConstraintPolicy is service.ToolConstraintPolicy
    assert service.validate_receipt_policy is _receipt_policy.validate_receipt_policy
    assert issubclass(service.Installation, _tool_commands.ToolCommands)
    for name in ("RECEIPT_FILENAME", "COMMAND_TIMEOUT", "HZ_TIMEOUT", "Runner"):
        assert getattr(published, name) is getattr(_tool_commands, name), name
    assert published._read_tool_receipt is _tool_commands.read_tool_receipt
    assert published._MAX_RECEIPT_BYTES == _tool_commands.MAX_RECEIPT_BYTES


@pytest.mark.parametrize("name", ["Installation", "ToolConstraintPolicy", "CorePin", "IndexPluginPin"])
def test_classes_keep_their_published_module_and_pickle_path(name):
    cls = getattr(published, name)
    assert (cls.__module__, cls.__qualname__) == ("heinzel.kernel.install._installation", name)
    reference = f"cheinzel.kernel.install._installation\n{name}\np0\n.".encode()
    assert pickle.dumps(cls, protocol=0) == reference
    assert pickle.loads(reference) is cls  # noqa: S301 - fixed class reference in test


def test_a_patched_timeout_reaches_the_moved_hz_probe(monkeypatch, tmp_path: Path):
    seen: list[float] = []

    def run(*_args: object, **kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.append(kwargs["timeout"])  # type: ignore[arg-type]
        return subprocess.CompletedProcess([], 0, "ok", "")

    monkeypatch.setattr(published, "HZ_TIMEOUT", 7)
    monkeypatch.setattr(published.subprocess, "run", run)
    installation = published.Installation(_Quiet(), prefix=tmp_path, uv="uv")  # type: ignore[arg-type]
    assert installation.hz("--version") == "ok"
    assert seen == [7]
    monkeypatch.undo()
    assert _tool_commands.HZ_TIMEOUT == 120


def test_a_patched_receipt_limit_reaches_the_moved_reader(monkeypatch, tmp_path: Path):
    receipt = tmp_path / "uv-receipt.toml"
    receipt.write_text("[tool]\nrequirements = []\n")
    receipt.chmod(0o600)
    monkeypatch.setattr(published, "_MAX_RECEIPT_BYTES", 4)
    with pytest.raises(ValueError, match="unsafe or too large"):
        _tool_commands.read_tool_receipt_bytes(tmp_path)
    monkeypatch.undo()
    assert _tool_commands.read_tool_receipt(tmp_path) == {"tool": {"requirements": []}}


def test_a_patched_distribution_reaches_the_moved_target_binding(monkeypatch, tmp_path: Path):
    prefix = tmp_path / "fixture-owned"
    prefix.mkdir()
    monkeypatch.setattr(published, "CORE_DISTRIBUTION", "fixture-owned")
    assert _receipt_pins.CORE_DISTRIBUTION == "fixture-owned"
    installation = published.Installation(_Quiet(), prefix=prefix, uv="uv")  # type: ignore[arg-type]
    with pytest.raises(published.HeinzelError, match="Cannot verify the running uv tool") as refused:
        installation._tool_target()
    assert isinstance(refused.value.__cause__, FileNotFoundError)  # past the name check, at the receipt


def test_a_deleted_shared_name_is_restored_in_the_leaf(monkeypatch):
    monkeypatch.delattr(published, "HZ_TIMEOUT")
    assert not hasattr(_tool_commands, "HZ_TIMEOUT")
    monkeypatch.undo()
    assert _tool_commands.HZ_TIMEOUT is published.HZ_TIMEOUT


def test_the_split_modules_import_no_kernel():
    for module in (service, _tool_commands, _receipt_policy):
        source = Path(module.__file__).read_text()
        assert "from heinzel.kernel" not in source
        assert "import heinzel.kernel" not in source
    assert "heinzel.kernel.install._installation" in sys.modules
