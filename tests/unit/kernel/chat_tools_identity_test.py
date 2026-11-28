"""The chat tool policy keeps its published path, identities and patch seams after moving to spec and services (K3e).

`heinzel.kernel.session._chat_tools` re-exports the declarations of `heinzel.spec._chat_tool_contracts`, the write
budget and audit of `heinzel.services.session._chat_writes` and the policy of `heinzel.services.session._chat_policy`.
A 0.9.52 or 0.9.53 process loads it fresh after a wheel swap and must keep the classes it holds from
`heinzel.kernel._chat_tools`.
"""

import ast
import importlib.util
import pickle
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

import heinzel.kernel
import heinzel.services.session
from heinzel.kernel import _exposure
from heinzel.kernel.session import _chat_tools as published
from heinzel.services.session import _chat_policy as policy
from heinzel.services.session import _chat_writes as writes
from heinzel.spec import _chat_tool_contracts as contracts

pytestmark = pytest.mark.unit

MOVED_CLASSES = ("ChatTool", "ChatToolError", "FoundTool")
LEAVES = (contracts, writes, policy)


def test_every_published_name_is_the_leaf_object():
    for name, kind in published._EXPORTS.items():
        leaf = {"contracts": contracts, "writes": writes, "policy": policy}[kind]
        assert getattr(published, name) is vars(leaf)[name], name
    for name in ("ChatTool", "ChatToolError", "chat_tools", "agent_write", "note_write"):
        if hasattr(heinzel.kernel, name):
            assert getattr(heinzel.kernel, name) is getattr(published, name)
    assert published.Exposed is _exposure.Exposed
    assert writes.Exposed is policy.Exposed is _exposure.Exposed


@pytest.mark.parametrize("name", MOVED_CLASSES)
def test_moved_classes_keep_their_published_module_and_pickle_path(name):
    cls = getattr(published, name)
    assert (cls.__module__, cls.__qualname__) == ("heinzel.kernel.session._chat_tools", name)
    reference = f"cheinzel.kernel.session._chat_tools\n{name}\np0\n.".encode()
    assert pickle.dumps(cls, protocol=0) == reference
    assert pickle.loads(reference) is cls  # noqa: S301 - fixed class reference in test


def test_moved_functions_keep_the_published_module():
    for name in ("chat_tools", "found_tools", "direct_tools", "command_line", "write_budget", "agent_write"):
        assert getattr(published, name).__module__ == published.__name__, name
    assert published.log.name == published.__name__
    error = published.ChatToolError("refused")
    assert pickle.loads(pickle.dumps(error)).args == ("refused",)  # noqa: S301 - own object
    assert isinstance(error, published.HeinzelError)


def test_a_patched_policy_name_reaches_every_leaf_that_reads_it(monkeypatch):
    marker = object()
    monkeypatch.setattr(published, "write_policy", marker)
    assert writes.write_policy is policy.write_policy is marker
    monkeypatch.setattr(published, "RESULT_LIMIT", 3)
    assert policy.RESULT_LIMIT == contracts.RESULT_LIMIT == 3
    monkeypatch.undo()
    assert policy.write_policy is writes.write_policy is published.write_policy
    assert contracts.RESULT_LIMIT == 20000


def test_a_deleted_patch_point_is_restored_in_every_leaf(monkeypatch):
    monkeypatch.delattr(published, "audit_write")
    assert not hasattr(writes, "audit_write")
    monkeypatch.undo()
    assert writes.audit_write is published.audit_write


def test_the_kernel_exposure_is_read_on_the_published_path_at_call_time(monkeypatch):
    seen = []
    monkeypatch.setattr(published, "exposed", lambda kernel, head: seen.append(head) or [])
    monkeypatch.setattr(published, "input_schema", lambda item: {"patched": item})
    sessions = SimpleNamespace(require=lambda _session: None, heinzel_of=lambda _session: None)
    user = SimpleNamespace(local_read=lambda _authentication: _Null())

    class Kernel:
        def resolve(self, kind):
            return user if kind is published.CurrentUser else sessions

        def provides(self, _kind):
            return False

    assert published.chat_tools(Kernel(), "s1") == []
    assert seen == [published.HEAD]
    tool = published.ChatTool.__new__(published.ChatTool)
    object.__setattr__(tool, "item", "item")
    assert tool.schema() == {"patched": "item"}


class _Null:
    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False


def _execute_published_path():
    spec = importlib.util.spec_from_file_location(published.__name__, published.__file__)
    assert spec is not None
    assert spec.loader is not None
    fresh = importlib.util.module_from_spec(spec)
    sys.modules[published.__name__] = fresh
    spec.loader.exec_module(fresh)
    return fresh


def test_a_resident_052_module_serves_the_fresh_published_path(monkeypatch):
    # A 0.9.52 or 0.9.53 process holds every name at the flat path; after a swap the new file reuses them all.
    resident = ModuleType("heinzel.kernel._chat_tools")
    for name in published._EXPORTS:
        setattr(resident, name, object())
    resident.Exposed = object()
    monkeypatch.setitem(sys.modules, resident.__name__, resident)
    monkeypatch.setitem(sys.modules, published.__name__, published)
    fresh = _execute_published_path()
    for name in published._EXPORTS:
        assert getattr(fresh, name) is getattr(resident, name), name
    marker = object()
    fresh.ChatTool = marker
    assert resident.ChatTool is marker
    assert policy.ChatTool is published.ChatTool
    assert writes.Exposed is _exposure.Exposed


def test_an_incomplete_resident_module_uses_the_whole_new_contract(monkeypatch):
    resident = ModuleType("heinzel.kernel._chat_tools")
    resident.ChatTool = object()
    monkeypatch.setitem(sys.modules, resident.__name__, resident)
    monkeypatch.setitem(sys.modules, published.__name__, published)
    fresh = _execute_published_path()
    assert fresh.ChatTool is policy.ChatTool
    assert fresh.ChatToolError is contracts.ChatToolError


def test_a_leaf_loaded_after_a_swap_serves_the_resident_published_module(monkeypatch):
    """A 0.9.54 or later process holds the published path; a fresh leaf beneath it defines nothing again."""
    monkeypatch.setitem(sys.modules, published.__name__, published)
    monkeypatch.setattr(heinzel.services.session, "_chat_writes", writes)
    monkeypatch.delitem(sys.modules, writes.__name__)
    assert importlib.import_module(writes.__name__) is published


def test_the_leaves_import_no_kernel():
    for leaf in LEAVES:
        tree = ast.parse(Path(leaf.__file__).read_text(encoding="utf-8"))
        imported = [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module]
        imported += [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
        assert [name for name in imported if name.startswith("heinzel.kernel")] == [], leaf.__name__
