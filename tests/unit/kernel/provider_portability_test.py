"""Portable providers preserve historical identities and validation behavior."""

import builtins
import importlib
import importlib.util
import pickle
import sys
from types import ModuleType, SimpleNamespace
from typing import Any, get_type_hints

import pytest

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("published_prefix", ["provider_", "_"])
@pytest.mark.parametrize(
    "names", [("provider_one_line",), ("provider_bounded",), ("provider_one_line", "provider_bounded")]
)
def test_text_helpers_keep_resident_callables(monkeypatch, names, published_prefix):
    from heinzel.spec import _provider_text

    resident = ModuleType("heinzel.kernel._protocols")
    # Functions belong to the historical module, not the new leaf implementation.
    originals = {}
    for name in names:
        published = name.replace("provider_", published_prefix)
        exec(f"def {published}(value, what, limit): return value", resident.__dict__)  # noqa: S102
        originals[name] = getattr(resident, published)
    monkeypatch.setitem(sys.modules, resident.__name__, resident)
    spec = importlib.util.spec_from_file_location(_provider_text.__name__, _provider_text.__file__)
    updated = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(updated)
    for name, original in originals.items():
        assert getattr(updated, name) is original
        assert getattr(resident, original.__name__) is original
        assert original.__module__ == resident.__name__
        assert pickle.loads(pickle.dumps(original)) is original  # noqa: S301 - our own callable
    for name in {"provider_one_line", "provider_bounded"} - set(names):
        assert getattr(updated, name)(None, "Text", 3) is None


def test_text_helpers_resolve_category_once_per_scan(monkeypatch):
    from heinzel.spec import _provider_text

    calls = []

    def unicode_data():
        calls.append(True)
        return SimpleNamespace(category=lambda _: "Ll")

    monkeypatch.setattr(_provider_text, "_unicode_data", unicode_data)
    assert _provider_text.provider_one_line("x" * 10000, "Title", 10000) == "x" * 10000
    assert len(calls) == 1
    calls.clear()
    assert _provider_text.provider_one_line(None, "Title", 0) is None
    assert _provider_text.provider_one_line("", "Title", 0) == ""
    with pytest.raises(ValueError, match="must be one line"):
        _provider_text.provider_one_line("x\ny", "Title", 0)
    with pytest.raises(ValueError, match="more than 1 characters"):
        _provider_text.provider_bounded("x" * 10000, "Text", 1)
    assert not calls


def test_team_graph_preserves_identity_and_annotations():
    from heinzel.kernel import _protocols
    from heinzel.spec._team_graph import TeamGraph

    assert TeamGraph is _protocols.TeamGraph
    assert get_type_hints(TeamGraph.snapshot) == {"return": dict[str, Any]}
    assert pickle.loads(pickle.dumps(TeamGraph)) is TeamGraph  # noqa: S301 - our own class


def test_team_graph_keeps_resident_class(monkeypatch):
    from heinzel.kernel import _protocols
    from heinzel.spec import _team_graph

    resident = type("TeamGraph", (), {})
    monkeypatch.setattr(_protocols, "TeamGraph", resident)
    spec = importlib.util.spec_from_file_location(_team_graph.__name__, _team_graph.__file__)
    updated = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(updated)
    assert updated.TeamGraph is resident


@pytest.mark.parametrize("name", ["provider_one_line", "provider_bounded"])
def test_text_helpers_preserve_pickle_identity(name):
    from heinzel.kernel import _protocols
    from heinzel.spec import _provider_text

    helper = getattr(_provider_text, name)
    assert getattr(_protocols, name) is helper
    assert pickle.loads(pickle.dumps(helper)) is helper  # noqa: S301 - our own callable


def test_text_helpers_preserve_values_errors_and_patched_globals(monkeypatch):
    from heinzel.kernel import _protocols
    from heinzel.spec import _provider_text

    assert _provider_text.provider_one_line(None, "Title", 3) is None
    assert _provider_text.provider_one_line(" x ", "Title", 3) == "x"
    text = " x "
    assert _provider_text.provider_bounded(text, "Text", 3) is text
    with pytest.raises(ValueError, match=r"^Title has more than 2 characters$"):
        _provider_text.provider_one_line(text, "Title", 2)
    with pytest.raises(ValueError, match=r"^Text has more than 1,000 characters$"):
        _provider_text.provider_bounded("x" * 1001, "Text", 1000)
    monkeypatch.setattr(_protocols, "unicodedata", SimpleNamespace(category=lambda _: "Cc"))
    with pytest.raises(ValueError, match=r"^Title must be one line, without control characters$"):
        _provider_text.provider_one_line("x", "Title", 3)


def test_portable_providers_import_without_kernel(monkeypatch):
    import heinzel.spec

    original_import = builtins.__import__

    def without_kernel(name, *args, **kwargs):
        if name.startswith("heinzel.kernel"):
            raise AssertionError(name)
        return original_import(name, *args, **kwargs)

    monkeypatch.delitem(sys.modules, "heinzel.kernel._protocols")
    for name in ("_team_graph", "_provider_text"):
        original = importlib.import_module(f"heinzel.spec.{name}")
        monkeypatch.setattr(heinzel.spec, name, original)
        monkeypatch.delitem(sys.modules, f"heinzel.spec.{name}")
    monkeypatch.setattr(builtins, "__import__", without_kernel)
    graph = importlib.import_module("heinzel.spec._team_graph")
    text = importlib.import_module("heinzel.spec._provider_text")
    assert graph.TeamGraph._is_protocol
    assert text.provider_one_line(" x ", "Title", 3) == "x"
    assert text.provider_bounded(None, "Text", 3) is None
