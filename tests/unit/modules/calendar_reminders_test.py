"""Calendar reminder boundary and identity planning."""

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from heinzel import Event
from heinzel.kernel._calendar_reminders import plan

pytestmark = pytest.mark.unit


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


class Reminded:
    """The real store and planner with a clock to set, and one look every time it is asked."""

    def __init__(self, settings, *events, now):
        self.settings, self.events, self.now = settings, events, now
        self.restart()

    def restart(self):
        from heinzel.kernel._calendar_reminders import agenda_plan
        from heinzel.modules.system.notify import NotifyService, NotifySettings

        chosen = NotifySettings(calendar=True, native=False, working_hours=False)
        self.service = NotifyService(self.settings, chosen, {}, clock=lambda: self.now)
        self.service.calendar_valid = lambda now: {
            item.key for item in agenda_plan(self.agenda(), now) if item.due <= now < item.expires
        }

    def agenda(self):
        from heinzel.modules.org._agenda import Agenda

        on = [e for e in self.events if e.start <= self.now < e.end]
        later = [e for e in self.events if e.start > self.now]
        return Agenda(now=self.now, current=max(on, key=lambda e: (e.start, e.id), default=None),
                      next=min(later, key=lambda e: (e.start, e.id), default=None), calendar="fixture")  # fmt: skip

    def looks(self, now):
        """The titles that pop up when hz looks at `now`, as the app claims them."""
        from heinzel import Delivery
        from heinzel.kernel._calendar_reminders import cycle

        self.now = now
        cycle(self.agenda, self.service, now, enabled=True, clock=lambda: self.now)
        shown = self.service.deliver([notice.id for notice in self.service.due()], Delivery.WEB)
        return [notice.title for notice in shown]


START = datetime(2026, 12, 23, 10, tzinfo=UTC)
SOON, BEGUN = "Meeting starts soon", "Meeting has started"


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


@pytest.mark.parametrize(("woke", "said"), [(0, [BEGUN]), (3, [BEGUN]), (9, [BEGUN]), (10, []), (40, [])])
def test_a_mac_that_slept_through_the_start_says_so_once(settings, woke, said):
    hz = Reminded(settings, event("meeting", START, START + minutes(60)), now=START - minutes(20))
    assert hz.looks(START - minutes(10)) == []
    assert hz.looks(START + minutes(woke)) == said
    assert hz.looks(START + minutes(woke) + timedelta(seconds=30)) == []


def test_a_meeting_beside_the_one_that_was_reminded_of_is_not_said_late(settings):
    both = [event(name, START, START + minutes(60)) for name in ("one", "two")]
    hz = Reminded(settings, *both, now=START - minutes(6))
    assert hz.looks(START - minutes(5)) == [SOON]
    assert hz.looks(START + minutes(1)) == []


def test_a_short_meeting_slept_through_is_over(settings):
    hz = Reminded(settings, event("short", START, START + minutes(3)), now=START - minutes(20))
    assert hz.looks(START + minutes(3)) == []
