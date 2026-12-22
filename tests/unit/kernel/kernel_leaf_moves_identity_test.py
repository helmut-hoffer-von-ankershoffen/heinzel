"""Kernel leaves the 0.9.59 sweep moved to spec and services keep their published path, identities and seams.

Each kernel path stays the published one and is the very module that moved: classes and functions keep it as their
`__module__`, pickles name it, a patch set at either path is one, and a module loaded fresh beneath a process that held
the published module serves that resident namespace instead of defining a class again.
"""

import importlib
import inspect
import pickle
import sys

import pytest

pytestmark = pytest.mark.unit

MOVED = {
    "heinzel.kernel._org": "heinzel.spec._org",
    "heinzel.kernel._api_access": "heinzel.spec._api_access",
    "heinzel.kernel._daemon_attestation": "heinzel.spec._daemon_attestation",
    "heinzel.kernel._head_refresh": "heinzel.spec._head_refresh",
    "heinzel.kernel._captured_source": "heinzel.services.core._captured_source",
    "heinzel.kernel._desktop_update_failure": "heinzel.services.core._desktop_update_failure",
    "heinzel.kernel._desktop_update_promise": "heinzel.services.core._desktop_update_promise",
    "heinzel.kernel._desktop_app": "heinzel.services.core._desktop_app",
    "heinzel.kernel._bounded_process": "heinzel.services.core._bounded_process",
    "heinzel.kernel._calendar_reminders": "heinzel.services.core._calendar_reminders",
    "heinzel.kernel._captured_write": "heinzel.spec._captured_write",
    "heinzel.kernel._connected_read": "heinzel.spec._connected_read",
    "heinzel.kernel._directory": "heinzel.services.core._directory",
    "heinzel.kernel._draft_append": "heinzel.spec._draft_append",
    "heinzel.kernel._runner_snapshot": "heinzel.services.core._runner_snapshot",
    "heinzel.kernel._prerequisites": "heinzel.spec._prerequisites",
    "heinzel.kernel._sign_in": "heinzel.spec._sign_in",
    "heinzel.kernel._local_overview": "heinzel.services.core._local_overview",
    "heinzel.kernel._layers": "heinzel.services.core._layers",
    "heinzel.kernel._injection_types": "heinzel.services.core._injection_types",
    "heinzel.kernel._claude_code": "heinzel.services.core._claude_code",
    "heinzel.kernel.recent_clients": "heinzel.services.core._recent_clients",
}
PAIRS = sorted(MOVED.items())


def _own(module):
    """The classes and functions the moved module defines itself (by source file)."""
    return {
        name: value
        for name, value in vars(module).items()
        if not name.startswith("__")
        and (inspect.isclass(value) or inspect.isfunction(value))
        and getattr(value, "__module__", None) == next(k for k, v in MOVED.items() if v == module.__name__)
        and inspect.getsourcefile(value) == module.__file__
        and value.__name__ == name  # an alias such as `ORG_SITE_PRECEDENCE` is checked under its own name
    }


@pytest.mark.parametrize(("published", "home"), PAIRS)
def test_the_kernel_path_is_the_moved_module(published, home):
    assert importlib.import_module(published) is importlib.import_module(home)


@pytest.mark.parametrize(("published", "home"), PAIRS)
def test_every_definition_keeps_the_published_module_and_pickles_by_it(published, home):
    module = importlib.import_module(home)
    own = _own(module)
    assert own, home
    for name, value in own.items():
        assert (value.__module__, value.__qualname__) == (published, name)
        if inspect.isclass(value):
            reference = f"c{published}\n{name}\np0\n.".encode()
            assert pickle.dumps(value, protocol=0) == reference
            assert pickle.loads(reference) is value  # noqa: S301 - fixed class reference in test


@pytest.mark.parametrize(("published", "home"), PAIRS)
def test_a_patch_at_the_published_path_is_seen_at_the_home(published, home, monkeypatch):
    marker = object()
    name = min(_own(importlib.import_module(home)))
    monkeypatch.setattr(importlib.import_module(published), name, marker)
    assert getattr(importlib.import_module(home), name) is marker


@pytest.mark.parametrize(("published", "home"), PAIRS)
def test_a_home_loaded_after_a_swap_serves_the_resident_published_module(published, home, monkeypatch):
    module = importlib.import_module(home)
    package, _, leaf = home.rpartition(".")
    monkeypatch.setattr(importlib.import_module(package), leaf, module)
    monkeypatch.setitem(sys.modules, published, module)
    monkeypatch.delitem(sys.modules, home)
    assert importlib.import_module(home) is module


def test_the_kernel_entry_still_names_the_moved_objects():
    import heinzel.kernel
    from heinzel.spec import _head_refresh, _org

    assert heinzel.kernel.OrgContext is _org.OrgContext
    if hasattr(heinzel.kernel, "HeadRefresh"):
        assert heinzel.kernel.HeadRefresh is _head_refresh.HeadRefresh
