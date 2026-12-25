"""What a Heinzel is told about how to answer: true about what it can do, as long as asked, and “du” in German."""

import pytest

from heinzel.modules.heinzel._answer_words import ANSWERING, DU
from tests.unit.modules.heinzel_job_runs_test import House, chat

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


def test_the_chat_hears_all_of_it_and_a_run_how_to_say_you(tmp_path):
    house = House(tmp_path)
    house.job()
    house.due()
    assert DU.strip() in house.instructions
    assert ANSWERING not in house.instructions  # nobody asks a run anything, and it can change nothing
    with house.user.local("cli"):
        chat(house)
    assert ANSWERING in house.instructions
