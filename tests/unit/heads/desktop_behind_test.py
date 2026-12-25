"""While the open Mac app stays behind, the log says why, and after days the person hears it once (bc8p1).

On the Pro, 23 December, the app stayed behind through a night, and the log said "deferred" every 70 seconds without a
reason. Only the app restarts itself, through its page or on its own; hz says what it knows.
"""

import logging
import re
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import get_args

import pytest

from heinzel.heads import _desktop_behind
from heinzel.heads._desktop_behind import LONG, SAID, AppBehind, AppWord
from heinzel.heads.web import _auto_update
from heinzel.heads.web._auto_update import AutoUpdater
from heinzel.kernel._desktop_update_failure import desktop_update_failed, desktop_update_started
from heinzel.testing import scaled

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[3]
NIGHT = datetime(2026, 12, 23, 2, 25, tzinfo=UTC)
MINUTE, HOUR, DAY = timedelta(minutes=1), timedelta(hours=1), timedelta(days=1)
APP = "0.9.99rc35"


class Mac:
    """The app here, and the seconds this Mac was awake."""

    app, awake = APP, 1000.0


class Updater(AutoUpdater):
    """The updater's part for the open app; what an update itself has to say is `message`."""

    def __init__(self, folder):
        self._app_behind, self._app_overdue = AppBehind(folder, lambda: Mac.awake), None
        self.message, self._version, self.off = None, "0.9.99rc36", None

    def reason(self):
        return self.off

    def look(self, after=timedelta()):
        """One more look at the app, `after` that much time awake; whether the message is up."""
        Mac.awake += after.total_seconds()
        self._app_stays(Mac.app, NIGHT)
        return self.status().update_app


@pytest.fixture(autouse=True)
def plan(monkeypatch, tmp_path):
    monkeypatch.setattr(Mac, "app", APP)
    monkeypatch.setattr(Mac, "awake", 1000.0)
    monkeypatch.setattr(_auto_update, "desktop_app_here", lambda: Mac.app and SimpleNamespace(version=Mac.app))
    monkeypatch.setattr(_auto_update.Path, "home", lambda: tmp_path)

    def status(updater):
        found = SimpleNamespace(message=updater.message, development=None, update_app=False)
        found.model_copy = lambda update: SimpleNamespace(**(vars(found) | update))
        return found

    monkeypatch.setattr(_auto_update.Schedule, "status", status)
    monkeypatch.setattr(_auto_update.Schedule, "dismiss", status)


@pytest.fixture
def said(caplog):
    """The log's lines about the app, as (status, reason)."""
    caplog.set_level(logging.INFO, logger=_auto_update.log.name)
    return lambda: [
        (r.__dict__["status"], r.__dict__["reason"]) for r in caplog.records if r.msg == "update.auto.desktop"
    ]


@pytest.mark.parametrize("word", list(SAID))
def test_the_log_says_why_the_app_stays_in_the_pages_own_word(tmp_path, said, word):
    updater = Updater(tmp_path)
    if word is not None:
        updater.app_says(word)
    updater._app_stays(APP, NIGHT)
    assert said() == [("deferred", f"the app is open: {SAID[word]}")]


def test_a_restart_somebody_cancelled_in_a_page_stays_cancelled_for_the_app_too(tmp_path, said):
    """The window shows another computer by then: the page that knew of it is gone, and the app asks by itself."""
    updater = Updater(tmp_path)
    assert updater.app_follows()
    updater.app_says("cancelled")
    updater.app_says("free")  # the app's own word
    assert not updater.app_follows()
    updater._app_stays(APP, NIGHT)
    assert said() == [("deferred", f"the app is open: {SAID['cancelled']}")]
    updater = Updater(tmp_path)  # hz restarted
    assert not updater.app_follows()
    updater._version = "0.9.99rc37"
    assert updater.app_follows()


def test_the_app_follows_only_where_automatic_updates_run(tmp_path):
    updater = Updater(tmp_path)
    updater.off = "Automatic updates are off."
    assert not updater.app_follows()


def test_each_reason_is_logged_when_it_first_appears_and_then_once_a_day(tmp_path, said):
    updater = Updater(tmp_path)
    for minute in range(10 * 60):  # two reasons take turns: 600 lines before
        updater.app_says("typing" if minute % 2 else "text")
        updater._app_stays(APP, NIGHT + minute * MINUTE)
    first = [("deferred", f"the app is open: {SAID[word]}") for word in ("text", "typing")]
    assert said() == first
    updater = Updater(tmp_path)  # hz restarted: what was said today stays said
    updater.app_says("text")
    updater._app_stays(APP, NIGHT + 23 * HOUR)
    assert said() == first
    for hour in range(24, 72):
        updater._app_stays(APP, NIGHT + hour * HOUR)
    assert said() == [*first, first[0], first[0]]
    updater._app_stays("0.9.99rc36", NIGHT + 72 * HOUR - MINUTE)  # another app has its own lines
    assert len(said()) == 5


def test_an_app_that_stays_behind_for_days_is_told_until_someone_has_read_it(tmp_path):
    updater = Updater(tmp_path)
    assert not updater.look()
    assert not updater.look(LONG - MINUTE)
    assert updater.look(MINUTE)
    words = updater.status().message
    assert f"The Mac app has stayed at {APP} for more than three days" in words
    assert words.endswith("what is open in it is not kept.")
    updater = Updater(tmp_path)  # hz restarts before anyone saw it
    updater.look()
    assert updater.look(15 * MINUTE)
    updater.message = "hz was updated."  # what an update has to say goes first, and reading that is not reading this
    assert (updater.status().message, updater.status().update_app) == ("hz was updated.", False)
    updater.dismiss()
    updater.message = None
    assert updater.status().update_app
    updater.dismiss()
    assert not updater.status().update_app
    assert not updater.look(30 * DAY)
    again = Updater(tmp_path)
    again.look()
    assert not again.look(30 * DAY)
    Mac.app = "0.9.99rc41"  # the next app has its own three days
    assert not again.look(DAY)
    assert again.look(LONG)


@pytest.mark.parametrize("now_here", ["0.9.99rc36", None])
def test_the_message_is_gone_as_soon_as_the_app_has_followed(tmp_path, now_here):
    """An update waits, so hz itself does not look at the app again for hours: the message must not outlive it."""
    updater = Updater(tmp_path)
    updater.look()
    assert updater.look(LONG)
    Mac.app = now_here  # restarted into the new version, or taken off this Mac
    assert (updater.status().message, updater.status().update_app) == (None, False)


def test_a_try_that_failed_is_said_with_its_reason_and_one_under_way_is_not(tmp_path):
    updater = Updater(tmp_path)
    updater.look()
    assert updater.look(LONG)
    plain = updater.status().message
    assert desktop_update_started(tmp_path, "0.9.99rc36", NIGHT.timestamp())
    assert updater.status().message == plain
    desktop_update_failed(tmp_path, "0.9.99rc36", "The app did not quit.", NIGHT.timestamp(), touched=True)
    assert updater.status().message == f"{plain} The last try did not work: The app did not quit."
    updater._version = "0.9.99rc37"  # that was about another release
    assert updater.status().message == plain


def test_time_asleep_and_without_hz_is_no_time_the_page_had(tmp_path):
    """Closed on Friday and opened on Monday: the page restarts the app within minutes, and nobody has to hear of it."""
    updater = Updater(tmp_path)
    updater.look()
    for day in range(10):  # ten days of seven hours awake each: the clock on the wall goes on, `awake` does not
        for _ in range(14):
            assert not updater.look(30 * MINUTE), day
        updater = Updater(tmp_path)  # and hz restarts every night
        Mac.awake += 3600  # what passes before its first look is nobody's
        updater.look()
    assert not updater.look(HOUR)
    assert updater.look(HOUR + 5 * MINUTE)


def test_a_look_every_minute_rarely_writes(tmp_path, monkeypatch):
    written = []
    monkeypatch.setattr(_desktop_behind, "private_write", lambda *_args: written.append(1))
    behind = AppBehind(tmp_path, lambda: Mac.awake)
    for _ in range(10 * 60):
        Mac.awake += 60
        behind.overdue(APP)
    assert len(written) <= 41


@pytest.mark.parametrize("note", ["", "[]", "{}", '{"app": "0.9.99rc35", "behind": "long"}'])
def test_a_note_that_cannot_be_read_or_kept_counts_from_now(tmp_path, monkeypatch, note):
    (tmp_path / _desktop_behind.KEPT).write_text(note)

    def full(*_args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(_desktop_behind, "private_write", full)
    updater = Updater(tmp_path)
    assert not updater.look()
    assert updater.look(LONG)


def test_a_message_read_while_the_log_is_kept_stays_read(tmp_path, monkeypatch):
    """The log's thread had read the note before and would write it back over what was read meanwhile."""
    behind, copy, reader = AppBehind(tmp_path, lambda: Mac.awake), _desktop_behind._Kept.model_copy, []
    behind.overdue(APP)

    def slow(kept, *, update):
        if not reader:
            reader.append(threading.Thread(target=behind.read))
            reader[0].start()
            reader[0].join(scaled(0.3))
        return copy(kept, update=update)

    monkeypatch.setattr(_desktop_behind._Kept, "model_copy", slow)
    assert behind.news(NIGHT) is not None
    reader[0].join(scaled(10))
    Mac.awake += LONG.total_seconds()
    assert not behind.overdue(APP)
    assert '"told":true' in (tmp_path / _desktop_behind.KEPT).read_text()


def test_ok_in_one_of_two_servers_holds_for_both_and_after_a_restart(tmp_path):
    """Each kept a copy of its own: the other's next line in the log wrote the message back (S18)."""
    one, other = Updater(tmp_path), Updater(tmp_path)
    assert not one.look()
    assert not other.look()
    assert one.look(LONG)
    assert other.look()
    one.dismiss()
    assert other._app_behind.news(NIGHT + DAY) is not None  # it writes the note, and has not heard of the OK
    assert not other.look(HOUR)
    assert not Updater(tmp_path).look(HOUR)
    Mac.app = "0.9.99rc34"  # another version that stays behind is news again, once
    assert not one.look()
    assert not other.look()
    assert one.look(LONG)


def test_two_servers_do_not_count_the_same_hours_twice(tmp_path):
    one, other = Updater(tmp_path), Updater(tmp_path)
    for _ in range(int(LONG / HOUR) - 1):
        assert not one.look(30 * MINUTE)
        assert not other.look(30 * MINUTE)
    assert one.look(HOUR + 30 * MINUTE)


def test_the_app_and_its_page_say_only_words_hz_knows():
    """hz refuses another word with the whole question, and the app would stay old without a reason."""
    known = set(get_args(AppWord.__value__))
    assert known == {word for word in SAID if word is not None}
    app = (ROOT / "apple/App/AppFollower.swift").read_text(encoding="utf-8").split("enum AppUse: String {", 1)[1]
    cases = re.findall(r"^    case (.+)$", app.split("static func page", 1)[0], re.MULTILINE)
    said_by_app = {word.strip() for case in cases for word in case.split(",")}
    page = (ROOT / "web/src/features/runtime/updates/desktopCountdown.ts").read_text(encoding="utf-8")
    types = re.findall(r"^(?:export )?type (?:PageWord|AppWord) = (.+);$", page, re.MULTILINE)
    said_by_page = set(re.findall(r'"(\w+)"', " ".join(types)))
    assert len(types) == 2
    assert said_by_app | said_by_page == known


def test_the_app_and_the_page_mean_the_same_question():
    """Another computer's page may be of another version, so the name and the answer's place stay as they are."""
    asks = (ROOT / "apple/App/WorkspaceSwitchPages.swift").read_text(encoding="utf-8")
    answers = (ROOT / "web/src/features/runtime/updates/desktopCountdown.ts").read_text(encoding="utf-8")
    assert "new CustomEvent('hz:app-use', {detail: question})" in asks
    assert "question.use" in asks
    assert 'const USE_QUESTION = "hz:app-use";' in answers
    assert "asked.use = pageWord();" in answers


def test_another_computers_page_gets_no_new_right_in_the_app():
    """What it may send to the app is what it was: the question comes from the app, and only a word goes back."""
    view = (ROOT / "apple/App/WorkspaceView.swift").read_text(encoding="utf-8")
    follower = (ROOT / "apple/App/AppFollower.swift").read_text(encoding="utf-8")
    assert "AppFollower" not in view
    assert "WKScriptMessage" not in follower
    pages = (ROOT / "apple/App/WorkspaceSwitchPages.swift").read_text(encoding="utf-8")
    assert "update-status" not in pages
    assert "update-status" not in view
