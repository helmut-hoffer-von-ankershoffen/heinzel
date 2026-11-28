"""Compatibility of the basic declaration leaf and its published facade."""

import dataclasses
import importlib.util
import pickle
import sys
from pathlib import Path
from types import ModuleType

import pytest

from heinzel.kernel import _lets
from heinzel.spec import _basic_lets

pytestmark = pytest.mark.unit


@pytest.mark.parametrize("name", ["Let", "ServiceLet", "CredentialLet", "InfoLet", "SetupLet"])
def test_facade_and_leaf_share_published_contract(name: str) -> None:
    """Mixed import paths retain the same class and generated callable identity."""
    contract = getattr(_basic_lets, name)
    assert contract is getattr(_lets, name)
    assert contract.__module__ == "heinzel.kernel._lets"
    assert contract.__init__.__module__ == "heinzel.kernel._lets"
    assert issubclass(contract, _lets.Let)


def test_credential_retains_value_shape_and_pickle_identity() -> None:
    """The moved declaration keeps its fields, defaults, immutability and pickle path."""
    credential = _basic_lets.CredentialLet(name="token", purpose="Read items")
    assert dataclasses.asdict(credential) == {
        "name": "token",
        "purpose": "Read items",
        "service": None,
        "required": True,
    }
    assert pickle.loads(pickle.dumps(credential)) == credential  # noqa: S301 - serialized by this test
    with pytest.raises(dataclasses.FrozenInstanceError):
        credential.name = "changed"


def test_partial_resident_facade_is_used_before_dependent_classes(monkeypatch: pytest.MonkeyPatch) -> None:
    """A wheel handover with only a resident base still builds compatible new subclasses."""
    resident = ModuleType("heinzel.kernel._lets")
    vars(resident)["Let"] = _lets.Let
    monkeypatch.setitem(sys.modules, "heinzel.kernel._lets", resident)
    spec = importlib.util.spec_from_file_location("basic_lets_handover", Path(_basic_lets.__file__))
    assert spec is not None
    assert spec.loader is not None
    leaf = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, leaf)
    spec.loader.exec_module(leaf)
    assert leaf.Let is _lets.Let
    assert leaf.ServiceLet.__bases__ == (_lets.Let,)
    assert leaf.SetupLet.__bases__ == (_lets.Let,)


def test_resident_contracts_retain_callable_objects(monkeypatch: pytest.MonkeyPatch) -> None:
    """Loading the leaf again reuses the fully resident facade, including methods."""
    spec = importlib.util.spec_from_file_location("basic_lets_resident", Path(_basic_lets.__file__))
    assert spec is not None
    assert spec.loader is not None
    leaf = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, leaf)
    spec.loader.exec_module(leaf)
    assert leaf.CredentialLet is _lets.CredentialLet
    assert leaf.CredentialLet.__init__ is _lets.CredentialLet.__init__
    assert leaf.SETUP_PHASES == _lets.SETUP_PHASES
