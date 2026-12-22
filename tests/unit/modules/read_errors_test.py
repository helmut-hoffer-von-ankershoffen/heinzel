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
