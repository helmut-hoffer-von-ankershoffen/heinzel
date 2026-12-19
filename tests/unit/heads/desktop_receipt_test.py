"""A native receipt follows its volume across reboots, without claiming a different app."""

import sys

import pytest

from heinzel.heads import _desktop_receipt as receipt

pytestmark = pytest.mark.unit


def test_native_remount_requires_the_same_volume_and_inode(tmp_path, monkeypatch):
    monkeypatch.setattr(receipt, "_volume_uuid", lambda _: "a" * 32)
    info = tmp_path.lstat()
    original = receipt.Receipt.create(tmp_path, "1.0.0rc1", tmp_path / "hz", native=True)
    saved = receipt.Receipt.model_validate_json(original.metadata())
    assert saved.volume_uuid == "a" * 32
    assert saved.model_copy(update={"device": info.st_dev + 1}).matches(tmp_path, info)
    assert not saved.model_copy(update={"inode": info.st_ino + 1}).matches(tmp_path, info)
    assert not saved.model_copy(update={"birth_time": -1}).matches(tmp_path, info)
    monkeypatch.setattr(receipt, "_volume_uuid", lambda _: "b" * 32)
    assert not saved.matches(tmp_path, info)
    monkeypatch.setattr(receipt, "_volume_uuid", lambda _: None)
    assert not saved.matches(tmp_path, info)


@pytest.mark.parametrize("native", [False, True])
def test_legacy_record_still_requires_device(tmp_path, monkeypatch, native):
    monkeypatch.setattr(receipt, "_volume_uuid", lambda _: None if native else "a" * 32)
    original = receipt.Receipt.create(tmp_path, "1.0.0", tmp_path / "hz", native=native)
    data = original.metadata()
    assert b"volume_uuid" not in data
    saved = receipt.Receipt.model_validate_json(data)
    info = tmp_path.lstat()
    assert saved.matches(tmp_path, info)
    assert not saved.model_copy(update={"device": info.st_dev + 1}).matches(tmp_path, info)


def test_volume_survives_rename(tmp_path):
    staging = tmp_path / "staging"
    staging.mkdir()
    original = receipt.Receipt.create(staging, "1.0.0", tmp_path / "hz", native=True)
    if sys.platform == "darwin":
        assert original.volume_uuid
    else:
        assert original.volume_uuid is None
    app = staging.rename(tmp_path / "app")
    assert original.matches(app, app.lstat())
    assert receipt._volume_uuid(staging) is None
