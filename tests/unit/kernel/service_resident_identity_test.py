"""Fresh composition and direct imports share a resident generation's ABI."""

import importlib
import runpy
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[3] / "src/heinzel"


@pytest.mark.parametrize("direct_first", [False, True])
def test_resident_services_keep_injection_and_error_identity(monkeypatch, direct_first):
    # Execute definitions independently to model classes loaded before wheel replacement.
    from heinzel.services import core

    residents = {}
    for name in ("_progress", "_prompter"):
        module_name = f"heinzel.kernel.{name}"
        monkeypatch.delitem(sys.modules, module_name, raising=False)
        spec = importlib.util.spec_from_file_location(module_name, ROOT / "services/core" / f"{name}.py")
        assert spec is not None
        assert spec.loader is not None
        legacy = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(legacy)
        residents[name] = legacy
        monkeypatch.setitem(sys.modules, legacy.__name__, legacy)
        monkeypatch.delitem(sys.modules, f"heinzel.services.core.{name}", raising=False)
        monkeypatch.delattr(core, name, raising=False)

    class LegacyError(Exception):
        pass

    residents["_prompter"].HeinzelError = LegacyError

    def direct_imports():
        for name, resident in residents.items():
            imported = importlib.import_module(f"heinzel.services.core.{name}")
            assert imported is resident
            for symbol in (
                ("Progress", "_drop")
                if name == "_progress"
                else ("Prompter", "ScriptedPrompter", "ScriptExhausted", "_prompt", "_bounds", "_typed")
            ):
                assert getattr(imported, symbol) is getattr(resident, symbol)

    if direct_first:
        direct_imports()
    composition = runpy.run_path(str(ROOT / "kernel/_compose.py"))
    direct_imports()
    progress = residents["_progress"].Progress
    prompter = residents["_prompter"].Prompter
    defaults = composition["default_services"](composition["ServiceSet"]())
    assert type(defaults.instances[progress]) is progress
    assert type(defaults.instances[prompter]) is prompter
    with pytest.raises(LegacyError, match="nobody"):
        defaults.instances[prompter].read("Name?")
    replacement = progress()
    overrides = composition["ServiceSet"](instances={progress: replacement})
    assert progress not in composition["default_services"](overrides).instances


def test_fresh_historical_patches_reach_running_services(monkeypatch):
    from heinzel.kernel import _progress, _prompter
    from heinzel.services.core import _progress as progress_service
    from heinzel.services.core import _prompter as prompt_service

    assert _progress is progress_service
    assert _prompter is prompt_service
    observed = []
    monkeypatch.setattr(_progress, "_drop", lambda kind, data: observed.append((kind, data)))
    progress_service.Progress().emitter()("example", {"number": 2})
    assert observed == [("example", {"number": 2})]

    def observed_prompt(question, default):
        raise LookupError(question)

    monkeypatch.setattr(_prompter, "_prompt", observed_prompt)
    with pytest.raises(LookupError, match="Visible question"):
        prompt_service.Prompter().text("Visible question")


def test_fresh_service_set_construction_uses_the_resident_published_type(monkeypatch):
    from dataclasses import dataclass, field
    from types import ModuleType

    @dataclass
    class ResidentServiceSet:
        instances: dict = field(default_factory=dict)
        factories: dict = field(default_factory=dict)

    resident = ModuleType("heinzel.kernel._compose")
    resident.ServiceSet = ResidentServiceSet
    monkeypatch.setitem(sys.modules, resident.__name__, resident)
    fresh = runpy.run_path(str(ROOT / "services/core/_composition.py"))
    assert fresh["ServiceSet"] is ResidentServiceSet
    supplied = object()
    result = fresh["build_service_set"](ResidentServiceSet(), eager={str: lambda: supplied}, lazy={})
    assert type(result) is ResidentServiceSet
    assert result.instances[str] is supplied
