"""A killed plugin change leaves exact-version guards in the receipt; the standard installer releases only those."""

import tomllib
from pathlib import Path

import pytest

from heinzel.services.install import _receipt_pins

pytestmark = pytest.mark.unit

ARTIFACTS = Path("/data/app-artifacts")


def receipt(*constraints: str) -> bytes:
    return f'[tool]\nrequirements = [{{ name = "heinzel" }}]\nconstraints = [{", ".join(constraints)}]\n'.encode()


def constraints(raw: bytes) -> list[dict[str, str]]:
    return tomllib.loads(raw.decode())["tool"].get("constraints", [])


def test_guards_of_the_installed_versions_and_verified_wheels_are_released():
    raw = receipt(
        '{ name = "heinzel", specifier = "==0.9.84" }',
        '{ name = "heinzel-clock", specifier = "==0.9.17" }',
        '{ name = "heinzel-theme", path = "/data/app-artifacts/a/heinzel_theme-0.1.7-py3-none-any.whl" }',
    )
    cleaned = _receipt_pins.without_leftover_guards(raw, {"heinzel": "0.9.84", "heinzel-clock": "0.9.17"}, ARTIFACTS)
    assert "constraints" not in tomllib.loads(cleaned.decode())["tool"]


def test_the_persons_own_constraints_stay():
    own = [
        '{ name = "heinzel", specifier = ">=0.9.58" }',
        '{ name = "heinzel-clock", specifier = "==0.9.10" }',
        '{ name = "heinzel-theme", path = "/elsewhere/heinzel_theme-0.1.7-py3-none-any.whl" }',
    ]
    raw = receipt(*own, '{ name = "heinzel", specifier = "==0.9.84" }')
    cleaned = _receipt_pins.without_leftover_guards(raw, {"heinzel": "0.9.84", "heinzel-clock": "0.9.17"}, ARTIFACTS)
    assert constraints(cleaned) == constraints(receipt(*own))


def test_a_receipt_without_guards_is_unchanged():
    raw = receipt('{ name = "heinzel", specifier = ">=0.9.58" }')
    assert _receipt_pins.without_leftover_guards(raw, {"heinzel": "0.9.84"}, ARTIFACTS) is raw
