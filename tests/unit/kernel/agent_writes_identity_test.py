"""The agent write policy keeps its published path, identities and patch seams after moving to spec and services."""

import importlib.util
import pickle
import sys
from contextvars import ContextVar
from types import ModuleType

import pytest

import heinzel.kernel
from heinzel.kernel.ai import _agent_writes as published
from heinzel.services.ai import _callers as runtime
from heinzel.spec import _agent_write_policy as policy

pytestmark = pytest.mark.unit

MOVED_CLASSES = ("AgentWriteLog", "Budget", "ByArguments", "Caller", "WriteBudget")


def test_every_published_name_is_the_moved_object():
    for name in published.__all__:
        for home in (policy, runtime):
            if name in vars(home):
                assert getattr(published, name) is vars(home)[name], name
    for name in ("AgentWriteLog", "ByArguments", "Caller", "WriteBudget", "agent_writes", "calling", "audit_write"):
        assert getattr(heinzel.kernel, name) is getattr(published, name)
    assert published._caller is runtime.caller_variable
    assert published._STRICTNESS is policy.STRICTNESS


@pytest.mark.parametrize("name", MOVED_CLASSES)
def test_moved_classes_keep_their_published_module_and_pickle_path(name):
    cls = getattr(published, name)
    assert (cls.__module__, cls.__qualname__) == ("heinzel.kernel.ai._agent_writes", name)
    # Protocol 0's GLOBAL names the published type and contains no executable payload.
    reference = f"cheinzel.kernel.ai._agent_writes\n{name}\np0\n.".encode()
    assert pickle.dumps(cls, protocol=0) == reference
    assert pickle.loads(reference) is cls  # noqa: S301 - fixed class reference in test


def test_instances_round_trip_through_pickle():
    caller = published.Caller("heinzel", "s1", session="s1", attended=True)
    assert pickle.loads(pickle.dumps(caller)) == caller  # noqa: S301 - own object
    assert pickle.loads(pickle.dumps(published.ATTENDED)) == published.ATTENDED  # noqa: S301 - own object


def test_a_patched_budget_reaches_the_write_budget(monkeypatch):
    monkeypatch.setattr(published, "UNATTENDED", published.Budget(minute=1, day=1))
    assert published.Budget(minute=1, day=1) == runtime.UNATTENDED
    budget = published.WriteBudget(clock=lambda: 0.0)
    caller = published.Caller("token", "k1")
    budget.take(caller)
    with pytest.raises(published.HeinzelError, match="1 a minute"):
        budget.take(caller)
    monkeypatch.undo()
    assert runtime.UNATTENDED is policy.UNATTENDED


def test_a_patched_caller_variable_reaches_the_runtime(monkeypatch):
    replacement: ContextVar[published.Caller | None] = ContextVar("hz_caller_test", default=None)
    monkeypatch.setattr(published, "_caller", replacement)
    with published.calling(published.Caller("daemon", "daemon")):
        assert replacement.get() == published.Caller("daemon", "daemon")
        assert runtime.caller_variable.get() is replacement.get()
    monkeypatch.undo()
    assert runtime.caller_variable is published._caller


def test_patched_policy_globals_reach_the_declarations(monkeypatch):
    monkeypatch.setattr(published, "HUMAN_AUTHENTICATIONS", frozenset({"example"}))
    assert published.person_caller("example") == published.Caller("person", "example", attended=True)
    assert published.person_caller("cli") is None
    seen = []
    monkeypatch.setattr(published, "target_of", lambda arguments: seen.append(arguments) or "patched")
    monkeypatch.setattr(published, "log_event", lambda *args, **fields: seen.append(fields["target"]))
    published.audit_write(None, "m", "o", {"id": "x"}, policy="direct", outcome="ran")
    assert seen == [{"id": "x"}, "patched"]


def test_a_deleted_patch_point_is_restored_in_every_leaf(monkeypatch):
    monkeypatch.delattr(published, "ATTENDED")
    assert not hasattr(runtime, "ATTENDED")
    monkeypatch.undo()
    assert runtime.ATTENDED is published.ATTENDED is policy.ATTENDED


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
    resident = ModuleType("heinzel.kernel._agent_writes")
    for name in published._EXPORTS:
        setattr(resident, name, object())
    monkeypatch.setitem(sys.modules, resident.__name__, resident)
    monkeypatch.setitem(sys.modules, published.__name__, published)
    fresh = _execute_published_path()
    for name in published._EXPORTS:
        assert getattr(fresh, name) is getattr(resident, name), name
    marker = object()
    fresh.ATTENDED = marker
    assert resident.ATTENDED is marker
    assert runtime.ATTENDED is policy.ATTENDED


def test_an_incomplete_resident_module_uses_the_whole_new_contract(monkeypatch):
    resident = ModuleType("heinzel.kernel._agent_writes")
    resident.Caller = object()
    monkeypatch.setitem(sys.modules, resident.__name__, resident)
    monkeypatch.setitem(sys.modules, published.__name__, published)
    fresh = _execute_published_path()
    assert fresh.Caller is policy.Caller
    assert fresh._caller is runtime.caller_variable


def test_the_leaf_selection_stays_reachable_at_the_published_path():
    assert published._leaves() == {"policy": policy, "runtime": runtime}
    assert published._export("Caller") is policy.Caller
    assert published._export("_caller") is runtime.caller_variable
