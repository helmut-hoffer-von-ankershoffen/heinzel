"""The web server restarts the open Mac app only when all it takes is known and holds; the log says why not (bc8p1).

On the Pro, 23 December, the app stayed behind through a night, and the log said "deferred" every 70 seconds without a
reason. The app's own page follows by itself; the server must never cost anyone what is open in the app.
"""

import logging
import os
import plistlib
import subprocess
import threading
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI

from heinzel.heads import _desktop_unseen
from heinzel.heads._desktop_unseen import AWAY, LONG, SAID, SILENT, AppUse, Seen, look
from heinzel.heads.web import _auto_update, _updates
from heinzel.heads.web._auto_update import AutoUpdater
from heinzel.testing import scaled

pytestmark = pytest.mark.unit
NIGHT = datetime(2026, 12, 23, 2, 25, tzinfo=UTC)
MINUTE, HOUR, DAY = timedelta(minutes=1), timedelta(hours=1), timedelta(days=1)
AWAY_ALL_NIGHT = Seen(8 * HOUR, locked=True, sound=False)
APP = "0.9.99rc35"


def why(use: AppUse, now=NIGHT, seen=AWAY_ALL_NIGHT):
    return use.why_not(now, lambda: seen)


@pytest.fixture
def use(tmp_path) -> AppUse:
    """An app behind for 25 hours, whose page said "free" a minute ago, and which had its time after the start."""
    use = AppUse(tmp_path)
    use.behind(APP, NIGHT - 25 * HOUR)
    use.say("free", NIGHT - MINUTE)
    use.why_not(NIGHT - 15 * MINUTE, lambda: AWAY_ALL_NIGHT)
    return use


def test_it_may_restart_only_when_all_of_it_holds(use):
    assert why(use) is None


@pytest.mark.parametrize(
    ("seen", "reason"),
    [
        (replace(AWAY_ALL_NIGHT, locked=False), "the screen is not locked"),  # a film, a talk, a wall display
        (replace(AWAY_ALL_NIGHT, idle=AWAY - MINUTE), "someone used this Mac in the last 4 hours"),
        (replace(AWAY_ALL_NIGHT, idle=2 * MINUTE), "someone used this Mac in the last 4 hours"),
        (replace(AWAY_ALL_NIGHT, sound=True), "sound plays or a call runs on this Mac"),
        (replace(AWAY_ALL_NIGHT, sound=None), "sound plays or a call runs on this Mac"),  # not known
        (replace(AWAY_ALL_NIGHT, idle=None), "macOS does not say when someone last used this Mac"),
        (replace(AWAY_ALL_NIGHT, idle=30 * timedelta(seconds=1)), SILENT),  # used since the page spoke
    ],
)
def test_one_thing_that_does_not_hold_or_is_not_known_is_enough_to_stay(use, seen, reason):
    assert why(use, seen=seen) == reason


@pytest.mark.parametrize("word", list(SAID))
def test_what_is_open_holds_however_long_the_app_is_behind(use, word):
    """Behind for 25 hours, text typed one minute ago, the screen locked: the app stays. For weeks, if it must."""
    use.say(word, NIGHT)
    for later in (timedelta(), DAY, 30 * DAY):
        assert why(use, NIGHT + later) == SAID[word]


@pytest.mark.parametrize("word", list(SAID))
def test_the_word_outlasts_a_restart_of_hz(use, tmp_path, word):
    use.say(word, NIGHT)
    after = AppUse(tmp_path)
    assert why(after) == SAID[word]
    assert why(after, NIGHT + HOUR) == SAID[word]


def test_free_outlasts_a_restart_of_hz_and_the_page_gets_its_time_again(use, tmp_path):
    use.say("free", NIGHT)
    after = AppUse(tmp_path)
    assert why(after) == "its page may still do it"
    assert why(after, NIGHT + 14 * MINUTE) == "its page may still do it"
    assert why(after, NIGHT + 15 * MINUTE) is None


@pytest.mark.parametrize("idle", [2 * MINUTE, 8 * HOUR])
def test_a_page_that_never_spoke_is_not_free(tmp_path, idle):
    """The window shows another computer: its page speaks to the other hz."""
    use = AppUse(tmp_path)
    seen = replace(AWAY_ALL_NIGHT, idle=idle)
    assert why(use, NIGHT, seen) == SILENT
    assert why(use, NIGHT + 30 * DAY, seen) == SILENT


def test_free_from_before_someone_came_back_says_nothing(use):
    """They may have typed something since, or switched the window to another computer."""
    use.say("free", NIGHT)
    for hours in range(24):
        now = NIGHT + MINUTE + hours * HOUR
        assert why(use, now, replace(AWAY_ALL_NIGHT, idle=hours * HOUR)) == SILENT


def test_a_word_that_could_not_be_kept_is_unknown_after_the_restart(tmp_path, monkeypatch):
    use = AppUse(tmp_path)
    use.say("free", NIGHT)

    def full(*_args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(_desktop_unseen, "private_write", full)
    use.say("text", NIGHT + MINUTE)
    assert why(use, NIGHT + HOUR) == SAID["text"]
    (tmp_path / _desktop_unseen.KEPT).write_text("[]")
    assert why(AppUse(tmp_path), NIGHT + HOUR) == SILENT


def test_a_page_that_asks_every_two_seconds_rarely_writes(tmp_path, monkeypatch):
    written = []
    monkeypatch.setattr(_desktop_unseen, "private_write", lambda *_args: written.append(1))
    use = AppUse(tmp_path)
    for second in range(0, 3600, 2):
        use.say("free", NIGHT + timedelta(seconds=second))
    assert len(written) <= 13


def test_what_the_page_says_while_the_log_is_kept_is_not_lost(tmp_path, monkeypatch):
    """The log's thread had read "free" and would write it back over the "text" said meanwhile."""
    use, copy, speaker = AppUse(tmp_path), _desktop_unseen._Kept.model_copy, []
    use.say("free", NIGHT)

    def slow(kept, *, update):
        if not speaker:
            speaker.append(threading.Thread(target=use.say, args=("text", NIGHT + MINUTE)))
            speaker[0].start()
            speaker[0].join(scaled(0.3))
        return copy(kept, update=update)

    monkeypatch.setattr(_desktop_unseen._Kept, "model_copy", slow)
    assert use.news("the screen is not locked", NIGHT)
    speaker[0].join(scaled(10))
    assert why(use, NIGHT + HOUR) == SAID["text"]
    assert why(AppUse(tmp_path), NIGHT + HOUR) == SAID["text"]


def test_a_clock_that_was_ahead_makes_nothing_free(tmp_path):
    use = AppUse(tmp_path)
    use.say("free", NIGHT + 400 * DAY)
    assert why(use) == SILENT
    use.say("free", NIGHT)
    assert why(use, NIGHT + 15 * MINUTE) is None


# What macOS says ------------------------------------------------------------------------------------------------------

ASSERTIONS = b"""Listed by owning process:
   pid 305(coreaudiod): [0x1] 01:35:15 PreventUserIdleSystemSleep named: "com.apple.audio.x.context"
\tCreated for PID: 21108.
\tResources: %s BuiltInSpeakerDevice
"""


def macos(idle, users, held):
    def run(command, **_options):
        answer = held if "assertions" in command else idle if "IOHIDSystem" in command else {"IOConsoleUsers": users}
        if isinstance(answer, Exception):
            raise answer
        return subprocess.CompletedProcess(command, 0, answer if isinstance(answer, bytes) else plistlib.dumps(answer))

    return run


def user(uid=None, **more):
    return {"kCGSSessionUserIDKey": os.getuid() if uid is None else uid} | more


LOCKED = user(CGSSessionScreenIsLocked=True)
TOUCHED = [{"HIDIdleTime": 29_672_469_195_833}]


@pytest.mark.parametrize(
    ("idle", "users", "held", "found"),
    [
        (TOUCHED, [LOCKED], b"Assertion status system-wide:\n", (29_672, True, False)),
        (TOUCHED, [LOCKED], ASSERTIONS % b"audio-out", (29_672, True, True)),  # the Pro, that night
        (TOUCHED, [LOCKED], ASSERTIONS % b"audio-in", (29_672, True, True)),
        (TOUCHED, [LOCKED], b"", (29_672, True, None)),
        (TOUCHED, [user()], subprocess.TimeoutExpired("pmset", 10), (29_672, False, None)),
        (TOUCHED, [user(uid=0, CGSSessionScreenIsLocked=True)], b"x", (29_672, False, False)),  # not this person's
        (TOUCHED, [], b"x", (29_672, False, False)),
        ([], [LOCKED], b"x", (None, True, False)),
        (OSError("gone"), [LOCKED], b"x", (None, True, False)),
        (b"no property list", [LOCKED], b"x", (None, True, False)),
    ],
)
def test_what_macos_does_not_say_stays_unknown(idle, users, held, found):
    seen = look(macos(idle, users, held))
    assert (None if seen.idle is None else int(seen.idle.total_seconds()), seen.locked, seen.sound) == found


# The log and the one message ------------------------------------------------------------------------------------------


class Updater(AutoUpdater):
    """The updater's part for the open app, with a clock and a Mac of its own."""

    def __init__(self, folder, monkeypatch, answers=()):
        self._app_use, self._app_overdue, self._version = AppUse(folder), None, "0.9.99rc40"
        self.seen, self.started, self.answers, self.busy = AWAY_ALL_NIGHT, 0, list(answers), False
        self.app_restart = self  # type: ignore[assignment] - what it uses of `AppRestart`
        monkeypatch.setattr(AppUse.why_not, "__defaults__", (lambda: self.seen,))

    @property
    def running(self):
        return self.busy

    def unseen(self):
        if self.answers:
            return self.answers.pop(0)
        self.started, self.busy = self.started + 1, True
        return None


def lines(caplog):
    return [(r.__dict__["status"], r.__dict__.get("reason")) for r in caplog.records if r.msg == "update.auto.desktop"]


def test_the_log_gives_each_reason_when_it_first_appears_and_then_once_a_day(tmp_path, monkeypatch, caplog):
    updater = Updater(tmp_path, monkeypatch, ["Heinzel still works on something"] * 600)
    updater._app_use.say("free", NIGHT)
    with caplog.at_level(logging.INFO, logger=_auto_update.log.name):
        for minute in range(10 * 60):  # touched now and then: two reasons take turns, 600 lines before
            updater.seen = replace(AWAY_ALL_NIGHT, idle=(2 if minute % 2 else 900) * MINUTE, locked=minute % 3 == 0)
            updater._restart_unseen(APP, NIGHT + minute * MINUTE)
    first = lines(caplog)
    assert 3 <= len(first) <= 5
    assert len(set(first)) == len(first)
    assert all(reason.startswith("the app is open: ") for _, reason in first)
    again = Updater(tmp_path, monkeypatch)  # hz restarted: what was said today stays said
    with caplog.at_level(logging.INFO, logger=_auto_update.log.name):
        again.seen = replace(AWAY_ALL_NIGHT, locked=False, idle=900 * MINUTE)
        again._restart_unseen(APP, NIGHT + 11 * HOUR)
        assert lines(caplog) == first
        again._restart_unseen(APP, NIGHT + 36 * HOUR)
    assert len(lines(caplog)) == len(first) + 1


def test_a_restart_is_logged_once_and_not_while_the_installer_works(tmp_path, monkeypatch, caplog):
    updater = Updater(tmp_path, monkeypatch, ["Heinzel still works on something", "Automatic desktop updates are off."])
    updater._app_use.say("free", NIGHT)
    with caplog.at_level(logging.INFO, logger=_auto_update.log.name):
        for minute in range(30):
            updater._restart_unseen(APP, NIGHT + minute * MINUTE)
    assert lines(caplog) == [
        ("deferred", "the app is open: its page may still do it"),
        ("deferred", "the app is open: Heinzel still works on something"),
        ("deferred", "the app is open: Automatic desktop updates are off."),
        ("restarting", None),
    ]
    assert updater.started == 1


def test_an_app_that_stays_behind_for_days_is_told_until_someone_has_read_it(tmp_path, monkeypatch):
    plain = SimpleNamespace(message=None, development=None, update_app=False)
    plain.model_copy = lambda update: SimpleNamespace(**(vars(plain) | update))
    monkeypatch.setattr(_auto_update.Schedule, "status", lambda _self: plain)
    monkeypatch.setattr(_auto_update.Schedule, "dismiss", lambda _self: plain)

    def shown(updater, now):
        updater._app_use.say("text", now)
        updater._restart_unseen(APP, now)
        return updater.status().update_app

    updater = Updater(tmp_path, monkeypatch)
    assert not shown(updater, NIGHT)
    assert not shown(updater, NIGHT + LONG - MINUTE)
    assert shown(updater, NIGHT + LONG)
    words = updater.status().message
    assert f"The Mac app has stayed at {APP} for three days" in words
    assert "what is open in it is not kept" in words
    updater = Updater(tmp_path, monkeypatch)  # hz restarts before anyone saw it
    assert shown(updater, NIGHT + LONG + HOUR)
    plain.message = "hz was updated."  # what an update has to say goes first, and reading that is not reading this
    assert updater.status().message == "hz was updated."
    updater.dismiss()
    plain.message = None
    assert updater.status().update_app
    updater.dismiss()
    assert not updater.status().update_app
    assert not shown(updater, NIGHT + 30 * DAY)
    assert not shown(Updater(tmp_path, monkeypatch), NIGHT + 31 * DAY)
    updater._restart_unseen("0.9.99rc41", NIGHT + 31 * DAY)  # the next app has its own three days
    assert not updater.status().update_app
    updater._restart_unseen("0.9.99rc41", NIGHT + 31 * DAY + LONG)
    assert updater.status().update_app


# What hz itself knows -------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("known", "said", "starts"),
    [
        ({}, None, 1),
        ({"busy": True}, "Heinzel still works on something", 0),  # a daemon job counts here as well
        ({"no_meeting": False}, "a meeting runs or is near, or hz can't tell", 0),
        ({"app_busy": True}, "Heinzel is busy. Restart the app when ready.", 0),
        ({"meeting": True}, "A meeting starts or ends soon. The app is updated after it.", 0),
        ({"held": True}, "The last update of the app failed. Update it by hand.", 0),
        ({"auto_update": False}, "Automatic desktop updates are off.", 0),
    ],
)
def test_the_server_starts_no_restart_beside_work_or_a_meeting(monkeypatch, known, said, starts):
    started = []
    app = SimpleNamespace(behind=True, held=known.get("held", False), version=APP)
    monkeypatch.setattr(_updates, "_desktop_status", lambda *_args: app)
    monkeypatch.setattr(_updates, "_start_desktop_update", lambda: started.append(1) or SimpleNamespace(poll=int))
    monkeypatch.setattr(_updates, "_report_end", lambda _process: None)
    monkeypatch.setattr(_updates, "desktop_update_started", lambda *_args: True)
    monkeypatch.setattr(_updates.platform, "system", lambda: "Darwin")
    settings = SimpleNamespace(
        auto_update=known.get("auto_update", True), update_check=True, update_channel="stable", cache_dir=Path("x")
    )
    kernel = SimpleNamespace(resolve=lambda _kind: SimpleNamespace(is_tool=False), fresh_settings=lambda: settings)
    restart = _updates.add_updates(
        FastAPI(),
        kernel,  # type: ignore[arg-type] - what it asks of it
        None,
        restartable=True,
        busy=lambda: known.get("busy", False),
        app_busy=lambda: known.get("app_busy", False),
        meeting=lambda _wait: known.get("meeting", False),
        no_meeting=lambda: known.get("no_meeting", True),
    )
    assert restart.unseen() == said
    assert len(started) == starts
    assert not restart.running
