"""The calendar's own web address in the agenda and the week: present, absent, raising, and only https (ADR 0028)."""

from datetime import UTC, date, datetime

import pytest

from heinzel import CalendarWeb, Event, HeinzelError, NotSupportedError, Window
from heinzel.modules.org._agenda import read_agenda, read_week

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)  # a Wednesday


class Bindings:
    def serves(self, requirement: object) -> tuple[str | None, str | None]:
        return "diary", None

    def bound(self, capability: str) -> str | None:
        return "diary"

    def command(self, capability: str) -> str:
        return "hz setup"

    def fix(self, capability: str) -> str:
        return "hz setup"


class Plain:
    def events(self, window: Window) -> list[Event]:
        return []


class WithWeb(Plain):
    def web(self, days: list[date]) -> CalendarWeb | None:
        return CalendarWeb(
            label="Diary",
            week="https://diary.example.com/week",
            days={day: f"https://diary.example.com/{day}" for day in days}
            | {date(2026, 12, 1): "http://x.example.com"},
        )


class Raising(Plain):
    def __init__(self, error: Exception) -> None:
        self.error = error

    def web(self, days: list[date]) -> CalendarWeb | None:
        raise self.error


class Insecure(Plain):
    def web(self, days: list[date]) -> CalendarWeb | None:
        return CalendarWeb(label="Diary", week="http://diary.example.com/week", days={})


def week(calendar: object):
    return read_week(calendar, Bindings(), NOW, 0)  # type: ignore[arg-type]


def test_the_week_and_the_agenda_carry_the_web_address_when_the_adapter_has_one() -> None:
    found = week(WithWeb())
    assert found.web is not None
    assert (found.web.label, found.web.week) == ("Diary", "https://diary.example.com/week")
    assert sorted(found.web.days) == [date(2026, 12, 7) + (date(2026, 12, 8) - date(2026, 12, 7)) * n for n in range(7)]
    agenda = read_agenda(WithWeb(), Bindings(), NOW)  # type: ignore[arg-type]
    assert (agenda.web_label, agenda.web_today) == ("Diary", "https://diary.example.com/2026-12-09")


def test_an_adapter_without_web_is_asked_nothing() -> None:
    assert week(Plain()).web is None
    agenda = read_agenda(Plain(), Bindings(), NOW)  # type: ignore[arg-type]
    assert (agenda.web_label, agenda.web_today) == (None, None)


@pytest.mark.parametrize("error", [HeinzelError("no"), NotSupportedError("calendar", "web"), RuntimeError("boom")])
def test_a_raising_adapter_gives_none_and_the_week_still_reads(error: Exception) -> None:
    found = week(Raising(error))
    assert found.web is None
    assert found.problem is None


def test_only_https_addresses_pass() -> None:
    assert week(Insecure()).web is None
    found = week(WithWeb())
    assert found.web is not None
    assert date(2026, 12, 1) not in found.web.days
