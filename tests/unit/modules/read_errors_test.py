"""Only content that was read completely and can't be parsed is damage: a failed read never sets a file aside."""

import errno
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from heinzel import Notice, NoticeKind
from heinzel.modules.org import _attention_store as attention
from heinzel.modules.system.client._mcp_tokens import McpTokens
from heinzel.modules.system.notify._store import Store
from heinzel.services.core import _durable_state as durable

pytestmark = pytest.mark.unit

ONCE = ["EIO", "ESTALE", "ETIMEDOUT", "ENETDOWN", "EHOSTDOWN", "ENOTCONN", "EDEADLK", "ECANCELED", "EMFILE", "EBUSY"]


@pytest.fixture
def failing(monkeypatch):
    """`arm(path, code, times)`: the next `times` reads of `path` fail with `code` (-1: always)."""
    state: dict = {"path": None, "code": 0, "left": 0}
    real = {name: getattr(Path, name) for name in ("read_text", "read_bytes")}

    def patched(name):
        def read(self, *args, **kwargs):
            if state["path"] == self and state["left"] != 0:
                state["left"] -= 1
                raise OSError(state["code"], "failed", str(self))
            return real[name](self, *args, **kwargs)

        return read

    for name in real:
        monkeypatch.setattr(Path, name, patched(name))
    monkeypatch.setattr(durable.time, "sleep", lambda seconds: None)

    def arm(path, code, times=1):
        state.update(path=path, code=getattr(errno, code) if isinstance(code, str) else code, left=times)

    arm.off = lambda: state.update(path=None)
    return arm


@pytest.mark.parametrize("code", ONCE)
def test_one_failed_read_leaves_a_good_file_where_it_is(tmp_path, failing, code):
    tokens = McpTokens(tmp_path)
    for name in "abc":
        tokens.create(name, "read")
    failing(tokens.path, code)
    with pytest.raises(durable.StateUnreadableError):
        tokens.create("d", "read")
    failing.off()
    assert len(json.loads(tokens.path.read_text())) == 3
    assert not list(tmp_path.glob("*.damaged-*"))  # base: ESTALE and the others put it aside, 3 tokens became 0


@pytest.mark.parametrize("code", ["EIO", "EISDIR", "ELOOP"])
def test_a_file_that_can_not_be_read_is_never_set_aside_whatever_the_error(tmp_path, failing, code):
    path = tmp_path / "list.json"
    path.write_text("[1]", encoding="utf-8")
    failing(path, code, -1)
    with pytest.raises(durable.StateUnreadableError):
        durable.read_text(path, "The list")
    failing.off()
    assert path.read_text(encoding="utf-8") == "[1]"
    assert not list(tmp_path.glob("*.damaged-*"))


def _note(index: int, now: datetime) -> Notice:
    return Notice(
        id=f"i{index}", key=f"k{index}", kind=NoticeKind.HEINZEL, title="t", body="", route="/", command="hz",
        at=now, due=now, popup=True,
    )  # fmt: skip


def test_notices_go_on_in_memory_while_the_file_can_not_be_read_and_it_is_never_written_over(tmp_path, failing):
    now = datetime.now(UTC)
    store = Store(tmp_path / "n")
    store.change_once(now, "first", lambda notices: notices.append(_note(1, now)))
    failing(store.path, "EIO", -1)
    kept = store.path.stat().st_mtime_ns
    for index in (2, 3, 4):  # base: "Try again" for ever, or the notices of the file were lost
        assert store.change_once(now, f"k{index}", lambda notices, i=index: notices.append(_note(i, now)))
    failing.off()
    assert store.path.stat().st_mtime_ns == kept
    assert not list(store.directory.glob("*.damaged-*"))
    store.change_once(now, "later", lambda notices: notices.append(_note(5, now)))  # readable again: all are written
    assert sorted(notice.id for notice in store.read()) == ["i1", "i2", "i3", "i4", "i5"]


def test_the_countdown_goes_on_with_nothing_in_memory_and_the_unread_file_stays(failing):
    import os

    now = datetime.now(UTC)
    with attention.opened(now):
        pass
    path = Path(os.environ["HZ_STATE_DIR"]) / "calendar-reminders" / "attention.json"
    path.write_text("{}", encoding="utf-8")
    failing(path, "EIO", -1)
    with attention.opened(now) as opened:
        assert opened.answers == {}
    failing.off()
    assert path.read_text(encoding="utf-8") == "{}"
    assert not list(path.parent.glob("*.damaged-*"))


def _twenty(tmp_path, now):
    store = Store(tmp_path / "n")
    for index in range(20):
        store.change_once(now, f"k{index}", lambda notices, i=index: notices.append(_note(i, now)))
    return store


def _edited(store, edit):
    table = json.loads(store.path.read_text())
    edit(table)
    store.path.write_text(json.dumps(table), encoding="utf-8")


def test_one_notice_of_an_unknown_kind_among_twenty_keeps_nineteen_and_every_key(tmp_path):
    now = datetime.now(UTC)
    store = _twenty(tmp_path, now)
    _edited(store, lambda table: table["notices"][3].update(kind="meeting-room"))
    store.change(now, lambda notices: None)  # base: 40 entries became 0, the file was put aside
    table = json.loads(store.path.read_text())
    assert len(table["notices"]) == 20  # the strange one is written back
    assert len(table["durable_keys"]) == 20
    assert any(entry["kind"] == "meeting-room" for entry in table["notices"])
    assert len(store.read()) == 19
    assert not list(store.directory.glob("*.damaged-*"))


def test_a_field_a_newer_hz_added_beside_the_list_is_written_back(tmp_path):
    now = datetime.now(UTC)
    store = _twenty(tmp_path, now)
    _edited(store, lambda table: table.update(pinned=["i1"]))
    store.change(now, lambda notices: None)
    assert json.loads(store.path.read_text())["pinned"] == ["i1"]
    assert len(json.loads(store.path.read_text())["durable_keys"]) == 20


def test_a_list_in_a_higher_format_is_left_alone_and_changes_are_refused(tmp_path):
    now = datetime.now(UTC)
    store = _twenty(tmp_path, now)
    _edited(store, lambda table: table.update(version=2))
    before = store.path.read_bytes()
    with pytest.raises(OSError, match="newer format"):
        store.change(now, lambda notices: None)
    assert store.path.read_bytes() == before
    assert not list(store.directory.glob("*.damaged-*"))


def test_the_notices_of_a_plain_list_an_older_hz_wrote_are_kept(tmp_path):
    now = datetime.now(UTC)
    store = _twenty(tmp_path, now)
    rows = json.loads(store.path.read_text())["notices"]
    store.path.write_text(json.dumps(rows), encoding="utf-8")
    store.change(now, lambda notices: None)
    assert len(store.read()) == 20


def test_an_unknown_scope_in_one_of_three_tokens_loses_none(tmp_path):
    tokens = McpTokens(tmp_path)
    for name in "abc":
        tokens.create(name, "read")
    rows = json.loads(tokens.path.read_text())
    rows[0]["scope"] = "calendar"
    tokens.path.write_text(json.dumps(rows), encoding="utf-8")
    tokens.create("d", "read")
    written = json.loads(tokens.path.read_text())
    assert len(written) == 4
    assert {"calendar", "read"} == {row["scope"] for row in written}
    assert len(tokens.tokens()) == 3  # the one with the unknown scope is never used


def test_one_failed_read_of_the_personal_chat_creates_no_second_chat(tmp_path, failing):
    from heinzel import CurrentUser, HeinzelError, Settings
    from heinzel.modules.system.runner._models import RunnerSettings
    from heinzel.modules.system.runner.chat._models import ChatContext, ChatSettings
    from heinzel.modules.system.runner.chat._store import ChatStore

    current = CurrentUser(tmp_path / "identity")
    session = "a" * 32
    with current.local("cli"):
        store = ChatStore(Settings(state_dir=tmp_path / "state"), ChatSettings(), RunnerSettings(), current)
        first = store.create(ChatContext(kind="text", ref=session), personal_session_id=session)
        assert store.find_personal_chat(session).id == first.id
        failing(store.root / first.id / "session.json", "EMFILE", -1)
        with pytest.raises(HeinzelError, match="can't be read"):  # base: "none", and the service made a second chat
            store.find_personal_chat(session)
        failing.off()
        assert store.find_personal_chat(session).id == first.id
