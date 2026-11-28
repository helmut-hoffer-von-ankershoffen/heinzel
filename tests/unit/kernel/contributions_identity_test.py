"""The contribution shapes and lets moved to spec keep their published identity, pickles and patch points (ADR 0056)."""

import gzip
import importlib.util
import pickle
import re
import sys
from pathlib import Path
from types import ModuleType

import pytest
from pydantic import ValidationError

from heinzel.kernel.look import _contributions as facade
from heinzel.spec import _contribution_items as items
from heinzel.spec import _contributions as shapes
from heinzel.spec import _look_lets as lets

pytestmark = pytest.mark.unit

MANIFEST = Path(__file__).resolve().parents[2] / "fixtures/published_resident/0.9.57.txt.gz"
LEAVES = (shapes, items, lets)


def _published_classes() -> list[str]:
    """The classes 0.9.57 defined in the published module, from its resident manifest."""
    for line in gzip.decompress(MANIFEST.read_bytes()).decode().splitlines():
        kind, module, *names = line.split(" ")
        if kind == "define" and module == facade.__name__:
            return sorted(names)
    raise AssertionError


@pytest.mark.parametrize("name", _published_classes())
def test_a_published_class_keeps_its_path_and_pickles_to_one_object(name: str) -> None:
    held = getattr(facade, name)
    assert held.__module__ == facade.__name__
    assert held.__qualname__ == name
    assert any(vars(leaf).get(name) is held for leaf in LEAVES)
    assert pickle.loads(pickle.dumps(held)) is held  # noqa: S301 - generated in this test


@pytest.mark.parametrize("name", ["link_problem", "refresh_problem", "_https_problem", "_zone", "_badge", "_source"])
def test_a_moved_function_keeps_its_published_path(name: str) -> None:
    function = getattr(facade, name)
    assert function.__module__ == facade.__name__
    assert pickle.loads(pickle.dumps(function)) is function  # noqa: S301 - generated in this test


def _fresh(leaf: ModuleType) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"contribution_handover_{leaf.__name__}", leaf.__file__)
    assert spec is not None
    assert spec.loader is not None
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


@pytest.mark.parametrize("flat", [False, True], ids=["nested", "pre-0.9.54"])
@pytest.mark.parametrize("leaf", LEAVES, ids=lambda leaf: leaf.__name__)
def test_a_leaf_loaded_after_a_swap_reuses_every_resident_class(
    leaf: ModuleType, flat: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A process holding the published module (or the flat one through 0.9.53) keeps one class per name."""
    if flat:
        monkeypatch.delitem(sys.modules, facade.__name__)
        monkeypatch.setitem(sys.modules, "heinzel.kernel._contributions", facade)
    loaded = _fresh(leaf)
    moved = [
        name for name, value in vars(leaf).items() if isinstance(value, type) and value.__module__ == facade.__name__
    ]
    assert moved
    assert {name: getattr(loaded, name) is getattr(facade, name) for name in moved} == dict.fromkeys(moved, True)


def test_patching_the_published_path_reaches_the_moved_checks(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="must match"):
        facade.StatusLet(name="Odd_Name", source="read", view=str)
    monkeypatch.setattr(facade, "NAME_PATTERN", re.compile(r"^.+$"))
    assert facade.StatusLet(name="Odd_Name", source="Odd", view=str).name == "Odd_Name"

    assert facade.link_problem("https://example.org/") is None
    monkeypatch.setattr(facade, "host_of", lambda _host: None)
    assert facade.link_problem("https://example.org/") is not None

    monkeypatch.setattr(facade, "available_timezones", lambda: {"Example/Zone"})
    assert facade.LiveClock(zone="Example/Zone").zone == "Example/Zone"
    with pytest.raises(ValidationError):
        facade.LiveClock(zone="Europe/Berlin")


def test_undoing_a_patch_restores_the_moved_checks() -> None:
    assert vars(lets)["NAME_PATTERN"] is facade.NAME_PATTERN
    assert vars(shapes)["host_of"] is facade.host_of
    assert vars(shapes)["available_timezones"] is facade.available_timezones
    with pytest.raises(ValueError, match="must match"):
        facade.StatusLet(name="Odd_Name", source="read", view=str)
