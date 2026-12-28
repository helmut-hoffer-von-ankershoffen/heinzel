"""What a watchdog needs, each tried with a made-up task that a Heinzel took over from Claude (ADR 0250).

The AI does what the test says; the fence, the rules for pages, the notices and the record are hz's own. Each test holds
the plan to what a run then does, for the person presses on the plan's word.
"""

from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import CatchUp
from heinzel.modules.heinzel import _job_runs, _search_standing, _search_ways, _web_fetch
from heinzel.modules.heinzel._job_runs import job_lets
from heinzel.modules.heinzel._page_fetch import Brought
from heinzel.modules.heinzel._search import turn_search
from heinzel.modules.heinzel._shared_space import FILES, shared_folder
from heinzel.modules.heinzel._takeover_needs import LONGEST
from tests.unit.modules.heinzel_takeover_test import LARCH, mac  # noqa: F401 - a fixture
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


def run(command, **more):
    return "run", {"commands": [{"name": "Look", "command": command, **more}]}


def one_run(mac, taken, *steps):  # noqa: F811
    """What the Heinzel heard of its tools in the next run of its job."""
    mac.answers.clear()
    mac.steps = list(steps)
    ended = mac.due(taken)
    assert ended.outcome == "done", ended.reason
    return mac.answers


@on_a_mac
def test_commands_run_and_the_internet_is_closed_to_them(mac):  # noqa: F811
    mac.claude.add(prompt="Count the disk.", tools=("Bash:df:*", "Bash:curl:*"))
    needs = mac.needs()
    disk, net = one_run(mac, mac.take(), run("df / | wc -l"), run("true", network=True))
    assert (needs["command", "df"], "done, after" in disk) == (True, True)
    assert (needs["command", "curl"], "its commands have no network" in net) == (False, True)


@on_a_mac
def test_files_are_read_in_the_shared_folder_and_nowhere_else(mac):  # noqa: F811
    inside = shared_folder(mac.kernel.settings) / FILES / "logs"
    outside = Path.home() / "project"
    for place in (inside, outside):
        place.mkdir(parents=True)
        (place / "log").write_text(f"the log of {place.name}")
    mac.claude.add(prompt="Read the logs.", tools=("Bash", "Read"), userSelectedFolders=[str(inside), str(outside)])
    needs = mac.needs()
    read, closed, begun = one_run(
        mac, mac.take(), run("cat logs/log"), run(f"cat {outside}/log"), run("cat log", folder=str(outside))
    )
    assert (needs["folder", str(inside)], "the log of logs" in read) == (True, True)
    assert needs["folder", str(outside)] is False
    assert "the log of project" not in closed + begun


def test_a_page_is_opened_and_the_next_run_hears_what_was_there(mac, monkeypatch):  # noqa: F811
    asked = []

    def bring(address, _room, _plain, **_net):
        asked.append(address)
        return Brought(address, media="text/plain", body=b"The larch is ill.")

    monkeypatch.setattr(_web_fetch, "bring", bring)
    mac.claude.add(prompt=f"{LARCH} Say what is new since the last run.", tools=("WebFetch",))
    needs, taken = mac.needs(), mac.take()
    mac.report = "The page says that the larch is ill."
    [page] = one_run(mac, taken, ("web_fetch", {"address": "https://larch.org/status"}))
    assert (needs["web", "larch.org"], "The larch is ill." in page) == (True, True)
    assert asked == ["https://larch.org/status"]
    one_run(mac, taken)
    assert needs["memory", "a memory from run to run"]
    assert "What you reported last time" in mac.prompts[-1]
    assert "the larch is ill" in mac.prompts[-1]


def test_a_run_is_offered_a_search_only_if_the_plan_says_so_also_where_a_chat_can_search(mac, monkeypatch):  # noqa: F811
    async def search_for(_kernel, crud, _execute, meter, _answers, rights, job=None, asks=None):
        way = SimpleNamespace(goes_to="Larch Search")
        return turn_search([way], _search_ways.JournalNotes(crud, meter.session, meter.turn), rights, job, asks)

    monkeypatch.setattr(_search_ways, "search_for", search_for)
    monkeypatch.setattr(_search_standing, "own_ai", lambda *_: "Larch AI")
    mac.claude.add(prompt="Search the web for news of the larch.", tools=("WebSearch", "WebFetch"))
    needs = mac.needs()
    mac.take()
    assert "web_fetch" in mac.offered
    assert needs == {("web", "web pages"): True, ("search", "searching the web"): "web_search" in mac.offered}


@on_a_mac
def test_a_file_is_its_memory_when_it_opens_no_page(mac):  # noqa: F811
    mac.claude.add(prompt="Say what is new since the last run.", tools=("Bash",))
    needs, taken = mac.needs(), mac.take()
    one_run(mac, taken, run("echo seen-seven > larch-state"))
    [heard] = one_run(mac, taken, run("cat larch-state"))
    assert (needs["memory", "a memory from run to run"], "seen-seven" in heard) == (True, True)


@on_a_mac
def test_after_a_page_the_file_is_closed_to_the_next_run_and_the_plan_says_so(mac, monkeypatch):  # noqa: F811
    monkeypatch.setattr(
        _web_fetch, "bring", lambda address, *_, **__: Brought(address, media="text/plain", body=b"Seven larches.")
    )
    mac.claude.add(prompt=f"{LARCH} Compare with the last run.", tools=("Bash", "WebFetch"))
    needs, taken = mac.needs(), mac.take()
    page = ("web_fetch", {"address": "https://larch.org/status"})
    one_run(mac, taken, page, run("echo seen-seven > larch-state"))
    [heard] = one_run(mac, taken, run("cat larch-state"))
    assert needs["memory", "a memory from run to run"] is False
    assert "seen-seven" not in heard + mac.prompts[-1]


def test_it_sends_a_notice_when_something_needs_the_person_and_no_alert(mac):  # noqa: F811
    mac.claude.add(prompt="Alert me if the larch is ill.", tools=("PushNotification",))
    needs, taken = mac.needs(), mac.take()
    mac.notices.sent.clear()
    one_run(mac, taken, ("job_tell", {"text": "The larch needs water."}))
    assert [body for _, body in mac.notices.sent] == ["The larch needs water."]
    assert (needs["notice", "a notice"], needs["alert", "an alert"]) == (True, False)
    assert not {name for name in mac.offered if "alert" in name}


def test_a_run_ends_at_the_time_the_plan_names():
    assert _job_runs.PACE.seconds == LONGEST


def test_a_time_missed_in_sleep_is_made_up_for_once_and_said_to_be_late(mac):  # noqa: F811
    mac.claude.add()
    taken = mac.take()
    lets = job_lets(mac.kernel, mac.crud, mac.runs)
    assert [each.catch_up for each in lets] == [CatchUp.LATEST]
    ended = mac.due(taken, late=timedelta(minutes=50))
    assert ended.outcome == "done"
    assert "is late, because the" in mac.prompts[-1]
