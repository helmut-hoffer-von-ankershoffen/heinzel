"""What extending a running meeting also does for others: whom Slack tells and which occurrences move (ADR 0185)."""

from datetime import UTC, datetime, timedelta

import pytest

from heinzel import Event, EventChange, HeinzelError
from heinzel.modules.org._extend_followup import Extension, LateNotice, Move, Plan, carry_out, plan, selves

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
ME = "me@example.com"


def meeting(  # noqa: PLR0913 - one keyword per part of a test meeting
    id: str,  # noqa: A002 - the field's name
    title: str,
    start: int,
    end: int,
    *,
    mine: bool = False,
    organizer: str | None = "ada@example.com",
    guests: tuple[tuple[str, str], ...] = (),
) -> Event:
    """A meeting from `start` to `end` minutes after `NOW`; `guests` are (email, response)."""
    return Event.model_validate(
        {
            "id": id,
            "title": title,
            "start": NOW + timedelta(minutes=start),
            "end": NOW + timedelta(minutes=end),
            "organizer": {"email": ME if mine else organizer, "name": "Organizer"},
            "organized_by_user": mine,
            "response": "accepted",
            "attendees": [{"email": email, "response": response} for email, response in guests],
        }
    )


RUNNING = meeting("x1", "Standup", -25, 5, guests=((ME, "accepted"), ("bo@example.com", "accepted")))


def extended(*events: Event, by: int = 10, running: Event = RUNNING) -> Extension:
    until = max(running.end, NOW) + timedelta(minutes=by)
    return Extension(running=running, until=until, events=[running, *events], following=events[0] if events else None)


def test_the_next_meetings_organizer_hears_how_late_you_will_be():
    review = meeting("y1", "Design review", 5, 35, guests=((ME, "accepted"), ("cy@example.com", "accepted")))

    work = plan(extended(review), notify=True, move=False, me=selves([], ME))

    assert work.notice == LateNotice(to="ada@example.com", text="I'm running 10 min late for Design review.")


def test_a_next_meeting_you_organize_tells_its_first_accepted_guest_who_isnt_you():
    review = meeting(
        "y1",
        "Design review",
        8,
        38,
        mine=True,
        guests=((ME, "accepted"), ("dee@example.com", "declined"), ("eve@example.com", "tentative"),
                ("fay@example.com", "accepted"), ("gus@example.com", "accepted")),
    )  # fmt: skip

    work = plan(extended(review, by=4), notify=True, move=False, me=selves([], None))

    assert work.notice is not None
    assert work.notice.to == "fay@example.com"  # you are known as its organizer even without a profile email
    assert work.notice.text == "I'm running 1 min late for Design review."  # 9 min past 10:00, ends 10:09


@pytest.mark.parametrize(
    ("events", "by", "why"),
    [
        ((), 10, "no next meeting"),
        ((meeting("y1", "Later", 20, 50),), 10, "not late for the next meeting"),
        ((meeting("y1", "Alone", 5, 35, mine=True, guests=((ME, "accepted"), ("hal@example.com", "pending"))),), 10,
         "nobody else accepted the next meeting you organize"),
        ((meeting("y1", "Nameless", 5, 35, organizer=None),), 10, "the next meeting's organizer has no address"),
    ],
)  # fmt: skip
def test_nobody_qualifies_sends_nothing_and_says_why(events, by, why):
    work = plan(extended(*events, by=by), notify=True, move=False, me=selves([], ME))

    assert work.notice is None
    assert work.notice_skipped == why


def test_with_both_switches_off_nothing_is_planned():
    review = meeting("y1", "Design review", 5, 35, mine=True, guests=((ME, "accepted"), ("cy@example.com", "accepted")))
    mine = meeting("x1", "Standup", -25, 5, mine=True, guests=((ME, "accepted"), ("bo@example.com", "accepted")))

    assert plan(extended(review, running=mine), notify=False, move=False, me=frozenset({ME})) == Plan()


def test_meetings_you_organize_move_the_running_end_and_the_next_start():
    mine = meeting("x1", "Standup", -25, 5, mine=True)
    review = meeting("y1", "Design review", 5, 35, mine=True)

    work = plan(extended(review, running=mine), notify=False, move=True, me=frozenset({ME}))

    until = NOW + timedelta(minutes=15)
    assert work.moves == [
        Move(event="x1", change=EventChange(end=until), which="running"),
        Move(event="y1", change=EventChange(start=until, end=review.end), which="next"),
    ]
    assert work.moves_skipped == []


def test_meetings_you_dont_organize_are_never_touched():
    review = meeting("y1", "Design review", 5, 35)

    work = plan(extended(review), notify=False, move=True, me=frozenset({ME}))

    assert work.moves == []
    assert work.moves_skipped == ["you don't organize the running meeting", "you don't organize the next meeting"]


def test_a_next_meeting_with_no_time_left_is_left_as_it_is():
    mine = meeting("x1", "Standup", -25, 5, mine=True)
    short = meeting("y1", "Quick sync", 5, 10, mine=True)

    work = plan(extended(short, running=mine), notify=False, move=True, me=frozenset({ME}))

    assert [move.which for move in work.moves] == ["running"]
    assert work.moves_skipped == ["the next meeting would have no time left"]


def test_only_the_occurrence_of_a_recurring_meeting_moves():
    occurrence = meeting("weekly_20261208T092500Z", "Weekly", -25, 5, mine=True)

    work = plan(extended(running=occurrence), notify=False, move=True, me=frozenset({ME}))

    assert [move.event for move in work.moves] == ["weekly_20261208T092500Z"]  # the occurrence's id, never the series


def test_a_failed_send_or_move_is_a_notice_and_never_raises():
    work = Plan(
        notice=LateNotice(to="ada@example.com", text="I'm running 3 min late for B."),
        moves=[Move(event="x1", change=EventChange(end=NOW), which="running")],
    )
    told: list[tuple[str, str]] = []

    def refuse(to: str, text: str) -> bool:
        msg = "needs Slack app reinstall (scope users:read.email)"
        raise HeinzelError(msg)

    def broken(event: str, change: EventChange) -> object:
        raise RuntimeError

    carry_out(work, refuse, broken, lambda title, line: told.append((title, line)))

    assert told == [
        ("Slack message not sent", ("Your next meeting wasn't told you're late: needs Slack app reinstall "
         "(scope users:read.email)")),
        ("Calendar not updated", "The end wasn't moved: RuntimeError"),
    ]  # fmt: skip


def test_a_person_not_in_slack_is_said_in_a_notice():
    sent: list[tuple[str, str]] = []
    told: list[tuple[str, str]] = []

    def nobody(to: str, text: str) -> None:
        sent.append((to, text))

    carry_out(Plan(notice=LateNotice(to="zed@example.com", text="t")), nobody, None, lambda *a: told.append(a))

    assert sent == [("zed@example.com", "t")]
    assert [title for title, _ in told] == ["Message not sent"]


def test_no_address_stands_in_a_notice_about_a_message_that_failed():
    told: list[tuple[str, str]] = []

    def refuses(*_):
        msg = "Slack has no <guest@example.com>, ask an admin"
        raise HeinzelError(msg)

    work = Plan(notice=LateNotice(to="guest@example.com", text="t"))
    carry_out(work, refuses, None, lambda *said: told.append(said))
    assert told == [
        ("Slack message not sent", "Your next meeting wasn't told you're late: Slack has no <(address)>, ask an admin")
    ]
