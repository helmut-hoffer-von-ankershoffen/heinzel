"""Playbook lets, the setup service and the AI facades keep their published paths after the K3c move."""

import pickle
import re
import runpy
import sys
from types import MappingProxyType, ModuleType, SimpleNamespace

import pytest

import heinzel.kernel
from heinzel.kernel.ai import _ai as access_facade
from heinzel.kernel.ai import _playbooks as published
from heinzel.services.ai import _playbook_setup as setup
from heinzel.spec import _ai_access as access
from heinzel.spec import _capability_types as types
from heinzel.spec import _playbook_declarations as declarations
from heinzel.spec._published import PatchPointModule, keep_patch_points

pytestmark = pytest.mark.unit

MOVED = ((declarations, "DiscoveryHint"), (declarations, "PlaybookLet"), (setup, "PlaybookSetup"))


@pytest.mark.parametrize(("home", "name"), MOVED)
def test_moved_playbook_classes_keep_their_published_module_and_pickle_path(home, name):
    cls = getattr(home, name)
    assert getattr(published, name) is cls
    assert getattr(heinzel.kernel, name) is cls
    assert (cls.__module__, cls.__qualname__) == ("heinzel.kernel.ai._playbooks", name)
    reference = f"cheinzel.kernel.ai._playbooks\n{name}\np0\n.".encode()
    assert pickle.dumps(cls, protocol=0) == reference
    assert pickle.loads(reference) is cls  # noqa: S301 - fixed class reference in test


def test_a_built_playbook_is_made_of_the_published_classes():
    hint = published.DiscoveryHint(read="tracker.issues_updated", window="30d", match="(?i)weekly")
    playbook = published.PlaybookLet(
        name="team",
        summary="Team work.",
        assets=(published.AssetType(name="weekly-report", description="The report.", hints=(hint,)),),
        defaults={"capabilities.tracker": "github"},
    )
    assert type(playbook) is heinzel.kernel.PlaybookLet
    assert type(playbook.assets[0].hints[0]) is heinzel.kernel.DiscoveryHint
    assert isinstance(playbook, heinzel.kernel.Let)


def test_patched_names_on_the_published_path_reach_the_moved_playbook_code(monkeypatch):
    only = types.Capability(name="only", protocol=object, summary="Only.", methods=MappingProxyType({"look": "read"}))
    monkeypatch.setattr(published, "CAPABILITIES", MappingProxyType({"only": only}))
    assert declarations.CAPABILITIES["only"] is only
    with pytest.raises(ValueError, match="must name a capability's read method"):
        published.DiscoveryHint(read="tracker.issues_updated")
    assert published.DiscoveryHint(read="only.look").read == "only.look"
    monkeypatch.setattr(published, "SETTING", re.compile(r"^never$"))
    with pytest.raises(ValueError, match="isn't a setting key"):
        published.PlaybookLet(name="team", summary="Team work.", defaults={"team.mode": "x"})
    monkeypatch.undo()
    assert declarations.CAPABILITIES is types.CAPABILITIES
    assert declarations.SETTING is published.SETTING


def test_the_ai_facades_forward_patch_points_without_defining_code():
    for module in (published, access_facade, sys.modules["heinzel.kernel.ai._skills"]):
        assert type(module) is PatchPointModule
    original = access.math
    try:
        del access_facade.math
        assert not hasattr(access, "math")
    finally:
        access_facade.math = original
    assert access.math is original


def test_the_patch_point_module_forwards_only_listed_names():
    leaf = ModuleType("fixture_leaf")
    leaf.value = 1
    facade = ModuleType("fixture_facade")
    facade._PATCH_POINTS = {"value": ((leaf, "value"),)}
    sys.modules[facade.__name__] = facade
    try:
        keep_patch_points(facade.__name__)
        facade.value = 2
        facade.other = 3
        assert (leaf.value, hasattr(leaf, "other")) == (2, False)
        del facade.value
        assert not hasattr(leaf, "value")
    finally:
        del sys.modules[facade.__name__]


def test_a_resident_generation_keeps_its_playbook_classes(monkeypatch):
    monkeypatch.delitem(sys.modules, published.__name__)
    generation = runpy.run_path(
        declarations.__file__
    )  # an independent generation, as an older wheel would have built it
    assert generation["PlaybookLet"] is not declarations.PlaybookLet
    held = {name: generation[name] for name in ("DiscoveryHint", "PlaybookLet")}
    monkeypatch.setitem(sys.modules, "heinzel.kernel._playbooks", SimpleNamespace(**held))
    fresh = runpy.run_path(declarations.__file__)
    assert fresh["DiscoveryHint"] is held["DiscoveryHint"]
    assert fresh["PlaybookLet"] is held["PlaybookLet"]
