"""A damaged or closed file has a way out: set aside and new, or a doctor that names the command."""

import os
import stat
from datetime import UTC, datetime
from pathlib import Path

import pytest

from heinzel import Status
from heinzel.modules.org import _attention_store as store
from heinzel.modules.system.doctor._saved_state import saved_state_checks
from heinzel.services.core import _durable_state as durable

pytestmark = pytest.mark.unit


def _attention() -> Path:
    return Path(os.environ["HZ_STATE_DIR"]) / "calendar-reminders" / "attention.json"


def test_a_damaged_countdown_file_never_stops_the_countdown():
    now = datetime.now(UTC)
    with store.opened(now):
        pass
    _attention().write_text('{"half', encoding="utf-8")
    with store.opened(now) as opened:  # base: "The meeting countdown's state can't be used", every time
        assert opened.answers == {}
    assert any(_attention().parent.glob("attention.json.damaged-*"))


def test_a_file_closed_to_the_reader_refuses_and_points_to_the_doctor(tmp_path):
    path = tmp_path / "list.json"
    path.write_text("[]", encoding="utf-8")
    path.chmod(0)
    try:
        with pytest.raises(durable.StateUnreadableError, match="hz system doctor"):
            durable.read_text(path, "The list")
        assert path.exists()
    finally:
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)


def test_the_doctor_names_the_command_for_a_closed_file(tmp_path):
    (tmp_path / "notify").mkdir()
    closed = tmp_path / "notify" / "notices.json"
    closed.write_text("[]", encoding="utf-8")
    closed.chmod(0)
    (tmp_path / "x.json.damaged-20261201").write_text("[]", encoding="utf-8")
    try:
        checks = {check.name: check for check in saved_state_checks(tmp_path)}
    finally:
        closed.chmod(stat.S_IRUSR | stat.S_IWUSR)
    assert checks["saved files"].status is Status.DEGRADED
    assert checks["saved files"].fix.startswith("Run: chmod u+rwx ")
    assert "notify/notices.json" in checks["saved files"].detail
    assert checks["damaged files kept"].status is Status.UP
    assert "x.json.damaged-20261201" in checks["damaged files kept"].detail


def test_the_wrong_owner_gets_a_chown_of_the_whole_state_folder(tmp_path, monkeypatch):
    (tmp_path / "a.json").write_text("[]", encoding="utf-8")
    monkeypatch.setattr(os, "getuid", lambda: (tmp_path / "a.json").stat().st_uid + 1)
    [check] = saved_state_checks(tmp_path)
    assert check.fix.startswith('Run: sudo chown -R "$(id -un)" ')
    assert str(tmp_path) in check.fix


def test_a_file_set_aside_is_told_once_whichever_process_did_it(settings):
    from heinzel.modules.system.notify import NotifyService, NotifySettings

    path = settings.state_dir / "clients" / "push.json"  # a list of another module, put aside by some other process
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x", encoding="utf-8")
    copy = durable.set_aside(path, "The push devices")
    assert copy is not None
    service = NotifyService(settings, NotifySettings(), {})  # a process that never saw it happen
    assert [n for n in service.recent() if n.key.startswith("damaged:")]  # told by the first look of this process
    service._damaged._looked = float("-inf")
    service.recent()
    notices = [n for n in service.recent() if n.key.startswith("damaged:")]
    assert len(notices) == 1  # base: only the process that did it told, and only on its next pop-up
    assert copy.name in notices[0].body
    again = NotifyService(settings, NotifySettings(), {})
    again.recent()
    assert len([n for n in again.recent() if n.key.startswith("damaged:")]) == 1


def _closed_check(roots, *, owner_is_other=False, monkeypatch=None):
    return {check.name: check for check in saved_state_checks(roots)}


@pytest.mark.parametrize(
    "where",
    ["state/ai/plugin-models/a/x.json", "data/heinzel/input-cursors.json", "config/receipts.json"],
)
def test_the_doctor_looks_at_state_data_and_config_and_at_any_depth(tmp_path, where):
    roots = [tmp_path / name for name in ("state", "data", "config")]
    for root in roots:
        root.mkdir()
    path = tmp_path / where
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("[]", encoding="utf-8")
    path.chmod(0)
    try:
        check = _closed_check(roots)["saved files"]
    finally:
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)
    assert path.name in check.detail  # base: it looked into the state folder only, two levels deep
    assert check.fix.startswith("Run: chmod ")


def test_the_doctor_names_a_closed_folder(tmp_path):
    root = tmp_path / "state"
    folder = root / "clients"
    folder.mkdir(parents=True)
    (folder / "mcp-tokens.json").write_text("[]", encoding="utf-8")
    folder.chmod(0)
    try:
        check = _closed_check([root])["saved files"]
    finally:
        folder.chmod(stat.S_IRWXU)
    assert "clients" in check.detail
    assert check.fix.startswith("Run: chmod u+rwx ")
