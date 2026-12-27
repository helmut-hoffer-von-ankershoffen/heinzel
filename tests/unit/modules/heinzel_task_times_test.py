"""What a job does says no time of its own: hz knows when it runs. Everything in here is made up."""

import pytest

from heinzel.modules.heinzel._job_models import JobWhen
from heinzel.modules.heinzel._task_times import without_times

pytestmark = pytest.mark.unit

SUNDAY = JobWhen(times=["18:00"], days=["sun"])
DAILY = JobWhen(times=["07:00"])
HOURLY = JobWhen(every_minutes=60)


@pytest.mark.parametrize(
    ("when", "task", "left"),
    [
        (SUNDAY, "Every Sunday at 18:00, ask Mira whether she needs a lift.", "Ask Mira whether she needs a lift."),
        (SUNDAY, "Ask Mira every Sunday at 6 pm whether she needs a lift.", "Ask Mira whether she needs a lift."),
        (SUNDAY, "On Sundays, water the ferns.", "Water the ferns."),
        (SUNDAY, "Jeden Sonntag um 18 Uhr: gieß die Farne.", "Gieß die Farne."),
        (DAILY, "Send me a brief at 07:00 every day.", "Send me a brief."),
        (DAILY, "Look at my mail. Every morning at 7:00 say what is new.", "Look at my mail. Say what is new."),
        (DAILY, "Send me one joke every day.", "Send me one joke."),
        (DAILY, "At 7:00, send me one joke.", "Send me one joke."),
        (HOURLY, "Every hour, say the time.", "Say the time."),
        (JobWhen(every_minutes=120), "Say the time every 2 hours.", "Say the time."),
        (JobWhen(times=["08:00"], days=["mon", "tue", "wed", "thu", "fri"]), "On weekdays at 8, wake me.", "Wake me."),
    ],
)
def test_its_own_times_go(when, task, left):
    assert without_times(task, when) == left
    assert without_times(left, when) == left


@pytest.mark.parametrize(
    ("when", "task"),
    [
        (SUNDAY, "Say that the train leaves at 18:05."),
        (SUNDAY, "Ask whether Monday at 18:30 suits her."),
        (SUNDAY, "Say what happened on Friday."),
        (DAILY, "Say what I did every day last week."),
        (DAILY, "Tell me which shops open at 8."),
        (DAILY, "Say whether the bus at 7:00 is late."),
        (DAILY, "Look for the film “Every Day”."),
        (HOURLY, "Say how many steps I took every hour yesterday."),
        (JobWhen(), "Remind me every Sunday."),
        (DAILY, "Every day at 7:00."),
    ],
)
def test_every_other_time_stays(when, task):
    assert without_times(task, when) == task


def test_the_time_it_was_moved_from_goes_wherever_it_stands():
    assert without_times("Send me one joke at 7:00.", JobWhen(times=["07:30"]), DAILY) == "Send me one joke."
    later = JobWhen(times=["18:30"], days=["sun"])
    assert without_times("Every Sunday at 18:00, ask Mira.", later, SUNDAY) == "Ask Mira."
