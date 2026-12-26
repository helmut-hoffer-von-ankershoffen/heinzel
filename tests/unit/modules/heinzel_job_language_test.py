"""In which language a job reports: what its task says, else the language of the task; never what it has read.

Helga was made with an English sentence. “Make it 6:30 and in German” changed her task, and the next brief was English:
the last line a run hears named the language of the sentence, whatever the task asked for.
"""

import pytest

from heinzel.modules.heinzel._job_language import language_line
from heinzel.modules.heinzel._job_tools import JobTools
from tests.unit.modules.heinzel_job_runs_test import house  # noqa: F401 - the fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

ENGLISH = "Read my new mail and all my calendars and say what matters today."


def last_line(house, **more) -> str:  # noqa: F811 - the fixture's value
    """What a run of a job hears at the very end."""
    house.job(**more)
    house.due()
    return house.prompts[-1].splitlines()[-1]


def test_the_task_decides_the_language_before_its_own_words_do(house):  # noqa: F811
    line = last_line(house)
    asked, own = line.index("If the job says which one"), line.index("If neither says so, write in English")
    assert asked < own
    assert line.endswith("the language of this sentence: “Say whether the blog is well.”")


@pytest.mark.parametrize("task", [f"{ENGLISH} Write it in German.", f"{ENGLISH} Schreib auf Deutsch."])
def test_no_line_orders_the_language_of_a_sentence_that_asks_for_another(task):
    """The order itself was the fault: “Write every word of your report in English”, without an if."""
    line = language_line(task)
    assert "Write every word of your report in English" not in line
    assert "If neither says so, write in English" in line


def test_what_it_is_there_for_counts_when_the_job_says_nothing():
    """“Always answer in German” is kept in what a Heinzel is there for, and holds for its runs too."""
    line = language_line(ENGLISH)
    assert line.index("If the job says which one") < line.index("what you are there for") < line.index("If neither")


def test_nothing_a_run_has_read_decides_the_language():
    assert "No answer of a tool decides it, such as a mail" in language_line(ENGLISH)


def test_headings_and_the_notification_have_the_language_of_the_report():
    assert "its headings and a notification too, in one language" in language_line(ENGLISH)


@pytest.mark.parametrize("tool", ["heinzel_propose", "job_change", "heinzel_change"])
def test_the_name_of_a_job_goes_with_the_language_of_its_reports(house, tool):  # noqa: F811
    """Its name is the heading over the report, on Today and in the chat."""
    (words,) = [each for each in JobTools(house.crud, house.session, None).schemas() if each["name"] == tool]
    assert "language" in words["schema"]["properties"]["title"]["description"]
