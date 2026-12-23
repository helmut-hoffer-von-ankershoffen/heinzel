"""The Mac app is not restarted under a meeting countdown: hz itself says when one is on screen."""

import threading
from types import SimpleNamespace

import pytest

from heinzel._adapter_system import SYSTEM_CLOCK
from heinzel.heads.web import _meeting_hold
from heinzel.heads.web._meeting_hold import MeetingHold, counts, on_screen
from heinzel.services.core._attention_models import AttentionRead, Done, Object, Running, Speaker
from heinzel.services.core._invitations import Card
from heinzel.testing import scaled

pytestmark = pytest.mark.unit
NOW = 1_800_000_000
MINUTE = 60


def countdown(target, **changes):
    fields = {
        "id": "a" * 16,
        "rev": 0,
        "mode": "free",
        "target": target,
        "next_start": None,
        "current": None,
        "next": None,
        "speaker": Speaker(),
        "told": False,
        "muted": False,
        "skip": False,
        "quiet": False,
        "done": None,
        "can": [],
    }
    return AttentionRead(object=Object(**fields | changes))


@pytest.mark.parametrize(
    ("read", "held"),
    [
        pytest.param(AttentionRead(), False, id="no meeting"),
        pytest.param(countdown(NOW + 11 * MINUTE), False, id="11 minutes before"),
        pytest.param(countdown(NOW + 10 * MINUTE), True, id="10 minutes before a start"),
        pytest.param(countdown(NOW + 10 * MINUTE, mode="meet-none"), True, id="10 minutes before an end"),
        pytest.param(countdown(NOW + 50 * MINUTE, mode="meet-none"), False, id="in the middle of a meeting"),
        pytest.param(countdown(NOW - 2 * MINUTE), True, id="begun and not answered"),
        pytest.param(countdown(NOW - 14 * MINUTE), True, id="begun 14 minutes ago"),
        pytest.param(countdown(NOW - 15 * MINUTE), False, id="begun 15 minutes ago: hz ended it, or can't be asked"),
        pytest.param(countdown(NOW + 40 * MINUTE, next_start=NOW + 5 * MINUTE), True, id="the next starts first"),
        pytest.param(countdown(NOW + 40 * MINUTE, runs_until=NOW + 5 * MINUTE), True, id="the running one ends first"),
        pytest.param(countdown(NOW, done=Done(kind="joined", at=NOW)), False, id="joined"),
        pytest.param(countdown(NOW, done=Done(kind="ended", at=NOW)), False, id="over"),
        pytest.param(countdown(NOW, skip=True), False, id="skipped: no window"),
        pytest.param(countdown(NOW + MINUTE, quiet=True), True, id="a quiet one is on screen too"),
    ],
)
def test_the_app_stays_from_ten_minutes_before_until_it_is_over_or_answered(read, held):
    assert on_screen(read, NOW) is held


class Clock:
    def __init__(self):
        self.seconds = 0.0

    def monotonic(self):
        return self.seconds

    def now(self):
        return SimpleNamespace(timestamp=lambda: NOW + self.seconds)


@pytest.fixture
def clock(monkeypatch):
    made = Clock()
    monkeypatch.setattr(_meeting_hold, "SYSTEM_CLOCK", made)
    return made


def test_a_page_that_asks_every_two_seconds_reads_the_calendar_seldom(clock):
    reads = []
    hold = MeetingHold(lambda: reads.append(clock.seconds) or countdown(NOW + 11 * MINUTE))
    answers = []
    for _ in range(60):
        answers.append(hold(scaled(5)))
        clock.seconds += 2
    assert len(reads) == 6
    assert answers == [False] * 30 + [True] * 30  # its own times count between two looks


CARD = Card(id="c", shows="one", invitations=[], overlaps=0)


@pytest.mark.parametrize(
    ("read", "still"),
    [
        pytest.param(countdown(NOW + 10 * MINUTE), True, id="it counts"),
        pytest.param(countdown(NOW - 1 * MINUTE), True, id="it rings"),
        pytest.param(countdown(NOW - 3 * MINUTE), False, id="it only says how late it is"),
        pytest.param(countdown(NOW - 3 * MINUTE, next_start=NOW + 4 * MINUTE), True, id="the next one counts"),
        pytest.param(countdown(NOW, done=Done(kind="joined", at=NOW)), False, id="joined"),
        pytest.param(countdown(NOW, skip=True), False, id="skipped"),
        pytest.param(AttentionRead(), False, id="nothing"),
        pytest.param(AttentionRead(invitation=CARD), True, id="an invitation's card"),
    ],
)
def test_after_two_hours_only_what_counts_or_asks_on_the_screen_holds(read, still):
    assert counts(read, NOW) is still


def test_a_day_of_short_meetings_nobody_answers_holds_for_two_hours_and_then_only_while_one_counts(clock):
    """A meeting every 15 minutes: hz shows the next one from five minutes before it, else how late the last one is."""
    quarter = 15 * MINUTE

    def read():
        return countdown(NOW + int((clock.seconds + 5 * MINUTE) // quarter) * quarter)

    hold, free = MeetingHold(read), []
    while clock.seconds < 8 * 60 * MINUTE:
        if not hold(scaled(5)):
            free.append(clock.seconds)
        clock.seconds += 30
    assert 120 * MINUTE <= free[0] < 135 * MINUTE
    assert free[1] == free[0] + 30  # long enough for an update's countdown, too
    assert all(second % quarter >= 2 * MINUTE and second % quarter < 10 * MINUTE for second in free)


def test_a_hold_nobody_asked_about_for_a_while_does_not_count_as_a_long_one(clock):
    hold = MeetingHold(lambda: countdown(NOW + int(clock.seconds) - 3 * MINUTE))
    assert hold(scaled(5))
    clock.seconds = 5 * 60 * MINUTE
    assert hold(scaled(5))


def test_a_calendar_that_fails_leaves_what_was_known_and_never_blocks_an_update_for_good(clock):
    answers = [countdown(NOW + 5 * MINUTE), None]

    def read():
        if answers[0] is None:
            raise OSError
        return answers.pop(0)

    hold = MeetingHold(read)
    assert hold(scaled(5))
    clock.seconds = 60
    assert hold(scaled(5))  # the calendar is away, and the meeting still begins

    def broken():
        raise OSError

    assert not MeetingHold(broken)(scaled(5))


def test_a_slow_calendar_never_blocks_the_page_and_until_it_answers_the_app_stays():
    go = threading.Event()
    reads = []

    def slow():
        reads.append(1)
        assert go.wait(scaled(60))

    hold = MeetingHold(slow)
    before = SYSTEM_CLOCK.monotonic()
    assert [hold(0.01) for _ in range(5)] == [True] * 5
    assert SYSTEM_CLOCK.monotonic() - before < scaled(30)
    go.set()
    assert not hold(scaled(5))
    assert reads == [1]


def test_what_was_known_before_the_calendar_failed_never_holds_for_days(clock):
    answers = [countdown(NOW + 5 * MINUTE)]

    def read():
        if not answers:
            raise OSError
        return answers.pop()

    hold = MeetingHold(read)
    assert hold(scaled(5))
    clock.seconds = 19 * MINUTE  # 14 minutes after the start
    assert hold(scaled(5))
    for days in (1, 30):
        clock.seconds = days * 24 * 60 * MINUTE
        assert not hold(scaled(5))


def test_a_first_look_that_hangs_counts_as_failed_after_two_minutes(clock):
    never = threading.Event()
    reads = []

    def hangs():
        reads.append(1)
        never.wait()

    hold = MeetingHold(hangs)
    try:
        assert hold(0.01)
        clock.seconds = _meeting_hold.GIVE_UP - 1
        assert hold(0.01)
        clock.seconds = _meeting_hold.GIVE_UP
        assert not hold(0.01)
        assert reads == [1]  # the one that hangs is not joined by more
    finally:
        never.set()


def beside(minutes, **changes):
    """A meeting named as the next one, `minutes` from now, too far away for a countdown."""
    start = NOW + minutes * MINUTE
    return AttentionRead(coming=Running(title="next", start=start, end=start + 30 * MINUTE), **changes)


class Asleep(Clock):
    """The monotonic clock stands still while the Mac sleeps, the other one goes on."""

    def __init__(self):
        super().__init__()
        self.slept = 0.0

    def now(self):
        return SimpleNamespace(timestamp=lambda: NOW + self.seconds + self.slept)


@pytest.fixture
def asleep(monkeypatch):
    made = Asleep()
    monkeypatch.setattr(_meeting_hold, "SYSTEM_CLOCK", made)
    return made


def test_who_comes_back_minutes_before_a_meeting_keeps_the_app(asleep):
    """Seconds on the Mac's own clock after the last look, and a night later."""
    answers = [AttentionRead(), countdown(NOW + 8 * 60 * MINUTE + 5 * MINUTE)]
    hold = MeetingHold(lambda: answers.pop(0))
    assert not hold(scaled(5))
    asleep.slept = 8 * 60 * MINUTE
    asleep.seconds = 3
    assert hold(scaled(5))
    assert answers == []


def test_after_a_night_the_app_stays_until_the_calendar_was_read_again(asleep):
    go, reads = threading.Event(), []

    def slow():
        reads.append(1)
        if len(reads) > 1:
            assert go.wait(scaled(5))
        return AttentionRead()

    hold = MeetingHold(slow)
    assert not hold(scaled(5))
    asleep.slept = 8 * 60 * MINUTE
    assert [hold(0.01) for _ in range(3)] == [True] * 3
    asleep.seconds = _meeting_hold.GIVE_UP
    assert not hold(0.01)  # and no longer than for a first look
    go.set()
    assert reads == [1, 1]


@pytest.mark.parametrize(("minutes", "held"), [(20, False), (14, True)])
def test_a_page_that_wakes_every_few_minutes_goes_by_what_the_last_look_named(asleep, minutes, held):
    """Behind a locked screen it asks for seconds every five minutes; a slow calendar must not hold it for good."""
    go, reads = threading.Event(), []

    def slow():
        reads.append(1)
        if len(reads) > 1:
            assert go.wait(scaled(5))
        return beside(minutes)

    hold = MeetingHold(slow)
    assert not hold(scaled(5))
    asleep.slept = 5 * MINUTE
    assert hold(0.01) is held
    go.set()


def test_a_running_meeting_named_a_while_ago_ends_soon():
    running = AttentionRead(running=Running(title="now", start=NOW - 30 * MINUTE, end=NOW + 9 * MINUTE))
    assert on_screen(running, NOW, NOW - 5 * MINUTE)
    assert not on_screen(running, NOW, NOW)  # just looked: there is no countdown for its end
    skipped = countdown(NOW + 9 * MINUTE, skip=True).model_copy(update={"coming": beside(9).coming})
    assert not on_screen(skipped, NOW, NOW - 5 * MINUTE)


def test_a_long_way_keeps_the_app_from_the_time_to_leave():
    start = NOW + 40 * MINUTE
    assert on_screen(countdown(start, next_start=start, go_at=NOW + 5 * MINUTE), NOW)
    assert on_screen(countdown(start, next_start=start, go_at=NOW - 20 * MINUTE), NOW)
    assert not on_screen(countdown(start, next_start=start, go_at=NOW + 11 * MINUTE), NOW)
