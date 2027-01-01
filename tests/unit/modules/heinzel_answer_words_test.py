"""What a Heinzel is told about how to answer: true about what it can do, as long as asked, and “du” in German."""

import re
from pathlib import Path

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


def test_the_chat_draws_every_block_the_instructions_name():
    widgets = (Path(__file__).parents[3] / "web" / "src" / "chat" / "answer" / "Widgets.tsx").read_text("utf-8")
    drawn = widgets[widgets.index("export const FENCES") :]
    named = re.findall(r"```(\w+)", ANSWERING)
    assert named == ["draft", "chart", "bars", "mermaid"]
    assert all(f"{name}: " in drawn for name in named[:3])


def test_every_kind_of_diagram_the_instructions_name_is_drawn_in_a_browser():
    web = Path(__file__).parents[3] / "web"
    assert '=== "mermaid"' in (web / "src" / "components" / "Prose.tsx").read_text("utf-8")
    kinds = (web / "src" / "test" / "diagramKinds.ts").read_text("utf-8")  # tests/e2e/web_diagrams_test.py draws these
    named = ANSWERING.partition("```mermaid, also in a note or a .md file: ")[2].partition(".")[0]
    told = re.findall(r"\w+", named.replace(" or ", ", "))
    assert len(told) == 10
    assert all(kinds.count(f"\n  {kind if kind == 'gitGraph' else kind.lower()}: `") == 2 for kind in told)


def test_what_a_connected_server_read_is_drawn_at_once():
    """Told only after a widget had failed, a small model gave a list instead of the chart it was asked for."""
    drawn = ANSWERING.partition("Only a server they connected can't feed a widget: ")[2]
    assert drawn.startswith("draw what you read there at once in a block")


def test_a_visual_on_today_uses_the_numbers_the_job_can_really_send(tmp_path):
    """A notice loses line breaks on its way to Today. Its first sentence also makes sense on its own."""
    house = House(tmp_path)
    house.job(task="Warn me above 76 °C.")
    house.steps = [("job_tell", {"text": "CPU 83 °C · Limit 76 °C.\nFan at 63%."})]
    house.due()
    assert "CPU" in house.instructions
    assert "Limit" in house.instructions
    assert "job_tell" in house.offered
    assert house.notices.sent == [("Look after my blog", "CPU 83 °C · Limit 76 °C. Fan at 63%.")]
    assert "widget" not in house.offered


@pytest.mark.parametrize("tell", ["every-time", "never"])
def test_a_report_can_show_a_measurement_without_gaining_a_notice_tool(tmp_path, tell):
    house = House(tmp_path)
    house.job(today=True, tell=tell, task="Show the temperature if known.")
    house.due()
    assert "job_tell" not in house.offered
    assert "CPU" in house.instructions
    assert "missing" in house.instructions
    assert bool(house.notices.sent) is (tell == "every-time")


def test_a_chat_prefers_real_visuals_and_distinguishes_a_proposal_from_a_result(tmp_path):
    house = House(tmp_path)
    with house.user.local("cli"):
        chat(house)
    assert "Prefer a chart" in house.instructions
    assert "picture" in house.instructions
    assert "confirmed" in house.instructions
    assert "job_tell" not in house.offered
