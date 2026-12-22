"""Doctor names a list that can't be read now, the top folder, and says when it stopped looking."""

import os

import pytest

pytestmark = pytest.mark.unit


def test_a_list_that_stays_unreadable_is_named_with_the_command(tmp_path):
    from heinzel.modules.system.doctor._saved_state import saved_state_checks

    state = tmp_path / "state"
    (state / "clients").mkdir(parents=True)
    path = state / "clients" / "mcp-tokens.json"
    path.symlink_to(path.name)  # a link to itself: a real system error on every read
    checks = {check.name: check for check in saved_state_checks([state])}
    assert "mcp-tokens.json" in checks["unreadable lists"].detail  # base: doctor found nothing
    assert f"mv {path}" in checks["unreadable lists"].fix


def test_the_top_folder_of_root_is_named_with_its_name_and_a_chown(tmp_path, monkeypatch):
    from heinzel.modules.system.doctor._saved_state import saved_state_checks

    config = tmp_path / "config"
    config.mkdir()
    monkeypatch.setattr(os, "getuid", lambda: config.stat().st_uid + 1)
    check = {c.name: c for c in saved_state_checks([config])}["saved files"]
    assert check.detail.startswith("config ")  # base: "." and a chmod that can't work
    assert check.fix.startswith("Run: sudo chown -R")


def test_a_closed_list_beside_masses_is_named_and_the_limit_is_said(tmp_path, monkeypatch):
    from heinzel.modules.system.doctor import _saved_state as saved

    state = tmp_path / "state"
    (state / "notify").mkdir(parents=True)
    closed = state / "notify" / "notices.json"
    closed.write_text("[]", encoding="utf-8")
    closed.chmod(0)
    for number in range(30):
        folder = state / "runs" / f"d{number}"
        folder.mkdir(parents=True)
        for item in range(10):
            (folder / f"f{item}").touch()
    monkeypatch.setattr(saved, "LIMIT", 20)
    try:
        checks = {c.name: c for c in saved.saved_state_checks([state])}
    finally:
        closed.chmod(0o600)
    assert "notices.json" in checks["saved files"].detail  # base: the walk ended before it
    assert "saved files looked at" in checks
