"""The open Mac app follows hz without anyone seeing it, and its log says why it stays (bc8p1).

On the Pro, 23 December: hz moved itself to rc36 at 03:21. The app stayed rc35 behind a locked screen that nobody had
touched for eight hours, and the log said "deferred" every 70 seconds, without a reason.
"""

import logging
import os
import plistlib
import subprocess
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from heinzel.heads import _desktop_unseen
from heinzel.heads._desktop_unseen import AppUse, Seen, look, someone_there
from heinzel.heads.web import _auto_update
from heinzel.heads.web._auto_update import AutoUpdater

pytestmark = pytest.mark.unit
NIGHT = datetime(2026, 12, 23, 2, 25, tzinfo=UTC)
MINUTE, HOUR = timedelta(minutes=1), timedelta(hours=1)
LOCKED, GONE = Seen(8 * HOUR, locked=True), Seen(8 * HOUR, locked=False)


def said(use: AppUse, now=NIGHT, seen=LOCKED, app="0.9.99rc35"):
    why = use.why_not(app, now, lambda: seen)
    return None if why is None else why.words


def test_nobody_at_the_mac_means_that_the_app_follows_once_its_page_had_its_chance(tmp_path):
    use = AppUse(tmp_path)
    assert said(use) == "the app restarts itself within a few minutes"
    assert said(use, NIGHT + 14 * MINUTE) == "the app restarts itself within a few minutes"
    assert said(use, NIGHT + 15 * MINUTE) is None
    assert said(AppUse(tmp_path), NIGHT + 15 * MINUTE) is None  # hz restarted meanwhile: the time counts on
    assert said(use, NIGHT + 15 * MINUTE, app="0.9.99rc36") is not None  # another app has its own


@pytest.mark.parametrize("note", ["", "[]", "{}", '{"app": "0.9.99rc35", "since": "soon"}'])
def test_a_note_that_cannot_be_read_or_kept_holds_nothing_for_good(tmp_path, monkeypatch, note):
    (tmp_path / _desktop_unseen.BEHIND).write_text(note)

    def full(*_args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(_desktop_unseen, "private_write", full)
    use = AppUse(tmp_path)
    assert said(use) == "the app restarts itself within a few minutes"
    assert said(use, NIGHT + 15 * MINUTE) is None


@pytest.mark.parametrize(
    ("seen", "words"),
    [
        (Seen(2 * MINUTE, locked=False), "someone used this Mac 2 minutes ago"),
        (Seen(timedelta(seconds=40), locked=False), "someone used this Mac less than a minute ago"),
        (Seen(timedelta(seconds=70), locked=True), "someone used this Mac 1 minute ago"),  # may be back at once
        (Seen(3 * HOUR + 59 * MINUTE, locked=False), "someone used this Mac 3 hours ago"),  # may only be looking
        (Seen(None, locked=True), "macOS does not say whether someone uses this Mac"),
        (Seen(2 * MINUTE, locked=True), None),
        (Seen(4 * HOUR, locked=False), None),
    ],
)
def test_it_is_never_restarted_before_someones_eyes(seen, words):
    why = someone_there(seen)
    assert (None if why is None else why.words) == words


@pytest.mark.parametrize("word", ["typing", "sound"])
def test_what_someone_does_now_holds_as_long_as_the_page_says_it(tmp_path, word):
    use = AppUse(tmp_path)
    for minute in range(0, 3 * 24 * 60, 5):  # rain, for three nights
        use.say(word, NIGHT + minute * MINUTE)
        assert said(use, NIGHT + minute * MINUTE) == _desktop_unseen.SAID[word]
    after = NIGHT + 3 * 24 * HOUR
    assert said(use, after + 4 * MINUTE) is not None  # a hidden page speaks every few minutes only
    use.say("free", after + 5 * MINUTE)
    assert said(use, after + 5 * MINUTE) is None


@pytest.mark.parametrize("word", ["text", "draft", "dialog", "desktop"])
def test_what_was_left_open_holds_for_a_day_and_never_for_weeks(tmp_path, word):
    use = AppUse(tmp_path)
    for hour in range(24):
        use.say(word, NIGHT + hour * HOUR)
        assert said(use, NIGHT + hour * HOUR) == _desktop_unseen.SAID[word]
    use.say(word, NIGHT + 24 * HOUR)
    assert said(use, NIGHT + 24 * HOUR) is None
    assert said(use, NIGHT + 24 * HOUR, Seen(5 * MINUTE, locked=False)) is not None  # not under anyone's hands


def test_a_restart_someone_cancelled_is_not_done_by_hz_either(tmp_path):
    use = AppUse(tmp_path)
    use.say("cancelled", NIGHT)
    assert said(use) == "its restart was cancelled for this version"
    assert said(use, NIGHT + 14 * 24 * HOUR) == "its restart was cancelled for this version"
    use.say("free", NIGHT + 14 * 24 * HOUR)  # the next version: the page asks again
    assert said(use, NIGHT + 14 * 24 * HOUR) is None


def test_a_clock_that_was_ahead_holds_nothing(tmp_path):
    use = AppUse(tmp_path)
    use.say("typing", NIGHT + 400 * 24 * HOUR)
    use.behind_since("0.9.99rc35", NIGHT + 400 * 24 * HOUR)
    assert said(use) == "the app restarts itself within a few minutes"
    assert said(use, NIGHT + 15 * MINUTE) is None


def ioreg(answers):
    def run(command, **_options):
        answer = answers["-c" in command]
        if isinstance(answer, Exception):
            raise answer
        return subprocess.CompletedProcess(command, 0, answer if isinstance(answer, bytes) else plistlib.dumps(answer))

    return run


def user(uid=None, **more):
    return {"kCGSSessionUserIDKey": os.getuid() if uid is None else uid, "kCGSSessionOnConsoleKey": True} | more


@pytest.mark.parametrize(
    ("idle", "users", "found"),
    [
        ([{"HIDIdleTime": 29_672_469_195_833}], [user(CGSSessionScreenIsLocked=True)], (29_672, True)),  # the Pro
        ([{"HIDIdleTime": 5_000_000_000}], [user()], (5, False)),
        ([{"HIDIdleTime": 5_000_000_000}], [user(uid=0, CGSSessionScreenIsLocked=True)], (5, False)),  # not ours
        ([{"HIDIdleTime": 5_000_000_000}], [], (5, False)),
        ([], [user(CGSSessionScreenIsLocked=True)], (None, True)),
        (OSError("gone"), OSError("gone"), (None, False)),
        (subprocess.TimeoutExpired("ioreg", 10), b"no property list", (None, False)),
    ],
)
def test_input_and_lock_are_read_from_macos_and_doubt_is_someone(idle, users, found):
    root = {"IOConsoleUsers": users} if isinstance(users, list) else users
    seen = look(ioreg({True: idle, False: root}))
    assert (None if seen.idle is None else int(seen.idle.total_seconds()), seen.locked) == found


class Server:
    """The updater's part for the open app, with a clock of its own; `answers` is what the restart says."""

    _restart_unseen = AutoUpdater._restart_unseen

    def __init__(self, folder, answers=()):
        self._app_use, self._app_stays, self.started = AppUse(folder), None, 0
        self.answers = list(answers)
        self.restart_app = self.restart

    def restart(self):
        if self.answers:
            return self.answers.pop(0)
        self.started += 1
        return None


def test_the_log_says_why_the_app_stays_once_for_each_reason(tmp_path, monkeypatch, caplog):
    seen = SimpleNamespace(now=Seen(2 * MINUTE, locked=False))
    monkeypatch.setattr(_desktop_unseen.AppUse.why_not, "__defaults__", (lambda: seen.now,))
    busy = "Heinzel is busy. Restart the app when ready."
    server = Server(tmp_path, [busy, busy])
    with caplog.at_level(logging.INFO, logger=_auto_update.log.name):
        for minute in range(30):
            seen.now = Seen((2 + minute) * MINUTE, locked=False)
            server._restart_unseen("0.9.99rc35", NIGHT + minute * MINUTE)
        seen.now = LOCKED
        server._app_use.say("sound", NIGHT + 30 * MINUTE)
        for minute in range(30, 45):  # the page fell silent: ten minutes later it no longer counts
            server._restart_unseen("0.9.99rc35", NIGHT + minute * MINUTE)
    lines = [(r.__dict__["status"], r.__dict__["reason"]) for r in caplog.records if r.message == "update.auto.desktop"]
    assert lines[:4] == [
        ("deferred", "the app is open and someone used this Mac 2 minutes ago"),
        ("deferred", "the app is open and it plays sound"),
        ("deferred", busy),
        ("restarting", "nobody can see it now"),
    ]
    assert server.started == 3
