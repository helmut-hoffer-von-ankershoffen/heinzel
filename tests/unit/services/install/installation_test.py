"""Portable constraint snapshot compatibility."""

import pickle
from dataclasses import FrozenInstanceError

import pytest

from heinzel.kernel.install import _installation
from heinzel.services.install._installation import ToolConstraintPolicy

pytestmark = pytest.mark.unit


def test_constraint_snapshot_retains_identity_immutability_and_private_repr() -> None:
    assert _installation.ToolConstraintPolicy is ToolConstraintPolicy
    snapshot = ToolConstraintPolicy(present=True, entries=("private requirement",))
    assert snapshot == ToolConstraintPolicy(present=True, entries=("private requirement",))
    assert type(snapshot).__module__ == "heinzel.kernel.install._installation"
    assert pickle.loads(pickle.dumps(snapshot)) == snapshot  # noqa: S301 - locally created fixture
    assert repr(snapshot) == "ToolConstraintPolicy(present=True)"
    with pytest.raises(FrozenInstanceError):
        snapshot.present = False
