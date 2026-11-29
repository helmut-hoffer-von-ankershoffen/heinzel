"""Capabilities, capability read schemas and feature flags keep their published paths after the K3b move to spec."""

import pickle
import runpy
import sys
from types import MappingProxyType, SimpleNamespace

import pytest

import heinzel
import heinzel.kernel
from heinzel.kernel import _calendar_sources as calendar_facade
from heinzel.kernel.ai import _capabilities as facade
from heinzel.kernel.ai import _capability_schema as schema_facade
from heinzel.kernel.ai import _features as features_facade
from heinzel.spec import _calendar_sources as calendar_spec
from heinzel.spec import _capability_reads as reads
from heinzel.spec import _capability_types as types
from heinzel.spec import _feature_flags as flags

pytestmark = pytest.mark.unit

CLASSES = (
    (facade, types, ("Capability", "Requirement")),
    (calendar_facade, calendar_spec, ("CalendarSource", "CalendarSources")),
)


@pytest.mark.parametrize(("published", "home", "names"), CLASSES)
def test_moved_classes_keep_their_published_module_and_pickle_path(published, home, names):
    for name in names:
        cls = getattr(home, name)
        assert getattr(published, name) is cls
        assert getattr(heinzel.kernel, name) is cls
        assert (cls.__module__, cls.__qualname__) == (published.__name__, name)
        reference = f"c{published.__name__}\n{name}\np0\n.".encode()
        assert pickle.dumps(cls, protocol=0) == reference
        assert pickle.loads(reference) is cls  # noqa: S301 - fixed class reference in test


def test_old_import_paths_resolve_to_the_same_objects():
    assert facade.CAPABILITIES is types.CAPABILITIES
    for name in ("MODES", "NO_ADAPTER", "capability_of", "declared_unsupported", "parse_requirements"):
        assert getattr(facade, name) is getattr(types, name)
    assert schema_facade.capability_read_schema is reads.capability_read_schema is heinzel.capability_read_schema
    assert schema_facade.CAPABILITIES is types.CAPABILITIES
    for name in ("FEATURES", "RETIRED_FEATURES", "feature_catalog", "feature_enabled", "unknown_features"):
        assert getattr(features_facade, name) is getattr(flags, name)
    assert heinzel.kernel.feature_enabled is flags.feature_enabled
    for function in (facade.parse_requirements, facade.capability_of, facade.declared_unsupported):
        assert function.__module__ == facade.__name__
    for function in (flags.feature_catalog, flags.feature_enabled, flags.unknown_features):
        assert function.__module__ == features_facade.__name__
    assert reads.capability_read_schema.__module__ == schema_facade.__name__


def test_objects_built_from_moved_classes_round_trip_through_pickle():
    requirement = facade.Requirement.parse("documents:read,write")
    assert pickle.loads(pickle.dumps(requirement)) == requirement  # noqa: S301 - own object
    source = calendar_facade.CalendarSource(id="primary", title="Work", primary=True)
    assert pickle.loads(pickle.dumps(source)) == source  # noqa: S301 - own object


def test_a_patched_capability_table_on_the_published_path_reaches_the_moved_code(monkeypatch):
    only = types.Capability(name="only", protocol=object, summary="Only.", methods=MappingProxyType({"look": "read"}))
    monkeypatch.setattr(facade, "CAPABILITIES", MappingProxyType({"only": only}))
    assert facade.parse_requirements(["only:read"]) == (facade.Requirement("only", frozenset({"read"})),)
    with pytest.raises(ValueError, match="unknown capability 'tracker'"):
        facade.Requirement.parse("tracker:read")
    assert facade.capability_of(object) is only


def test_patched_schema_limits_and_flags_on_the_published_paths_apply(monkeypatch):
    schema, _digest = schema_facade.capability_read_schema("tracker", "issues_updated")
    assert schema["type"] == "object"
    monkeypatch.setattr(schema_facade, "_MAX_SCHEMA_BYTES", 1)
    with pytest.raises(heinzel.HeinzelError, match="schema is unavailable"):
        schema_facade.capability_read_schema("tracker", "issues_updated")
    monkeypatch.setattr(features_facade, "FEATURES", {"preview": "A preview."})
    monkeypatch.setattr(features_facade, "RETIRED_FEATURES", frozenset({"old"}))
    settings = SimpleNamespace(features=frozenset({"preview", "old", "typo"}))
    assert features_facade.feature_catalog() == {"preview": "A preview."}
    assert features_facade.feature_enabled(settings, "preview")
    assert features_facade.unknown_features(settings) == ["typo"]
    with pytest.raises(KeyError):
        features_facade.feature_enabled(settings, "native_audio")


@pytest.mark.parametrize("path", ["heinzel.kernel.ai._capabilities"])
def test_a_resident_generation_keeps_its_capability_classes(monkeypatch, path):
    monkeypatch.delitem(sys.modules, facade.__name__)
    generation = runpy.run_path(types.__file__)  # an independent generation, as an older wheel would have built it
    held = {name: generation[name] for name in ("Capability", "Requirement")}
    assert held["Capability"] is not types.Capability
    monkeypatch.setitem(sys.modules, path, SimpleNamespace(**held))
    fresh = runpy.run_path(types.__file__)
    assert fresh["Capability"] is held["Capability"]
    assert fresh["Requirement"] is held["Requirement"]


def test_a_resident_calendar_source_generation_is_kept(monkeypatch):
    held = SimpleNamespace(CalendarSource=type("CalendarSource", (), {}))
    monkeypatch.setitem(sys.modules, calendar_facade.__name__, held)
    fresh = runpy.run_path(calendar_spec.__file__)
    assert fresh["CalendarSource"] is held.CalendarSource
    assert fresh["CalendarSources"] is not held.CalendarSource


def test_a_fresh_registration_names_the_protocols_a_swap_left_the_process(monkeypatch):
    assert types.registered_capabilities() is types.CAPABILITIES
    tracker = type("Tracker", (), {})
    protocols = sys.modules["heinzel.kernel._protocols"]
    monkeypatch.setitem(sys.modules, protocols.__name__, SimpleNamespace(**{**vars(protocols), "Tracker": tracker}))
    registered = runpy.run_path(facade.__file__)["CAPABILITIES"]
    assert registered is not types.CAPABILITIES
    assert registered["tracker"].protocol is tracker
    assert registered["documents"].protocol is types.CAPABILITIES["documents"].protocol


def test_a_swap_that_left_an_older_tracker_registers_it_without_the_fields_it_lacks(monkeypatch):
    class Tracker:
        def create(self, project: str, title: str, body: str, reporter: str, labels: list[str]) -> object: ...

    protocols = sys.modules["heinzel.kernel._protocols"]
    monkeypatch.setitem(sys.modules, protocols.__name__, SimpleNamespace(**{**vars(protocols), "Tracker": Tracker}))
    registered = runpy.run_path(facade.__file__)["CAPABILITIES"]
    assert registered["tracker"].grown == {}
    assert types.CAPABILITIES["tracker"].grown == {"create": frozenset({"fields"})}
