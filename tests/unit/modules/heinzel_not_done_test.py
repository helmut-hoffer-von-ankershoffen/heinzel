"""A call that changed nothing says why in the list: it was so already, or hz can't do that. Everything is made up."""

import pytest

from heinzel.modules.heinzel._done_calls import Calls
from heinzel.modules.heinzel._not_done import ending
from heinzel.modules.heinzel._turn_progress import turn_steps
from heinzel.modules.heinzel._turn_records import TurnRecords
from tests.unit.modules.heinzel_change_test import helga  # noqa: F401
from tests.unit.modules.heinzel_crew_test import crew  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


class Tools:
    """The tools of one turn, as the records use them."""

    def __init__(self, chat) -> None:
        self._chat, self.recorded = chat, chat.recorded

    def dispatch(self, name, arguments):
        return self._chat(name, **arguments)


WISHES = [
    ({"look": {"hat": "purple"}}, "completed"),
    ({"look": {"hat": "purple"}}, "unchanged"),
    ({"look": {"skirt": "red"}}, "impossible"),
    ({"look": {"hat": "tartan"}}, "impossible"),
    ({"name": "Anton", "every_minutes": 60}, "unchanged"),
    ({"name": "Nobody", "look": {"hat": "blue"}}, "denied"),
]


def test_each_call_says_how_it_ended(crew):  # noqa: F811
    helga, answers = crew.helga, []  # noqa: F811
    for call, (wish, _) in enumerate(WISHES, 1):
        tools = Tools(crew.tools())
        with helga.user.local("cli"):
            records = TurnRecords(helga.crud)
            answers.append(records._job_step(helga.session, "turn", call, tools, "heinzel_change", wish))
    with helga.user.local("cli"):
        events = helga.crud.repository.control_read(helga.session).events
        steps = turn_steps(events, "turn", lambda name: name, running=False)
        page = Calls(helga.crud, helga.session, lambda name, *_: name)
        listed = [each.status for answer in page.page().answers for each in answer.calls]
        failed = [each.status for answer in page.page(failed=True).answers for each in answer.calls]
    wanted = [ended for _, ended in WISHES]
    assert [each.status for each in steps] == wanted, answers
    assert listed == wanted
    assert failed == [each for each in wanted if each in {"impossible", "denied"}]
    kept = [each.data for each in events if each.kind == "interactive.tool"]
    assert {each["status"] for each in kept} == {"requested", "completed", "denied"}, "older code reads these"
    assert "skirt" not in str(kept)


@pytest.mark.parametrize(
    ("data", "ended"),
    [
        ({"status": "requested"}, None),
        ({"status": "denied"}, "denied"),
        ({"status": "denied", "why": "a word of later"}, "denied"),
        ({"status": "completed", "why": "so already"}, "completed"),
        ({}, None),
    ],
)
def test_a_record_of_before_or_later_still_reads(data, ended):
    assert ending(data) == ended
