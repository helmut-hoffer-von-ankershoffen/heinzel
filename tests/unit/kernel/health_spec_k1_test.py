"""Health specification handover and compatibility at the historical facade."""

import importlib.util
import pickle
import sys
from pathlib import Path
from types import ModuleType

import pytest

from heinzel.kernel import _lets
from heinzel.spec import _health

pytestmark = pytest.mark.unit


def _load_leaf(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location("health_k1_handover", Path(_health.__file__))
    assert spec is not None
    assert spec.loader is not None
    leaf = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, leaf)
    spec.loader.exec_module(leaf)
    return leaf


@pytest.mark.parametrize("name", ["Status", "Login", "CheckAction", "Check", "HealthLet"])
def test_health_facade_retains_class_and_pickle_identity(name: str) -> None:
    """Every legacy class path resolves to the specification's exact object."""
    contract = getattr(_health, name)
    assert contract is getattr(_lets, name)
    assert contract.__module__ == "heinzel.kernel._lets"
    assert pickle.loads(pickle.dumps(contract)) is contract  # noqa: S301 - serialized by this test


def test_health_resident_models_keep_compiled_validators(monkeypatch: pytest.MonkeyPatch) -> None:
    """Handover preserves validators and dependent field types, not only class names."""
    leaf = _load_leaf(monkeypatch)
    for name in ("Login", "CheckAction", "Check"):
        old = getattr(_lets, name)
        new = getattr(leaf, name)
        assert new is old
        assert new.__pydantic_validator__ is old.__pydantic_validator__
        assert new.__pydantic_serializer__ is old.__pydantic_serializer__
    assert leaf.Login._plain.__func__ is _lets.Login._plain.__func__
    assert leaf.Check._explain_problems is _lets.Check._explain_problems
    assert leaf.HealthLet.__init__ is _lets.HealthLet.__init__


def test_health_leaf_without_resident_facade(monkeypatch: pytest.MonkeyPatch) -> None:
    """Direct leaf construction needs no runtime facade and keeps errors and JSON."""
    monkeypatch.delitem(sys.modules, "heinzel.kernel._lets")
    leaf = _load_leaf(monkeypatch)
    assert "heinzel.kernel._lets" not in sys.modules
    login = leaf.Login(signed_in=True, account="  sample\n user\x00 ")
    action = leaf.CheckAction(kind="check")
    check = leaf.Check(name="tool", status=leaf.Status.UP, login=login, action=action)
    assert check.login is login
    assert check.action is action
    assert login.account == "sample user"
    assert leaf.Check(name="tool", status="up").model_dump(mode="json") == {
        "name": "tool",
        "status": "up",
        "detail": "",
        "fix": "",
    }
    with pytest.raises(ValueError, match="Check 'tool' is down and needs a detail saying why"):
        leaf.Check(name="tool", status="down")
    assert leaf.HealthLet(name="tool", provider=list).live is False
    assert leaf.HealthLet.__bases__ == (_lets.Let,)


def test_health_partial_resident_dependencies_and_hooks(monkeypatch: pytest.MonkeyPatch) -> None:
    """A resident dependency is selected before Pydantic builds a new Check."""
    resident = ModuleType("heinzel.kernel._lets")
    vars(resident)["Status"] = _lets.Status
    vars(resident)["Login"] = _lets.Login
    vars(resident)["CheckAction"] = _lets.CheckAction
    monkeypatch.setitem(sys.modules, "heinzel.kernel._lets", resident)
    leaf = _load_leaf(monkeypatch)
    login = _lets.Login(signed_in=True)
    action = _lets.CheckAction(kind="check")
    check = leaf.Check(name="tool", status=_lets.Status.UP, login=login, action=action)
    assert check.login is login
    assert check.action is action
    assert check.status is _lets.Status.UP


def test_health_login_uses_legacy_cleaning_hooks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Existing facade patches remain effective for newly owned models."""
    monkeypatch.setattr(_lets, "clean_text", lambda value: "  replacement words  ")
    monkeypatch.setattr(_lets, "LOGIN_TEXT", 7)
    assert _health.Login(signed_in=None, account="input").account == "replace"
