"""A failed read of one chat stops no other chat, and no failed look deletes one."""

import errno
import json
import os

import pytest

pytestmark = pytest.mark.unit


def _chats(tmp_path):
    from heinzel import CurrentUser, Settings
    from heinzel.modules.system.runner._models import RunnerSettings
    from heinzel.modules.system.runner.chat._models import ChatSettings
    from heinzel.modules.system.runner.chat._store import ChatStore

    current = CurrentUser(tmp_path / "identity")
    settings = ChatSettings()
    return current, settings, ChatStore(Settings(state_dir=tmp_path / "state"), settings, RunnerSettings(), current)


HEINZEL_B = "hz-" + "0" * 26


def test_one_unreadable_ordinary_chat_stops_no_heinzel(tmp_path, failing):
    from heinzel.modules.system.runner.chat._models import ChatContext

    current, _, store = _chats(tmp_path)
    with current.local("cli"):
        for _ in range(5):
            last = store.create(None)
        mine = "a" * 32
        personal = store.create(ChatContext(kind="text", ref=mine), personal_session_id=mine).id
        actions = store.heinzel_actions(HEINZEL_B)
        failing(store.root / last.id / "session.json", "EIO", -1)
        assert store.find_personal_chat(mine).id == personal  # base: refused, because any chat could not be read
        assert store.heinzel_actions(HEINZEL_B) == actions
        assert [chat.id for chat in store.heinzel_actions_chats(HEINZEL_B)] == [actions]


def test_the_chat_that_can_not_be_read_is_named_when_it_may_be_the_one_asked_for(tmp_path, failing):
    from heinzel import HeinzelError
    from heinzel.modules.system.runner.chat._models import ChatContext

    current, _, store = _chats(tmp_path)
    with current.local("cli"):
        mine = "a" * 32
        chat = store.create(ChatContext(kind="text", ref=mine), personal_session_id=mine)
        failing(store.root / chat.id / "session.json", "EIO", -1)
        with pytest.raises(HeinzelError, match=chat.id):
            store.find_personal_chat(mine)


def test_the_owners_chat_with_a_word_of_a_newer_hz_makes_no_second_chat(tmp_path):
    from heinzel import HeinzelError
    from heinzel.modules.system.runner.chat._models import ChatContext

    current, _, store = _chats(tmp_path)
    with current.local("cli"):
        mine = "a" * 32
        first = store.create(ChatContext(kind="text", ref=mine), personal_session_id=mine)
        path = store.root / first.id / "session.json"
        good = path.read_text(encoding="utf-8")
        path.write_text(json.dumps({**json.loads(good), "unheard_of": [1, 2]}) + "x", encoding="utf-8")
        with pytest.raises(HeinzelError, match=first.id):  # base: "none", then a second chat
            store.find_personal_chat(mine)
        path.write_text(good, encoding="utf-8")
        assert store.find_personal_chat(mine).id == first.id


def test_a_failed_second_read_of_an_actions_chat_makes_no_second_one(tmp_path, failing):
    from heinzel import HeinzelError

    current, _, store = _chats(tmp_path)
    with current.local("cli"):
        one = store.heinzel_actions(HEINZEL_B)
        failing(store.root / one / "session.json", "EIO", -1)
        with pytest.raises(HeinzelError):
            store.heinzel_actions(HEINZEL_B)
        failing.off()
        assert len(store.heinzel_actions_chats(HEINZEL_B)) == 1


def test_one_failed_look_deletes_no_personal_chat(tmp_path, monkeypatch):
    import time

    from heinzel.modules.system.runner.chat._models import ChatContext

    current, settings, store = _chats(tmp_path)
    with current.local("cli"):
        mine = "a" * 32
        chat = store.create(ChatContext(kind="text", ref=mine), personal_session_id=mine)
        folder = store.root / chat.id
        old = time.time() - (settings.keep_days + 1) * 86400
        os.utime(folder / "session.json", (old, old))
        os.utime(folder, (old, old))
        armed = {"path": str(folder / "session.json"), "n": 1}
        real = os.stat

        def look(path, *args, **kwargs):
            if armed["n"] and str(path) == armed["path"]:
                armed["n"] -= 1
                raise OSError(errno.ESTALE, "failed", str(path))
            return real(path, *args, **kwargs)

        monkeypatch.setattr(os, "stat", look)
        store.create(None)  # any new chat prunes
        assert folder.exists()  # base: the whole chat was gone
