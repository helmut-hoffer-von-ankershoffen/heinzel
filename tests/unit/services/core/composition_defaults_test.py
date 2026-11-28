"""The kernel's default services are built in services while the root keeps naming the runtime types (K4f)."""

import pickle

import pytest

from heinzel.kernel import Kernel, _compose
from heinzel.services.core import _composition, _identity, _progress

pytestmark = pytest.mark.unit


def test_the_root_defines_no_code_and_reexports_the_service_set():
    assert _compose.ServiceSet is _composition.ServiceSet
    assert _compose.apply_host_services is _composition.apply_host_services
    assert pickle.loads(pickle.dumps(_compose.apply_host_services)) is _composition.apply_host_services  # noqa: S301


def test_defaults_use_the_types_the_root_names():
    defaults = _compose.default_services(_compose.ServiceSet())
    assert type(defaults.instances[_compose.Progress]) is _progress.Progress
    assert defaults.factories[_compose.CurrentUser] is _compose._current_user
    assert defaults.factories[_compose.Installation] is _compose.Installation


def test_a_type_patched_on_the_root_reaches_the_next_kernel(monkeypatch, settings):
    class Recording(_progress.Progress):
        pass

    monkeypatch.setattr(_compose, "Progress", Recording)
    defaults = _compose.default_services(_compose.ServiceSet())
    assert type(defaults.instances[Recording]) is Recording
    assert type(Kernel(settings).resolve(Recording)) is Recording


def test_an_overridden_default_is_never_built(monkeypatch):
    built = []
    monkeypatch.setattr(_compose, "Prompter", lambda: built.append("prompter") or object())
    replacement = object()
    overrides = _compose.ServiceSet(instances={_compose.Prompter: replacement})
    assert _compose.Prompter not in _compose.default_services(overrides).instances
    assert built == []


def test_the_lazy_identity_factory_builds_the_root_current_user(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("HZ_STATE_DIR", str(tmp_path / "state"))
    user = _compose._current_user()
    assert type(user) is _identity.CurrentUser
    assert user.directory == tmp_path / "state" / "identity"
