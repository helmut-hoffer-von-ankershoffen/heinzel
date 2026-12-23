"""Receipt and pin parsing keeps its published path, identities and patch seams after moving to services (K2a)."""

import importlib.util
import pickle
import sys
from types import ModuleType

import pytest

import heinzel.kernel
from heinzel.kernel import _credentials
from heinzel.kernel.install import _installation as published
from heinzel.services.core import _environment
from heinzel.services.install import _receipt_pins as leaf

pytestmark = pytest.mark.unit

MOVED_CLASSES = ("CorePin", "IndexPluginPin")
HISTORICAL = {
    "_COMMIT": "COMMIT",
    "_CONSTRAINT_ERROR": "CONSTRAINT_ERROR",
    "_RECEIPT_ERROR": "RECEIPT_ERROR",
    "_RETAG_ERROR": "RETAG_ERROR",
    "_UNPIN_ERROR": "UNPIN_ERROR",
    "_constraint_policy": "constraint_policy",
    "_constraints_from_receipt": "constraints_from_receipt",
    "_core_by_tag": "core_by_tag",
    "_core_requirement": "core_requirement",
    "_remove_transient_constraint": "remove_transient_constraint",
    "_requirements_from": "requirements_from",
    "_unpinned_index_requirement": "unpinned_index_requirement",
    "_without_added_options": "without_added_options",
    "CORE_DISTRIBUTION": "CORE_DISTRIBUTION",
    "EDGE_WHEEL_PREFIX": "EDGE_WHEEL_PREFIX",
    "CorePin": "CorePin",
    "IndexPluginPin": "IndexPluginPin",
    "pin_from_receipt": "pin_from_receipt",
    "requirement_from_receipt": "requirement_from_receipt",
}


def test_every_historical_name_is_the_moved_object():
    for name, moved in HISTORICAL.items():
        assert getattr(published, name) is getattr(leaf, moved), name
    for name in ("CORE_DISTRIBUTION", "EDGE_WHEEL_PREFIX", "CorePin", "IndexPluginPin", "requirement_from_receipt"):
        assert getattr(heinzel.kernel, name) is getattr(leaf, name), name
    assert published.ToolConstraintPolicy is leaf.ToolConstraintPolicy
    assert heinzel.kernel.subprocess_environment is _credentials.subprocess_environment
    assert _credentials.subprocess_environment is _environment.subprocess_environment
    assert _credentials.ENVIRONMENT_PREFIX == _environment.ENVIRONMENT_PREFIX == "HZ_CREDENTIAL_"


@pytest.mark.parametrize("name", MOVED_CLASSES)
def test_moved_classes_keep_their_published_module_and_pickle_path(name):
    cls = getattr(published, name)
    assert (cls.__module__, cls.__qualname__) == ("heinzel.kernel.install._installation", name)
    reference = f"cheinzel.kernel.install._installation\n{name}\np0\n.".encode()
    assert pickle.dumps(cls, protocol=0) == reference
    assert pickle.loads(reference) is cls  # noqa: S301 - fixed class reference in test


def test_pins_round_trip_through_pickle():
    pin = published.pin_from_receipt({"name": "heinzel", "git": "https://example.org/heinzel?rev=v0.9.0"})
    assert (pin.kind, pin.version) == ("release", "0.9.0")
    assert pickle.loads(pickle.dumps(pin)) == pin  # noqa: S301 - own object
    observed = published.IndexPluginPin("example", "1.0.0", "g")
    assert pickle.loads(pickle.dumps(observed)) == observed  # noqa: S301 - own object


def test_a_patched_distribution_name_reaches_the_moved_core_binding(monkeypatch):
    with pytest.raises(published.HeinzelError, match="must install the heinzel distribution"):
        published.Installation.core_requirement("fixture-owned==1.0")
    monkeypatch.setattr(published, "CORE_DISTRIBUTION", "fixture-owned")
    assert leaf.CORE_DISTRIBUTION == "fixture-owned"
    assert published.Installation.core_requirement("fixture-owned==1.0") == "fixture-owned==1.0"
    monkeypatch.undo()
    assert leaf.CORE_DISTRIBUTION == "heinzel"


def test_a_patched_private_helper_reaches_the_moved_caller(monkeypatch):
    seen = []

    def constraints(data):
        seen.append(data)
        return []

    monkeypatch.setattr(published, "_constraints_from_receipt", constraints)
    policy = published._constraint_policy({"tool": {"constraints": []}})
    assert policy == published.ToolConstraintPolicy(present=True, entries=())
    assert seen == [{"tool": {"constraints": []}}]
    monkeypatch.undo()
    assert leaf.constraints_from_receipt is published._constraints_from_receipt


def test_a_deleted_patch_point_is_restored_in_the_leaf(monkeypatch):
    monkeypatch.delattr(published, "_UNPIN_ERROR")
    assert not hasattr(leaf, "UNPIN_ERROR")
    monkeypatch.undo()
    assert leaf.UNPIN_ERROR is published._UNPIN_ERROR


def test_a_moved_environment_still_drops_credentials(monkeypatch):
    monkeypatch.setenv("HZ_CREDENTIAL_EXAMPLE_TOKEN", "secret")
    assert "HZ_CREDENTIAL_EXAMPLE_TOKEN" not in published.subprocess_environment()
    assert _credentials.subprocess_environment({"PATH": "/bin", "HZ_CREDENTIAL_X": "s"}) == {"PATH": "/bin"}


def _execute_leaf() -> ModuleType:
    spec = importlib.util.spec_from_file_location(leaf.__name__, leaf.__file__)
    assert spec is not None
    assert spec.loader is not None
    fresh = importlib.util.module_from_spec(spec)
    sys.modules[leaf.__name__] = fresh
    spec.loader.exec_module(fresh)
    return fresh


def test_a_fresh_leaf_reuses_the_classes_a_resident_installer_holds(monkeypatch):
    # A 0.9.57 process holds CorePin at the kernel path; after a swap a fresh leaf must not define a second one.
    resident = ModuleType("heinzel.kernel.install._installation")
    resident.CorePin = type("CorePin", (), {})
    resident.IndexPluginPin = type("IndexPluginPin", (), {})
    monkeypatch.setitem(sys.modules, resident.__name__, resident)
    monkeypatch.setitem(sys.modules, leaf.__name__, leaf)
    fresh = _execute_leaf()
    assert fresh.CorePin is resident.CorePin
    assert fresh.IndexPluginPin is resident.IndexPluginPin
