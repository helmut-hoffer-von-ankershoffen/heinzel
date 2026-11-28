"""Local web contracts preserve resident values and the historical import ABI."""

import ast
import importlib.util
import sys
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from heinzel.kernel import _local_web as legacy
from heinzel.services.core import _local_web as service

pytestmark = pytest.mark.unit


def test_paths_share_classes_and_historical_star_names() -> None:
    assert legacy is service
    assert service.LocalWebRuntime.__module__ == "heinzel.kernel._local_web"
    assert service.PersistentWeb.__module__ == "heinzel.kernel._local_web"
    assert service.OwnedWebFacts.__module__ == "heinzel.kernel._local_web"
    assert {name for name in vars(service) if not name.startswith("_")} == {
        "Callable",
        "LocalWebRuntime",
        "OwnedWebFacts",
        "PersistentWeb",
        "RLock",
        "dataclass",
        "field",
    }


def test_replacement_retains_lock_and_callback_observes_committed_policy() -> None:
    snapshots = []
    runtime = service.LocalWebRuntime(
        loaded_origins=frozenset({"https://one.example"}),
        _on_origins_removed=lambda removed: snapshots.append((removed, runtime.loaded_origins)),
    )
    lock = runtime._origin_lock
    replacement = frozenset({"https://two.example"})
    runtime.apply_origins(replacement)
    assert runtime._origin_lock is lock
    assert snapshots == [(frozenset({"https://one.example"}), replacement)]
    registrations = []
    assert not runtime.register_if_origin_allowed("https://one.example", lambda: registrations.append("old"))
    assert runtime.register_if_origin_allowed("https://two.example", lambda: registrations.append("new"))
    assert registrations == ["new"]
    with pytest.raises(FrozenInstanceError):
        runtime.loaded_origins = frozenset()


def test_callback_failure_keeps_replacement_and_allows_registration() -> None:
    def fail(removed: frozenset[str]) -> None:
        raise ValueError(removed)

    runtime = service.LocalWebRuntime(
        loaded_origins=frozenset({"https://one.example"}),
        _on_origins_removed=fail,
    )
    replacement = frozenset({"https://two.example"})
    with pytest.raises(ValueError, match="frozenset"):
        runtime.apply_origins(replacement)
    assert runtime.loaded_origins == replacement
    assert runtime.register_if_origin_allowed("https://two.example", lambda: None)


def test_resident_module_keeps_actual_instances(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = legacy.LocalWebRuntime(port=43210)
    lock = runtime._origin_lock
    opened = []
    persistent = legacy.PersistentWeb(open_local=lambda: opened.append("opened"))
    spec = importlib.util.spec_from_file_location("_local_web_handover_fixture", service.__file__)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    adopted = sys.modules[spec.name]
    assert adopted is legacy
    assert type(runtime) is adopted.LocalWebRuntime
    assert type(persistent) is adopted.PersistentWeb
    assert runtime.port == 43210
    assert runtime._origin_lock is lock
    persistent.open_local()
    assert opened == ["opened"]
    assert persistent.retire_strays() == ([], [])


@pytest.mark.parametrize(
    "origins",
    [
        frozenset({value})
        for value in (
            "http://host.example",
            "https://*.example",
            "https://user:secret@host.example",
            "https://host.example/path",
            "https://host.example?q=1",
            "https://host.example#part",
            "https://host.example\\bad",
            "https://host.example\n",
            "https://host.example\x7f",
            "https://host%2eexample",
            "https://host.example:0",
            "https://host.example:65536",
            "https://-bad.example",
            "https://bad..example",
            "https://.",
            "null",
            "https://" + "a" * 64 + ".example",
            "https://" + "a." * 254,
        )
    ]
    + [frozenset(f"https://host{i}.example" for i in range(17))],
)
def test_invalid_policy_preserves_state_and_callback(origins):
    from pydantic import ValidationError

    from heinzel.kernel._settings import Settings

    removed = []
    initial = frozenset({"https://old.example"})
    runtime = service.LocalWebRuntime(loaded_origins=initial, _on_origins_removed=removed.append)
    lock = runtime._origin_lock
    with pytest.raises(ValidationError):
        Settings.model_validate({"ui_allowed_origins": origins})
    with pytest.raises(ValidationError):
        runtime.apply_origins(origins)
    assert runtime.loaded_origins is initial
    assert runtime._origin_lock is lock
    assert removed == []
    assert runtime.register_if_origin_allowed("https://old.example", lambda: None)


def test_origin_policy_boundaries_match_settings():
    from heinzel.kernel._settings import Settings

    origins = frozenset({"https://[::1]:65535", "https://Example.COM:443/"}) | frozenset(
        f"https://host{i}.example:1" for i in range(14)
    )
    runtime = service.LocalWebRuntime()
    runtime.apply_origins(origins)
    assert runtime.loaded_origins == Settings.model_validate({"ui_allowed_origins": origins}).ui_allowed_origins
    assert {"https://example.com"} <= set(runtime.loaded_origins)  # normalized: lower case, default port dropped
    runtime.apply_origins(frozenset())
    assert runtime.loaded_origins == frozenset()


def test_service_origin_policy_has_no_upward_or_dynamic_imports():
    root = Path(service.__file__).parent
    for name in ("_local_web.py", "_origins.py"):
        tree = ast.parse((root / name).read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                assert node.level == 0
                assert not (node.module or "").startswith(("heinzel.kernel", "heinzel.heads", "heinzel.modules"))
            elif isinstance(node, ast.Import):
                assert all(
                    not alias.name.startswith(("heinzel.kernel", "heinzel.heads", "heinzel.modules", "importlib"))
                    for alias in node.names
                )
            elif isinstance(node, ast.Call):
                assert not (isinstance(node.func, ast.Name) and node.func.id == "__import__")
                assert not (isinstance(node.func, ast.Attribute) and node.func.attr == "import_module")
