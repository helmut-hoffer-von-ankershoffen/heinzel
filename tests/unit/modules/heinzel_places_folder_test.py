"""A run in a folder hears both clocks and no town: what is said there can go anywhere (ADR 0224, 0251)."""

import pytest

from tests.unit.modules.heinzel_job_folder_runs_test import garden, one  # noqa: F401 - fixture
from tests.unit.modules.heinzel_places_kept_test import WORDS, profile, two_places  # noqa: F401 - fixture
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits"), on_a_mac]


def test_a_run_in_a_folder_hears_the_clocks_and_no_town(garden):  # noqa: F811
    profile(garden.kernel)
    garden.garden()
    run = garden.go(one("true"))
    assert run.outcome == "done"
    said = garden.prompts[-1] + garden.instructions
    assert "YOUR PERSON's clock: " in said
    for word in ("Lisbon", "Madrid", "iPhone", WORDS):
        assert word not in said
