"""The `ai-models` interface keeps its published path, identities and patch seams after moving to spec and services."""

import importlib.util
import pickle
import sys
from types import ModuleType

import pytest

import heinzel.kernel
from heinzel.kernel.ai import _ai_models as published
from heinzel.services.ai import _models as runtime
from heinzel.spec import _ai_model_types as types

pytestmark = pytest.mark.unit

MOVED_CLASSES = (
    "AiModelOptions",
    "AiModels",
    "AiModelsSource",
    "ModelOffer",
    "ModelUnavailableError",
    "PluginModelError",
    "_Listing",
)


class Adapter:
    def __init__(self, ids):
        self.ids = ids
        self.calls = 0

    def models(self):
        self.calls += 1
        return [{"id": model_id} for model_id in self.ids]

    def model(self, model_id):
        raise NotImplementedError


def _source(adapter):
    return published.AiModelsSource(
        name="acme", module="acme", distribution="heinzel-acme", version="1", adapter=adapter
    )


def test_every_published_name_is_the_moved_object():
    for name in (*published._DECLARED, *published._SERVED):
        home = types if name in vars(types) else runtime
        assert getattr(published, name) is vars(home)[name], name
    for name in ("AiModels", "AiModelsSource", "ModelOffer", "ModelUnavailableError", "PluginModelChoice"):
        if hasattr(heinzel.kernel, name):
            assert getattr(heinzel.kernel, name) is getattr(published, name)
    assert published.logger.name == "heinzel.kernel.ai._ai_models"
    assert issubclass(published.ModelUnavailableError, heinzel.kernel.HeinzelError)


@pytest.mark.parametrize("name", [*MOVED_CLASSES, "PluginModelChoice"])
def test_moved_classes_keep_their_published_module_and_pickle_path(name):
    cls = getattr(published, name)
    assert (cls.__module__, cls.__qualname__) == ("heinzel.kernel.ai._ai_models", name)
    # Protocol 0's GLOBAL names the published type and contains no executable payload.
    reference = f"cheinzel.kernel.ai._ai_models\n{name}\np0\n.".encode()
    assert pickle.dumps(cls, protocol=0) == reference
    assert pickle.loads(reference) is cls  # noqa: S301 - fixed class reference in test


def test_offers_and_errors_round_trip_through_pickle():
    offer = published.ModelOffer(id="team/llama3.1:8b", level="low")
    assert pickle.loads(pickle.dumps(offer)) == offer  # noqa: S301 - own object
    error = pickle.loads(pickle.dumps(published.PluginModelError("failed")))  # noqa: S301 - own object
    assert type(error) is published.PluginModelError
    assert str(error) == "failed"


def test_patched_listing_globals_reach_the_service(monkeypatch):
    monkeypatch.setattr(published, "_listings", {})
    assert runtime._listings is published._listings
    adapter = Adapter(["a", "b"])
    monkeypatch.setattr(published, "LIST_TTL", 0.0)
    assert runtime.LIST_TTL == 0.0
    published.list_offers(_source(adapter))
    published.list_offers(_source(adapter))
    assert adapter.calls == 2
    monkeypatch.setattr(published, "LIST_TTL", 60.0)
    published.list_offers(_source(adapter))
    published.list_offers(_source(adapter))
    assert adapter.calls == 2
    monkeypatch.undo()
    assert runtime.LIST_TTL is types.LIST_TTL
    assert runtime._listings is published._listings


def test_a_patched_helper_reaches_the_code_that_calls_it(monkeypatch):
    monkeypatch.setattr(published, "_listings", {})
    monkeypatch.setattr(published, "_validated", lambda found: ([published.ModelOffer(id="patched")], "note"))
    assert published.list_offers(_source(Adapter(["a"]))) == ([published.ModelOffer(id="patched")], "note")


def _execute_published_path():
    spec = importlib.util.spec_from_file_location(published.__name__, published.__file__)
    assert spec is not None
    assert spec.loader is not None
    fresh = importlib.util.module_from_spec(spec)
    sys.modules[published.__name__] = fresh
    spec.loader.exec_module(fresh)
    return fresh


def test_a_resident_052_module_serves_the_fresh_published_path(monkeypatch):
    # A 0.9.52 or 0.9.53 process holds every name at the old path; after a swap the new file reuses them.
    resident = ModuleType("heinzel.kernel._ai_models")
    for name in (*published._DECLARED, *published._SERVED, "PluginModelChoice"):
        setattr(resident, name, object())
    resident.MODEL_ID_PATTERN = published.MODEL_ID_PATTERN  # the fresh settings class is built from it
    monkeypatch.setitem(sys.modules, resident.__name__, resident)
    monkeypatch.setitem(sys.modules, published.__name__, published)
    fresh = _execute_published_path()
    for name in (*published._DECLARED, *published._SERVED, "PluginModelChoice"):
        assert getattr(fresh, name) is getattr(resident, name), name
    fresh.LIST_TTL = 9.0
    assert resident.LIST_TTL == 9.0
    assert runtime.LIST_TTL is types.LIST_TTL


def test_an_incomplete_resident_module_uses_the_whole_new_contract(monkeypatch):
    resident = ModuleType("heinzel.kernel._ai_models")
    resident.ModelOffer = object()
    monkeypatch.setitem(sys.modules, resident.__name__, resident)
    monkeypatch.setitem(sys.modules, published.__name__, published)
    fresh = _execute_published_path()
    assert fresh.ModelOffer is types.ModelOffer
    assert fresh.list_offers is runtime.list_offers


def test_the_plugin_model_choice_is_the_spec_class_and_keeps_project_isolation():
    assert published.PluginModelChoice is types.PluginModelChoice
    assert published._export("PluginModelChoice") is types.PluginModelChoice
    assert published._leaves() == {"types": types, "runtime": runtime}
    assert published.PluginModelChoice.ignored_in_project == frozenset({"plugin_model", "plugin_effort"})
    assert published.PluginModelChoice(plugin_model="acme/large").plugin_model == "acme/large"
