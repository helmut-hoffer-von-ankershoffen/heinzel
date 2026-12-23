"""A damaged file is told once, and a notice counts as told only once it is saved."""

from datetime import UTC, datetime

import pytest

from heinzel.modules.system.notify._store import Store
from heinzel.services.core import _durable_state as durable
from tests.unit.modules.failing_reads import _note

pytestmark = pytest.mark.unit


def test_a_damaged_file_is_told_once_not_every_day(settings):
    from datetime import timedelta

    from heinzel.modules.system.notify import NotifyService, NotifySettings

    path = settings.state_dir / "clients" / "mcp-tokens.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x", encoding="utf-8")
    assert durable.set_aside(path, "The tokens") is not None
    start = datetime.now(UTC)
    for day in range(0, 30, 2):  # a new process each time, as in the daemon
        then = start + timedelta(days=day)
        service = NotifyService(settings, NotifySettings(working_hours=False), {}, clock=lambda then=then: then)
        service.recent()
    told = [n for n in service.store.read() if n.key.startswith("damaged:")]
    assert len(told) == 1  # base: 15 notices, one for every look


def test_a_damaged_file_is_told_once_per_process_when_nothing_can_be_written(settings, monkeypatch):
    from heinzel.modules.system.notify import NotifyService, NotifySettings, _told

    path = settings.state_dir / "clients" / "mcp-tokens.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x", encoding="utf-8")
    durable.set_aside(path, "The tokens")
    monkeypatch.setattr(_told, "remember", lambda directory, name: None)
    service = NotifyService(settings, NotifySettings(working_hours=False), {})
    asked = []
    emit_once = service.emit_once
    service.emit_once = lambda *args, **kwargs: asked.append(kwargs["key"]) or emit_once(*args, **kwargs)
    for _ in range(3):
        service._damaged._looked = float("-inf")
        service.recent()
    assert len(asked) == 1  # base without the memory: asked 3 times; the notice key alone hid the repeats
    assert len([n for n in service.store.read() if n.key.startswith("damaged:")]) == 1


def test_a_notice_that_could_not_be_saved_is_not_told_and_comes_when_the_file_reads_again(tmp_path, failing):
    now = datetime.now(UTC)
    store = Store(tmp_path / "n")
    store.change_once(now, "first", lambda notices: notices.append(_note(1, now)))
    failing(store.path, "EMFILE", -1)
    assert store.change_once(now, "second", lambda notices: notices.append(_note(2, now))) is False  # base: True
    failing.off()
    assert store.change_once(now, "second", lambda notices: notices.append(_note(2, now))) is True
    assert sorted(notice.id for notice in store.read()) == ["i1", "i2"]  # told once, not twice


@pytest.mark.parametrize("folder", ["data_dir", "config"])
def test_a_damaged_file_in_the_data_or_config_folder_is_told_too(settings, monkeypatch, tmp_path, folder):
    from heinzel.modules.system.notify import NotifyService, NotifySettings, _service

    settings = settings.model_copy(
        update={"state_dir": tmp_path / "state", "data_dir": tmp_path / "data", "cache_dir": tmp_path / "cache"}
    )
    monkeypatch.setattr(_service, "user_config_dir", lambda: tmp_path / "config")
    path = (tmp_path / ("data" if folder == "data_dir" else "config")) / "input-cursors.json"
    path.parent.mkdir(parents=True)
    path.write_text("{cut", encoding="utf-8")
    assert durable.set_aside(path, "The cursors") is not None
    told = [
        n
        for n in NotifyService(settings, NotifySettings(working_hours=False), {}).recent()
        if n.key.startswith("damaged:")
    ]
    assert len(told) == 1
    assert "input-cursors.json could not be used" in told[0].body
    assert "{cut" not in told[0].body


def test_a_list_that_cant_be_read_is_no_empty_list(settings, failing):
    from heinzel import HeinzelError
    from heinzel.modules.system.notify import NotifyService, NotifySettings

    service = NotifyService(settings, NotifySettings(working_hours=False), {})
    now = datetime.now(UTC)
    service.store.change_once(now, "first", lambda notices: notices.append(_note(1, now)))
    assert [n.id for n in service.listing(10).notices] == ["i1"]
    failing(service.store.path, "EMFILE", -1)
    with pytest.raises(HeinzelError, match="can't be read now"):  # base: an empty list
        service.listing(10)
    failing.off()
    assert [n.id for n in service.listing(10).notices] == ["i1"]
