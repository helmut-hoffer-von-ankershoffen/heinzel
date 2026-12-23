"""While the open Mac app stays behind, the log says why, and after days the person hears it once (bc8p1).

On the Pro, 23 December, the app stayed behind through a night, and the log said "deferred" every 70 seconds without a
reason. Only the app's own page restarts it; hz says what it knows.
"""

import logging
import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from heinzel.heads import _desktop_behind
from heinzel.heads._desktop_behind import LONG, SAID, AppBehind
from heinzel.heads.web import _auto_update
from heinzel.heads.web._auto_update import AutoUpdater
from heinzel.testing import scaled

pytestmark = pytest.mark.unit
NIGHT = datetime(2026, 12, 23, 2, 25, tzinfo=UTC)
MINUTE, HOUR, DAY = timedelta(minutes=1), timedelta(hours=1), timedelta(days=1)
APP = "0.9.99rc35"


class Updater(AutoUpdater):
    """The updater's part for the open app; what an update itself has to say is `message`."""

    def __init__(self, folder):
        self._app_behind, self._app_overdue, self.message = AppBehind(folder), None, None

    def shows(self, now, version=APP):
        """Whether the message is up after one more look at the app."""
        self._app_stays(version, now)
        return self.status().update_app


@pytest.fixture(autouse=True)
def plan(monkeypatch):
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
    assert not updater.shows(NIGHT)
    assert not updater.shows(NIGHT + LONG - MINUTE)
    assert updater.shows(NIGHT + LONG)
    words = updater.status().message
    assert f"The Mac app has stayed at {APP} for three days" in words
    assert "what is open in it is not kept" in words
    updater = Updater(tmp_path)  # hz restarts before anyone saw it
    assert updater.shows(NIGHT + LONG + HOUR)
    updater.message = "hz was updated."  # what an update has to say goes first, and reading that is not reading this
    assert (updater.status().message, updater.status().update_app) == ("hz was updated.", False)
    updater.dismiss()
    updater.message = None
    assert updater.status().update_app
    updater.dismiss()
    assert not updater.status().update_app
    assert not updater.shows(NIGHT + 30 * DAY)
    assert not Updater(tmp_path).shows(NIGHT + 31 * DAY)
    assert not updater.shows(NIGHT + 31 * DAY, "0.9.99rc41")  # the next app has its own three days
    assert updater.shows(NIGHT + 31 * DAY + LONG, "0.9.99rc41")


@pytest.mark.parametrize("note", ["", "[]", "{}", '{"app": "0.9.99rc35", "since": "soon"}'])
def test_a_note_that_cannot_be_read_or_kept_counts_from_now(tmp_path, monkeypatch, note):
    (tmp_path / _desktop_behind.KEPT).write_text(note)

    def full(*_args):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(_desktop_behind, "private_write", full)
    updater = Updater(tmp_path)
    assert not updater.shows(NIGHT)
    assert updater.shows(NIGHT + LONG)


def test_a_clock_that_was_ahead_does_not_put_it_off(tmp_path):
    updater = Updater(tmp_path)
    updater.shows(NIGHT + 400 * DAY)
    assert not updater.shows(NIGHT)
    assert updater.shows(NIGHT + LONG)


def test_a_message_read_while_the_log_is_kept_stays_read(tmp_path, monkeypatch):
    """The log's thread had read the note before and would write it back over what was read meanwhile."""
    behind, copy, reader = AppBehind(tmp_path), _desktop_behind._Kept.model_copy, []
    behind.overdue(APP, NIGHT)

    def slow(kept, *, update):
        if not reader:
            reader.append(threading.Thread(target=behind.read))
            reader[0].start()
            reader[0].join(scaled(0.3))
        return copy(kept, update=update)

    monkeypatch.setattr(_desktop_behind._Kept, "model_copy", slow)
    assert behind.news(NIGHT) is not None
    reader[0].join(scaled(10))
    assert not behind.overdue(APP, NIGHT + LONG)
    assert not AppBehind(tmp_path).overdue(APP, NIGHT + LONG)
