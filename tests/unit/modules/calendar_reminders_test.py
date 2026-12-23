"""Calendar reminder boundary and identity planning."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from heinzel import CalendarSource, Delivery, Event, HeinzelError, Participant
from heinzel.kernel._calendar_reminders import plan

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


def event(name, start, end, **fields):
    return Event(id=name, title=name, start=start, end=end, **fields)


def test_current_and_next_ignore_cancelled_all_day_declined_and_choose_overlaps():
    now = datetime(2026, 10, 21, 10, tzinfo=UTC)
    events = [
        event("earlier", now - timedelta(hours=1), now + timedelta(minutes=10)),
        event("current", now - timedelta(minutes=1), now + timedelta(minutes=7)),
        event("next", now + timedelta(minutes=8), now + timedelta(hours=1)),
        event("cancelled", now + timedelta(minutes=1), now + timedelta(hours=1), status="cancelled"),
        event("declined", now + timedelta(minutes=2), now + timedelta(hours=1), response="declined"),
        event("all day", now, now + timedelta(days=1), all_day=True),
    ]
    current, upcoming = plan(events, now)
    assert (current.title, current.kind, current.due, current.expires) == (
        "current",
        "end",
        now + timedelta(minutes=2),
        now + timedelta(minutes=7),
    )
    assert (upcoming.title, upcoming.kind, upcoming.due) == ("next", "start", now + timedelta(minutes=3))
    assert plan(list(reversed(events)), now) == [current, upcoming]


def test_moving_changes_key_and_daylight_saving_uses_actual_instant():
    zone = ZoneInfo("Europe/Berlin")
    now = datetime(2026, 10, 25, 0, 55, tzinfo=UTC)
    start = datetime(2026, 10, 25, 2, 3, tzinfo=zone, fold=1)
    entry = event("meeting", start, start + timedelta(hours=1))
    original = plan([entry], now)[0]
    assert original.due == datetime(2026, 10, 25, 0, 58, tzinfo=UTC)
    moved = event("meeting", start + timedelta(minutes=1), start + timedelta(hours=1))
    assert plan([moved], now)[0].key != original.key
    extended = event("meeting", start, start + timedelta(hours=2))
    assert plan([extended], now)[0].key == original.key
    assert plan([entry.model_copy(update={"status": "cancelled"})], now) == []


def test_provider_refresh_consent_dedup_and_withdrawal(settings):
    from heinzel import NoticeKind
    from heinzel.kernel._calendar_reminders import agenda_plan, cycle
    from heinzel.modules.org._agenda import Agenda
    from heinzel.modules.system.notify import NotifyService, NotifySettings

    class Clock:
        now = datetime(2026, 10, 21, 10, tzinfo=UTC)

        def __call__(self):
            return self.now

    clock = Clock()
    start = clock.now + timedelta(minutes=6)
    meeting = event("meeting", start, start + timedelta(hours=1))
    agenda = Agenda(now=clock.now, next=meeting, calendar="fixture")
    reads = []

    def read():
        reads.append(1)
        return agenda

    service = NotifyService(settings, NotifySettings(calendar=True, native=False, working_hours=False), {}, clock=clock)
    service.calendar_valid = lambda now: {item.key for item in agenda_plan(read(), now)}
    assert cycle(read, service, clock.now, enabled=False) == timedelta(seconds=30)
    assert reads == []
    assert cycle(read, service, clock.now, enabled=True) == timedelta(seconds=30)
    clock.now += timedelta(minutes=1)
    cycle(read, service, clock.now, enabled=True)
    assert len(service.due()) == 1
    restarted = NotifyService(
        settings, NotifySettings(calendar=True, native=False, working_hours=False), {}, clock=clock
    )
    restarted.calendar_valid = service.calendar_valid
    cycle(read, restarted, clock.now, enabled=True)
    assert len(restarted.recent()) == 1
    assert restarted.recent()[0].kind is NoticeKind.CALENDAR
    agenda = Agenda(now=clock.now, calendar="fixture", next=meeting.model_copy(update={"status": "cancelled"}))
    assert restarted.due() == []
    cycle(read, restarted, clock.now, enabled=True)
    assert restarted.recent()[0].held == "withdrawn"


@pytest.fixture(autouse=True)
def verified_calendar_installation(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from heinzel.modules.org import _reminder_service

    prefix = tmp_path / "verified-tools/heinzel"
    prefix.mkdir(parents=True)
    monkeypatch.setattr(
        _reminder_service,
        "_installation",
        lambda: SimpleNamespace(
            prefix=prefix,
            startup_state_matches=lambda: True,
        ),
    )


@pytest.mark.parametrize("platform", ["darwin", "linux"])
def test_service_install_and_uninstall_are_isolated_and_refuse_foreign_units(tmp_path, monkeypatch, platform):
    import subprocess
    from types import SimpleNamespace

    from heinzel import HeinzelError
    from heinzel.modules.org import _reminder_service as service

    path = service.path_for(platform, tmp_path)
    executable = tmp_path / "hz"
    commands = []
    monkeypatch.setattr(service, "sys", SimpleNamespace(platform=platform))
    monkeypatch.setattr(service, "path_for", lambda *_: path)
    monkeypatch.setattr(service, "_shim", lambda: executable)

    def run(command):
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, "state = running", "")

    monkeypatch.setattr(service, "_run", run)
    assert "installed" in service.install()
    assert path.read_text() == service.definition(platform, executable)
    assert "already running" in service.install()
    assert "removed" in service.uninstall()
    assert not path.exists()
    path.write_text("foreign unit")
    with pytest.raises(HeinzelError):
        service.uninstall()
    assert path.read_text() == "foreign unit"
    assert commands


def test_supervised_worker_waits_for_exact_deadline_and_rechecks_consent(settings):
    from heinzel import NoticeKind
    from heinzel.kernel._calendar_reminders import agenda_plan
    from heinzel.modules.org._agenda import Agenda
    from heinzel.modules.org._reminder_worker import run
    from heinzel.modules.system.notify import NotifyService, NotifySettings

    base = datetime(2026, 10, 21, 10, tzinfo=UTC)
    elapsed = 0.0
    reads = []
    start = base + timedelta(minutes=5, seconds=17)
    meeting = event("fixture", start, start + timedelta(minutes=30))
    service = NotifyService(
        settings,
        NotifySettings(calendar=True, native=False, working_hours=False),
        {},
        clock=lambda: base + timedelta(seconds=elapsed),
    )

    def read():
        reads.append(elapsed)
        return Agenda(now=base + timedelta(seconds=elapsed), next=meeting, calendar="fixture")

    service.calendar_valid = lambda now: {item.key for item in agenda_plan(read(), now)}

    def sleep(seconds):
        nonlocal elapsed
        elapsed += seconds

    run(read, service, monotonic=lambda: elapsed, sleep=sleep, clock=lambda: base + timedelta(seconds=elapsed))
    [notice] = service.recent()
    assert notice.kind is NoticeKind.CALENDAR
    assert notice.at == base + timedelta(seconds=17)
    assert 17 in reads


def test_worker_hands_one_valid_reminder_to_the_native_notifier(settings, monkeypatch):
    from unittest.mock import Mock

    from heinzel.kernel._calendar_reminders import agenda_plan, cycle
    from heinzel.modules.org._agenda import Agenda
    from heinzel.modules.system.notify import NotifyService, NotifySettings
    from heinzel.modules.system.notify._native import Native

    now = datetime(2026, 10, 21, 10, tzinfo=UTC)
    meeting = event("fixture", now + timedelta(minutes=5), now + timedelta(minutes=30))
    agenda = Agenda(now=now, next=meeting, calendar="fixture")
    native = Mock(spec=Native)
    native.name = "fixture"
    native.clicks = False
    native.post.return_value = None
    service = NotifyService(
        settings, NotifySettings(calendar=True, working_hours=False), {}, clock=lambda: now, notifier=native
    )
    service.calendar_valid = lambda instant: {item.key for item in agenda_plan(agenda, instant)}
    monkeypatch.setattr(service, "_end_leftover_instances", lambda: None)
    cycle(lambda: agenda, service, now, enabled=True)
    cycle(lambda: agenda, service, now, enabled=True)
    assert native.post.call_count == 1
    assert native.post.call_args.args[0] == "Meeting starts soon"


class Diary:
    """Two calendars, `mine` and `team`, each of which can fail."""

    def __init__(self):
        self.held, self.failing, self.found = {}, set(), []

    def calendars(self):
        return [CalendarSource(id=name, title=name, primary=name == "mine") for name in ("mine", "team")]

    def events_for(self, calendar, window):
        if calendar in self.failing:
            msg = "this calendar does not answer"
            raise HeinzelError(msg)
        return [
            e
            for e in self.found
            if self.held.get(e.id, "mine") == calendar and e.end > window.since and e.start < window.until
        ]


class Reminded:
    """The real reads, store, planner and last look with a clock to set, and one look every time it is asked."""

    def __init__(self, settings, *events, now):
        self.settings, self.events, self.now, self.enabled = settings, list(events), now, True
        self.diary, self.online = Diary(), True
        self.restart()

    def restart(self):
        from heinzel.kernel._calendar_reminders import agenda_plan
        from heinzel.modules.org._reminder_looks import LastLook
        from heinzel.modules.org._steady import LastGood
        from heinzel.modules.system.notify import NotifyService, NotifySettings

        chosen = NotifySettings(calendar=True, native=False, working_hours=False)
        self.service = NotifyService(self.settings, chosen, {}, clock=lambda: self.now)
        self.service.installed = lambda: "0"  # asked for each notice at each look: half the time of these tests
        self.service.calendar_valid = lambda now: {
            item.key for item in agenda_plan(self.agenda(), now) if item.due <= now < item.expires
        }
        self.last = LastLook(self.settings.state_dir)
        self.good = LastGood(lambda: self.settings.state_dir / "kept")

    def agenda(self):
        from unittest.mock import Mock, patch

        from heinzel.modules.org import _attention_service, _reminder_reads
        from heinzel.modules.org._agenda import read_agenda
        from heinzel.modules.org._reminder_looks import Outages

        self.diary.found = self.events
        bindings = Mock()
        bindings.serves.return_value = ("fixture", None)

        def known():
            with patch.object(_attention_service, "clock", lambda: self.now):
                found = _attention_service.read_events(self.diary, bindings, None, "UTC", self.good)
            with patch.object(_reminder_reads, "online", lambda: self.online):
                return _reminder_reads.around(found, self.good, self.now, (9, 18), Outages(self.settings.state_dir))

        return read_agenda(self.diary, bindings, self.now, None, known)

    def looks(self, now):
        """The titles that pop up when hz looks at `now`, as the app claims them."""
        from heinzel.kernel._calendar_reminders import cycle

        self.now = now
        cycle(self.agenda, self.service, now, enabled=self.enabled, clock=lambda: self.now, looks=self.last)
        shown = self.service.deliver([notice.id for notice in self.service.due()], Delivery.WEB)
        self.said = [f"{notice.title} | {notice.body}" for notice in shown]
        return [notice.title for notice in shown]

    def awake(self, start, end, *, lines=False, every=1):
        """What pops up while hz looks `every` half minutes from minute `start` to `end`; with `lines`, all of it."""
        found = []
        for half in range(int(start * 2), int(end * 2) + 1, every):
            titles = self.looks(START + minutes(half / 2))
            found += self.said if lines else titles
        return found


START = datetime(2026, 12, 23, 10, tzinfo=UTC)
SOON = "Meeting starts soon"


def minutes(count):
    return timedelta(minutes=count)


@pytest.mark.parametrize("ahead", [30, 180, 24 * 60])
def test_a_reminder_told_by_a_clock_that_was_ahead_goes_again_at_its_time_and_only_once(settings, ahead):
    hz = Reminded(settings, event("meeting", START, START + minutes(60)), now=START - minutes(6))
    assert hz.looks(START - minutes(5)) == [SOON]
    assert hz.looks(START - minutes(4)) == []
    for passed in (0, 1, 2):
        assert hz.looks(START - minutes(ahead - passed)) == []
    assert hz.looks(START - minutes(5)) == [SOON]
    hz.restart()
    assert [title for passed in range(20) for title in hz.looks(START - minutes(4 - passed))] == []


@pytest.mark.parametrize("ahead", [180, 24 * 60, 366 * 24 * 60], ids=["three hours", "a day", "a year"])
def test_a_wrong_clock_silences_no_real_meeting_after_it(settings, ahead):
    """The reported case: while the clock was ahead a later meeting seemed to begin and to run."""
    wrong = event("wrong", START + minutes(ahead - 65), START + minutes(ahead - 30))
    hz = Reminded(settings, wrong, *(event(f"at {hour}", START + minutes(60 * hour), START + minutes(60 * hour + 20))
                                     for hour in (0, 24, 48)), now=START)  # fmt: skip
    hz.awake(ahead - 70, ahead - 60)
    assert [title for hour in (0, 24, 48) for title in hz.awake(60 * hour - 10, 60 * hour + 2)] == [SOON] * 3


def test_a_reminder_nobody_saw_before_the_clock_was_right_pops_up_once(settings):
    from heinzel.kernel._calendar_reminders import cycle

    hz = Reminded(settings, event("meeting", START, START + minutes(60)), now=START - minutes(5))
    cycle(hz.agenda, hz.service, hz.now, enabled=True)
    assert hz.looks(START - minutes(180)) == []
    assert hz.looks(START - minutes(5)) == [SOON]


def test_a_correction_by_a_few_minutes_or_a_new_time_zone_tells_nothing_twice(settings):
    meeting = event("meeting", START, START + minutes(60))
    hz = Reminded(settings, meeting, now=START - minutes(6))
    assert hz.looks(START - minutes(2)) == [SOON]
    assert hz.looks(START - minutes(5)) == []
    away = ZoneInfo("America/New_York")
    hz.events = [meeting.model_copy(update={"start": START.astimezone(away), "end": meeting.end.astimezone(away)})]
    assert hz.looks((START - minutes(3)).astimezone(away)) == []


def at_minutes(name, start, end, **fields):
    fields.setdefault("response", "accepted")
    others = [Participant(email="me@example.com"), Participant(email="guest@example.com")]
    return event(name, START + minutes(start), START + minutes(end), attendees=others, **fields)


@pytest.mark.parametrize(
    ("woke", "said"),
    [
        (0, ["A meeting started just now"]),
        (1, ["A meeting started 1 minute ago"]),
        (9, ["A meeting started 9 minutes ago"]),
        (10, []),
    ],
)
def test_a_start_slept_through_is_said_once_without_its_title(settings, woke, said):
    hz = Reminded(settings, at_minutes("Divorce lawyer", 0, 60), now=START)
    assert hz.awake(-21, -20) == []
    assert hz.looks(START + minutes(woke)) == said
    assert "lawyer" not in "".join(hz.said)
    hz.restart()
    assert hz.awake(woke + 0.5, 12) == []


def test_two_starts_slept_through_are_one_notice_and_one_that_is_over_is_none(settings):
    hz = Reminded(settings, at_minutes("one", 0, 60), at_minutes("two", 3, 60), at_minutes("over", 1, 4), now=START)
    hz.looks(START - minutes(20))
    assert hz.awake(6, 12) == ["2 meetings started in the last 6 minutes"]


def test_awake_no_start_is_missed_whatever_the_calendar_says_later(settings):
    """In the meeting, hz looking all the time: the start is corrected, one is added, one is invited to."""
    corrected = Reminded(settings, at_minutes("next", 0, 60), now=START)
    assert corrected.awake(-20, 6) == [SOON]
    corrected.events = [at_minutes("next", 5, 60)]
    assert corrected.awake(6.5, 14) == []
    corrected.events = [at_minutes("next", 5, 60), at_minutes("late", 12, 40, response="pending")]
    assert corrected.awake(14.5, 20) == []
    corrected.events.append(at_minutes("ad hoc", 19, 40, organized_by_user=True))
    assert corrected.awake(20.5, 30) == []
    corrected.events = [at_minutes("later", 80, 90)]
    assert corrected.awake(60.5, 64) == []
    corrected.events = [at_minutes("later", 64.25, 90)]  # moved to now, between two looks
    assert corrected.awake(64.5, 70) == []


@pytest.mark.parametrize(
    ("response", "said"),
    [("accepted", ["A meeting started 3 minutes ago"]), ("pending", []), ("tentative", [])],
)
def test_in_a_meeting_only_an_accepted_one_slept_through_is_said(settings, response, said):
    hz = Reminded(settings, at_minutes("mine", -30, 60), at_minutes("beside", 0, 30, response=response), now=START)
    assert hz.awake(-20, -6) == []
    assert hz.awake(3, 9) == said
    hz.settings.state_dir.joinpath("calendar-reminders/last-look.json").unlink()
    both = Reminded(settings, at_minutes("one", 180, 240), at_minutes("two", 183, 240, response=response), now=START)
    assert both.awake(170, 176)[:1] == [SOON]
    assert both.awake(185, 190) == [title.replace("3", "2") for title in said]


def test_a_start_corrected_on_the_way_there_is_not_said_again(settings):
    walked = Reminded(settings, at_minutes("told", 100, 160), now=START)
    assert walked.awake(90, 96) == [SOON]
    walked.events = [at_minutes("told", 105, 160), at_minutes("other", 103, 130, response="pending")]
    assert walked.awake(107, 114) == []  # the lid was closed on the way there, and the start corrected meanwhile


def test_a_meeting_added_while_the_mac_slept_has_its_own_way(settings):
    hz = Reminded(settings, now=START)
    hz.awake(-21, -20)
    hz.events = [at_minutes("ad hoc", 0, 30, organized_by_user=True), at_minutes("asked", 1, 30, response="pending")]
    assert hz.awake(3, 12) == []


def test_one_moved_to_right_after_another_while_the_mac_slept_is_said(settings):
    before = at_minutes("before", -60, 0)
    hz = Reminded(settings, before, at_minutes("next", 30, 60), now=START)
    assert hz.awake(-20, -4) == ["Meeting ends soon"]
    hz.events = [before, at_minutes("next", 0, 30)]
    assert hz.awake(3, 12) == ["A meeting started 3 minutes ago"]


def test_reminders_switched_on_in_a_meeting_say_nothing_about_its_start(settings):
    hz = Reminded(settings, at_minutes("mine", 0, 60), now=START)
    hz.looks(START - minutes(20))
    hz.enabled = False
    assert hz.looks(START - minutes(19)) == []
    hz.enabled = True
    assert hz.awake(4, 12) == []


@pytest.mark.parametrize("response", ["accepted", "pending"])
def test_a_private_title_stands_in_no_reminder(settings, response):
    hz = Reminded(settings, at_minutes("Divorce lawyer", 0, 20, private=True, response=response), now=START)
    said = []
    for minute in (-6, -5, 14, 15):
        hz.looks(START + minutes(minute))
        said += hz.said
    prefix = "Not answered: " if response == "pending" else ""
    assert said[0] == f"{SOON} | {prefix}Private meeting"
    assert "lawyer" not in "".join(said)


def outage(settings, *events, failing=("mine", "team"), **held):
    hz = Reminded(settings, *events, now=START)
    hz.diary.held = held
    assert hz.awake(-12, -6.5) == []
    hz.diary.failing = set(failing)
    return hz


@pytest.mark.parametrize("failing", [{"mine", "team"}, {"team"}], ids=["every calendar", "one of two"])
@pytest.mark.parametrize("back", [4, 11])
def test_awake_a_reminder_goes_on_from_the_last_good_read_and_says_so(settings, failing, back):
    hz = outage(settings, at_minutes("next", 0, 60), failing=failing, next="team")
    assert hz.awake(-6, back - 0.5, lines=True) == [f"{SOON} | next (as of 09:53)"]
    hz.restart()
    hz.diary.failing = set()
    assert hz.awake(back, 30) == []


@pytest.mark.parametrize("known", [True, False], ids=["read in the evening", "last read 13 hours ago"])
def test_asleep_a_start_is_said_also_while_its_calendar_fails_after_the_wake(settings, known):
    hz = Reminded(settings, at_minutes("next", 0, 60), now=START)
    hz.diary.held = {"next": "team"}
    slept = -20 if known else -13 * 60
    assert hz.awake(slept - 1, slept) == []
    hz.diary.failing = {"team"}
    said = hz.awake(3, 4.5, lines=True)
    hz.restart()
    hz.diary.failing = set()
    later = hz.awake(5, 12, lines=True)
    if known:
        assert (said, later) == (["A meeting started 3 minutes ago | Open Today to see it (as of 09:40)."], [])
    else:  # nothing is known of it any more, and the other calendar's answer forgets nothing
        assert (said, later) == ([], ["A meeting started 5 minutes ago | Open Today to see it."])


def test_one_moved_during_an_outage_reminds_once_too_much_and_then_right(settings):
    hz = outage(settings, at_minutes("moved", 0, 60), at_minutes("closer", 90, 120))
    hz.events = [at_minutes("moved", 40, 100), at_minutes("closer", 8, 30)]
    assert hz.awake(-6, 9.5) == [SOON]
    hz.diary.failing = set()
    assert hz.awake(10, 13) == ["A meeting started 2 minutes ago"]
    assert hz.awake(31, 45) == [SOON]


def test_three_hours_without_a_calendar_miss_nothing_and_are_said_once_outside_a_meeting(settings):
    first, second = at_minutes("first", 0, 30), at_minutes("second", 120, 150)
    hz = outage(settings, first, second, second="team")
    said = hz.awake(-6, 36, lines=True, every=2) + hz.awake(40, 112, lines=True, every=8)  # nothing is due in between
    said += hz.awake(114, 126, lines=True, every=2) + hz.awake(144, 174, lines=True, every=2)
    assert said == [
        f"{SOON} | first (as of 09:53)",
        "Meeting ends soon | first (as of 09:53)",
        "Your calendar can't be read since 09:53. | I go on with what I know.",
        f"{SOON} | second (as of 09:53)",
        "Meeting ends soon | second (as of 09:53)",
    ]
    hz.diary.failing = set()
    hz.restart()
    assert hz.awake(175, 185, every=2) == []


def test_an_outage_is_said_from_a_quarter_of_an_hour_on_in_working_hours_only(settings):
    hz = outage(settings, failing={"team"})
    hz.diary.found = []
    assert hz.awake(-6, 8.5) == []
    assert hz.awake(9, 12) == ["One of your calendars can't be read since 09:53."]
    evening = Reminded(settings, now=START)
    assert evening.awake(8 * 60 - 1, 8 * 60) == []
    evening.diary.failing = {"mine", "team"}
    assert evening.awake(8 * 60 + 14, 8 * 60 + 20) == []


def test_neither_a_sleep_nor_a_missing_network_counts_as_an_outage(settings):
    unread = "Your calendar can't be read since 09:53."
    hz = outage(settings)
    assert hz.awake(-6, 4) == []
    assert hz.awake(64, 68) == [], "10 minutes awake, an hour asleep, 4 minutes awake"
    hz.online = False
    assert hz.awake(68.5, 100) == []
    hz.online = True
    assert hz.awake(100.5, 110) == [unread], "the minutes from before are not forgotten"


def test_opening_the_lid_gives_no_false_alarm(settings):
    """Every hour the Mac wakes, and the first looks come before the network is really there."""
    hz = Reminded(settings, now=START)
    for hour in range(6):
        hz.diary.failing = {"mine", "team"}
        assert hz.awake(60 * hour, 60 * hour + 2) == []
        hz.diary.failing = set()
        assert hz.awake(60 * hour + 2.5, 60 * hour + 10) == []


@pytest.mark.parametrize("case", ["asleep every 10 minutes", "network drops every 12 minutes", "reads that hang"])
def test_a_real_outage_is_said_whatever_interrupts_it(settings, case):
    hz = outage(settings)
    said = []
    if case == "reads that hang":
        for look in range(60):  # 96 seconds each, and half a minute between two
            said += hz.looks(START + timedelta(seconds=126 * look))
    for half in range(2 * 60 if case != "reads that hang" else 0):
        if case == "asleep every 10 minutes" and half % 40 >= 20:
            continue
        hz.online = case != "network drops every 12 minutes" or half % 24 >= 2
        said += hz.awake(half / 2, half / 2)
    assert said == ["Your calendar can't be read since 09:53."]


def test_without_any_network_the_reminder_still_says_how_old_it_is(settings):
    hz = outage(settings, at_minutes("next", 40, 60))
    hz.online = False
    assert hz.awake(-6, 39, lines=True) == [f"{SOON} | next (as of 09:53)"]


def test_two_processes_with_a_read_of_their_own_say_an_outage_once(settings):
    from heinzel.services.core._calendar_reminders import say_unread

    web, daemon = (Reminded(settings, now=START) for _ in range(2))
    web.looks(START - minutes(1))
    daemon.looks(START - timedelta(seconds=43))
    said = []
    for second in range(0, 90 * 60, 30):
        hz = daemon if second % 60 else web
        hz.diary.failing, hz.now = {"mine", "team"}, START + timedelta(seconds=second)
        say_unread(hz.agenda().around, hz.service, hz.now)
        said += [n.title for n in hz.service.deliver([n.id for n in hz.service.due()], Delivery.WEB)]
    assert said == ["Your calendar can't be read since 09:59."]


def test_a_calendar_that_comes_and_goes_is_said_at_most_once_an_hour(settings):
    hz = Reminded(settings, now=START)
    said = []
    for minute in range(110):
        hz.diary.failing = {"mine", "team"} if minute % 18 else set()
        said += hz.awake(minute, minute)
    assert len(said) == 2


def test_a_calendar_that_failed_for_long_hides_no_new_outage(settings):
    """`mine` was read 13 hours ago; now `team`, which holds the next meeting, fails too."""
    hz = Reminded(settings, at_minutes("next", 30, 60), now=START)
    hz.diary.held = {"next": "team"}
    hz.looks(START - minutes(13 * 60))
    hz.diary.failing = {"mine"}
    assert hz.awake(-1, 0) == []
    hz.diary.failing = {"mine", "team"}
    assert hz.awake(0.5, 26, lines=True) == [
        "Your calendar can't be read since 10:00. | I go on with what I know.",
        f"{SOON} | next (as of 10:00)",
    ]


def test_the_agenda_of_an_older_hz_in_memory_still_gives_reminders_and_cards():
    """A server of rc38 whose files were replaced has the new code read its own old `Agenda`, which has no `around`."""
    from types import SimpleNamespace

    from heinzel.modules.org._meeting_beside import _unread
    from heinzel.services.core._calendar_reminders import _around

    old = SimpleNamespace(current=None, asked=None, next=at_minutes("next", 30, 60), calendar="fixture")
    assert _unread(old) is None
    assert [found.id for found in _around(old).events] == ["next"]
