"""Notices also in chat (ADR 0160): sent once, best effort, never at the cost of the notice itself."""

import json
import threading
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from heinzel import HeinzelError, NoticeHelper, NoticeKind, SelfMessage
from heinzel.kernel.session import _self_chat
from heinzel.kernel.session._self_chat import SelfChat
from heinzel.modules.system.notify import NotifyService, NotifySettings, _chat
from heinzel.modules.system.notify._chat import WINDOW, chat_context, chat_text, forget_chats, notice_ledger
from heinzel.modules.system.notify._native import Native
from heinzel.testing import scaled

pytestmark = pytest.mark.unit

BERLIN = ZoneInfo("Europe/Berlin")
ORG = {"working_hours": "09-18", "timezone": "Europe/Berlin"}


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 10, 21, 12, 0, tzinfo=BERLIN)

    def __call__(self) -> datetime:
        return self.now


class Inbox:
    """The user's own direct messages, as a chat adapter that can only message oneself sees them."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.sent: list[dict[str, str | None]] = []
        self.lock = threading.Lock()

    def notify_self(self, text: str, *, thread: str | None = None, context: str | None = None) -> SelfMessage:
        if self.fail:
            msg = "the chat service is down"
            raise HeinzelError(msg)
        with self.lock:
            self.sent.append({"text": text, "thread": thread, "context": context})
            number = len(self.sent)
        return SelfMessage(id=f"m{number}", thread=thread or f"t{number}")


def _channel(inbox: Inbox, *, notifies: bool = True) -> SelfChat:
    return SelfChat(adapter="acmechat", notifies=notifies, asks=False, build=lambda: inbox)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def make(settings, clock):
    def build(inbox: Inbox | None, **values: object) -> NotifyService:
        service = NotifyService(
            settings,
            NotifySettings.model_validate(values),
            ORG,
            clock=clock,
            notifier=Native(None, None, detail="none"),
            ui_url=lambda route: f"http://127.0.0.1:8737{route}",
        )
        service.self_chat = (lambda: _channel(inbox)) if inbox is not None else (lambda: None)
        return service

    return build


def _emit(service: NotifyService, key: str = "draft:1", **values: object):
    return service.emit(
        NoticeKind.DRAFT,
        "Draft ready: Weekly",
        "Read it.",
        route="/contracts/me%3Aweekly",
        command="hz heinzel drafts --latest",
        key=key,
        **values,
    )


def _wait_for(predicate, seconds: float = 30.0) -> None:
    deadline = time.monotonic() + seconds
    while not predicate():
        if time.monotonic() > deadline:
            msg = "timed out"
            raise AssertionError(msg)
        time.sleep(scaled(0.01))


def _wait_idle(service: NotifyService) -> None:
    """Wait for the background sender that recording a notice kicked, so it can't act on a later change."""
    _wait_for(lambda: not service._chat_thread._busy.locked(), scaled(10))


def test_off_by_default_nothing_goes_to_chat(make):
    inbox = Inbox()
    service = make(inbox)
    assert _emit(service) is not None
    assert service.post_chat() == 0
    assert inbox.sent == []


def test_switched_on_a_notice_also_goes_to_chat_once(make):
    inbox = Inbox()
    service = make(inbox, chat_notifications=True)
    notice = _emit(service)
    assert notice is not None
    _wait_for(lambda: len(inbox.sent) == 1)
    assert service.post_chat() == 0, "never twice"
    assert inbox.sent[0]["context"] == "Draft"
    assert inbox.sent[0]["text"] == (
        "*Draft ready: Weekly*\nRead it.\nOpen in Heinzel: "
        f"http://127.0.0.1:8737/contracts/me%3Aweekly?event={notice.id}"
    )
    assert service.recent() == [notice], "the app keeps it as before"


def test_a_failing_chat_never_blocks_or_drops_the_notice(make, caplog):
    service = make(Inbox(fail=True), chat_notifications=True)
    notice = _emit(service)
    assert notice is not None
    assert service.recent() == [notice]
    assert service.post_chat() == 0
    assert service.due() == [notice], "it still pops up in the app or natively"


def test_a_self_chat_that_cannot_be_built_costs_nothing(make):
    service = make(None, chat_notifications=True)

    def broken() -> SelfChat:
        msg = "no adapter"
        raise HeinzelError(msg)

    service.self_chat = broken
    assert _emit(service) is not None
    assert service.post_chat() == 0


def test_an_adapter_that_cannot_notify_is_skipped(make):
    inbox = Inbox()
    service = make(inbox, chat_notifications=True)
    service.self_chat = lambda: _channel(inbox, notifies=False)
    _emit(service)
    assert service.post_chat() == 0
    assert inbox.sent == []


def test_held_quiet_and_old_notices_stay_out_of_chat(make, clock):
    inbox = Inbox()
    service = make(inbox, chat_notifications=True, quiet=True)
    _emit(service, key="quiet")
    assert service.post_chat() == 0, "quiet mode: nothing pops up, nothing goes to chat"
    _wait_idle(service)  # both services share the store: its late sender would find the next one's notice
    service = make(inbox, chat_notifications=True)
    service.settings = service.settings.model_copy(update={"chat_notifications": False})
    _emit(service, key="before")
    _wait_idle(service)
    clock.now += WINDOW + timedelta(minutes=1)
    service.settings = service.settings.model_copy(update={"chat_notifications": True})
    assert service.post_chat() == 0, "switching on doesn't replay a backlog"
    assert inbox.sent == []


def test_a_heinzels_notices_share_one_thread_and_name_it(make, clock):
    inbox = Inbox()
    service = make(inbox, chat_notifications=True)
    service.settings = service.settings.model_copy(update={"chat_notifications": False})
    helper = NoticeHelper(name="Ada", reason="scheduled check-in")
    for key in ("one", "two"):
        service.emit(
            NoticeKind.HEINZEL, "Ada checked in", "", route="/heinzel?chat=hz-1", command="hz", key=key, helper=helper
        )
        clock.now += timedelta(seconds=1)
    _wait_idle(service)
    service.settings = service.settings.model_copy(update={"chat_notifications": True})
    assert service.post_chat() == 2
    assert [m["thread"] for m in inbox.sent] == [None, "t1"]
    assert {m["context"] for m in inbox.sent} == {"Ada"}


def test_the_daemon_tick_sends_too(make):
    inbox = Inbox()
    service = make(inbox)
    _emit(service)
    service.settings = service.settings.model_copy(update={"chat_notifications": True})
    service._refresh_settings = lambda: service.settings
    assert service.post_native() == 0
    _wait_for(lambda: len(inbox.sent) == 1)  # in the background, after the pop-ups


def test_two_senders_never_send_one_notice_twice(make):
    inbox = Inbox()
    service = make(inbox)
    _emit(service)
    service.settings = service.settings.model_copy(update={"chat_notifications": True})
    threads = [threading.Thread(target=service.post_chat) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(inbox.sent) == 1


def test_the_ledger_is_private_bounded_and_survives_damage(settings):
    ledger = notice_ledger(settings.state_dir / "self-chat")
    with ledger.locked() as state:
        state["sent"].update({str(n): "x" for n in range(600)})
    data = json.loads((ledger.directory / "notices.json").read_text())
    assert len(data["sent"]) == 500
    assert (ledger.directory / "notices.json").stat().st_mode & 0o777 == 0o600
    (ledger.directory / "notices.json").write_text("[not a ledger")
    with ledger.locked() as state:
        assert state == {"sent": {}, "threads": {}}


def test_text_without_a_url_names_the_command(make):
    service = make(None)
    notice = _emit(service)
    assert notice is not None
    assert chat_text(notice, None).endswith("In a terminal: `hz heinzel drafts --latest`")
    assert chat_context(notice) == "Draft"


def test_chat_status_names_the_connector_and_what_it_can_carry(make):
    inbox = Inbox()
    service = make(inbox, chat_notifications=True)
    service._refresh_settings = lambda: service.settings
    status = service.chat_status()
    assert status.adapter == "acmechat"
    assert (status.notifications.supported, status.notifications.on) == (True, True)
    assert (status.questions.supported, status.questions.on) == (False, False)
    assert status.wait_minutes == 5
    assert status.detail == "acmechat can carry notifications."
    service.self_chat = lambda: None
    status = service.chat_status()
    assert status.adapter is None
    assert "heinzel-slack" in status.detail

    def broken() -> SelfChat:
        msg = "The chat connector can't start."
        raise HeinzelError(msg)

    service.self_chat = broken
    assert service.chat_status().detail == "The chat connector can't start."


class Hung(Inbox):
    """A chat adapter that doesn't answer until the test releases it."""

    def __init__(self) -> None:
        super().__init__()
        self.entered = threading.Event()
        self.release = threading.Event()

    def notify_self(self, text: str, *, thread: str | None = None, context: str | None = None) -> SelfMessage:
        self.entered.set()
        self.release.wait(scaled(30))
        return super().notify_self(text, thread=thread, context=context)


@pytest.fixture
def hung():
    """A hung adapter that is released even when the test fails: a call left hanging blocks its name for later tests."""
    adapter = Hung()
    yield adapter
    adapter.release.set()
    _wait_for(lambda: "acmechat" not in _self_chat._BUSY, scaled(10))


def test_a_hung_chat_never_holds_the_pop_ups_or_the_tick(make, hung, monkeypatch):
    monkeypatch.setattr(_self_chat, "NOTIFY_WAIT", scaled(60))  # longer than the adapter hangs
    service = make(hung)
    _emit(service)
    _wait_idle(service)
    service.settings = service.settings.model_copy(update={"chat_notifications": True})
    service._refresh_settings = lambda: service.settings
    service.post_native()
    assert hung.entered.wait(scaled(10))
    assert service._chat_thread._busy.locked(), "the tick came back while the chat still hangs"
    assert hung.sent == []
    hung.release.set()
    _wait_idle(service)


def test_a_chat_that_does_not_answer_in_time_costs_that_message(make, hung, monkeypatch):
    monkeypatch.setattr(_self_chat, "NOTIFY_WAIT", 0.2)
    service = make(hung)
    _emit(service)
    _wait_idle(service)
    service.settings = service.settings.model_copy(update={"chat_notifications": True})
    assert service.post_chat() == 0
    with service.chat_ledger.locked() as state:
        assert list(state["sent"].values()) == ["failed"]


def test_a_send_a_finished_process_left_claimed_is_taken_over(make):
    inbox = Inbox()
    service = make(inbox)
    notice = _emit(service)
    assert notice is not None
    _wait_idle(service)
    service.settings = service.settings.model_copy(update={"chat_notifications": True})
    with service.chat_ledger.locked() as state:
        state["sent"][notice.id] = "sending:999999999"  # a tick that ended mid-send
    assert service.post_chat() == 1
    with service.chat_ledger.locked() as state:
        state["sent"][notice.id] = f"sending:{__import__('os').getpid()}"  # this process is still at it
    assert service.post_chat() == 0


def test_a_notice_that_went_out_unmarked_is_not_sent_by_the_next_process(make, failing, monkeypatch):
    """Its claim names a process that ended, which alone would mean that it never went out."""

    class Leaves(Inbox):
        def notify_self(self, text, *, thread=None, context=None):
            answer = super().notify_self(text, thread=thread, context=context)
            failing(service.chat_ledger.path, "EMFILE", -1)  # no reading from here until this process ends
            return answer

    inbox = Leaves()
    service = make(inbox)
    notice = _emit(service)
    assert notice is not None
    _wait_idle(service)
    service.settings = service.settings.model_copy(update={"chat_notifications": True})
    assert service.post_chat() == 1
    failing.off()
    monkeypatch.setattr(_chat, "process_alive", lambda pid: False)
    assert service.post_chat() == 0
    assert len(inbox.sent) == 1
    with service.chat_ledger.locked() as state:
        assert not state["sent"][notice.id].startswith("sending:")  # and the mark is written now


def test_the_threads_of_deleted_chats_are_forgotten_and_never_reused(make, clock):
    inbox = Inbox()
    service = make(inbox, chat_notifications=True)
    with service.chat_ledger.locked() as state:
        state["threads"].update({"/heinzel?chat=hz-gone": "t-gone", "/heinzel?chat=hz-1": "t-1", "/doctor": "t-d"})
    assert service.forget_chats(lambda: {"hz-1", "hz-2"}) == 1
    with service.chat_ledger.locked() as state:
        assert state["threads"] == {"/heinzel?chat=hz-1": "t-1", "/doctor": "t-d"}, "other routes stay"
    helper = NoticeHelper(name="Ada", reason="scheduled check-in")
    service.emit(
        NoticeKind.HEINZEL, "Ada checked in", "", route="/heinzel?chat=hz-gone", command="hz", key="k", helper=helper
    )
    _wait_idle(service)  # recording it kicked the background sender
    service.post_chat()  # whichever sender comes first sends it, once
    assert len(inbox.sent) == 1
    assert inbox.sent[0]["thread"] is None


def test_forgetting_never_raises_for_an_unreadable_ledger(make, monkeypatch):
    service = make(Inbox())

    def unreadable(*_args: object) -> int:
        raise OSError

    monkeypatch.setattr("heinzel.modules.system.notify._chat.forget_chats", unreadable)
    assert service.forget_chats(set) == 0
    assert forget_chats(service.chat_ledger, set) == 0


def test_a_chat_created_while_the_chats_are_listed_keeps_its_notice_thread(make):
    service = make(Inbox())
    with service.chat_ledger.locked() as state:
        state["threads"].update({"/heinzel?chat=hz-gone": "t-gone", "/doctor": "t-d"})

    def racing() -> set[str]:
        with service.chat_ledger.locked() as state:  # another process notifies a chat created after the listing
            state["threads"]["/heinzel?chat=hz-fresh"] = "t-fresh"
        return set()

    assert service.forget_chats(racing) == 1
    with service.chat_ledger.locked() as state:
        assert state["threads"] == {"/doctor": "t-d", "/heinzel?chat=hz-fresh": "t-fresh"}


def test_forgetting_with_no_ledger_writes_none_and_lists_no_chats(make):
    service = make(Inbox())
    listed: list[bool] = []
    assert service.forget_chats(lambda: listed.append(True) or set()) == 0
    assert not service.chat_ledger.path.exists()
    assert listed == []


def test_a_notice_that_went_out_is_never_sent_again_when_marking_it_is_refused(settings, monkeypatch):
    import errno
    import os
    from datetime import UTC
    from pathlib import Path

    from heinzel import Notice
    from heinzel.modules.system.notify import _chat

    monkeypatch.setattr(_chat.time, "sleep", lambda seconds: None)
    ledger = notice_ledger(settings.state_dir / "notify")
    inbox = Inbox()
    channel = _channel(inbox)
    now = datetime.now(UTC)
    notice = Notice(
        id="n1", key="k1", kind=NoticeKind.DRAFT, title="notice", body="", route="/", command="hz", at=now,
        due=now - timedelta(minutes=5), popup=True,
    )  # fmt: skip
    refuse = {"on": False}
    real = {name: getattr(Path, name) for name in ("read_text", "read_bytes")}

    def patched(name):
        def read(self, *args, **kwargs):
            if refuse["on"] and self == ledger.path:
                raise OSError(errno.EMFILE, "Too many open files")
            return real[name](self, *args, **kwargs)

        return read

    for name in real:
        monkeypatch.setattr(Path, name, patched(name))
    original = inbox.notify_self

    def notify_then_refuse(*args, **kwargs):
        found = original(*args, **kwargs)
        refuse["on"] = True  # the handles are gone right after the message left
        return found

    inbox.notify_self = notify_then_refuse
    assert _chat.send([notice], channel, ledger, now, lambda n: None) == 1
    refuse["on"] = False
    with ledger.locked() as state:
        assert state["sent"]["n1"] == f"{_chat.SENDING}{os.getpid()}"  # still only claimed
    assert _chat.send([notice], channel, ledger, now, lambda n: None) == 0  # not again; the mark is written now
    assert len(inbox.sent) == 1
    with ledger.locked() as state:
        assert not state["sent"]["n1"].startswith(_chat.SENDING)
