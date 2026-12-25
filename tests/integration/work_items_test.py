"""`hz tracker` through the heads (ADR 0193): the person's own work items, from the projects their settings name,
through whatever tracker is bound; a Heinzel reads them once the person pressed yes, and proposes every change."""

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from heinzel import Config, HeinzelError, Kernel, Module
from heinzel.heads._exposure import exposed
from heinzel.kernel import ChatToolError, CurrentUser
from heinzel.modules.heinzel._data_journal import press, questions
from heinzel.modules.heinzel._data_rights import TurnDataRights
from heinzel.modules.heinzel._direct_tools import turn_toolbox
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.system.capability._service import CapabilityService
from heinzel.modules.system.runner.chat._service import ChatService
from heinzel.modules.tracker._models import TrackerSettings
from heinzel.testing.heads import operate
from heinzel.testing.transports import WebHarness
from tests.integration.tracker_test import AcmeTracker, OlderTracker

pytestmark = pytest.mark.integration

TOKEN = "s3ssion-token-for-tests"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class Reads(AcmeTracker):
    """The acme tracker, noting which projects it was asked for; `Away` has none."""

    asked: list[str] = []  # noqa: RUF012 - emptied by the fixture

    def issues_updated(self, project, window):
        self.asked.append(project)
        if project == "Away":
            msg = "Away is \x1b[31mclosed\nfor good"
            raise HeinzelError(msg)
        return super().issues_updated(project, window)


def tracker(adapter: type = Reads, modes: frozenset[str] = frozenset({"read", "write"})) -> Module:
    module = Module("acme", "A tracker for tests.")
    module.provides("tracker", modes=set(modes), hosts=["acme.invalid"])(adapter)
    return module


@pytest.fixture
def booted(make_kernel) -> Callable[..., Kernel]:
    AcmeTracker.reset()
    AcmeTracker.clock[0] = datetime.now(UTC) - timedelta(hours=1)  # its made-up clock ticks a minute a write
    Reads.asked = []

    def boot(provided: Module | None = None, projects: tuple[str, ...] = ("App", "Site")) -> Kernel:
        bound = {"capabilities": {"tracker": "acme"}} if provided else {}
        extra = {"acme": provided} if provided else {}
        data = {**bound, "tracker": {"projects": list(projects)}}
        return make_kernel(builtins=True, config=Config(files=(), data=data), **extra)

    return boot


def client(kernel: Kernel) -> TestClient:
    return WebHarness(kernel, token=TOKEN, port=8000).client()


def fill() -> None:
    board = AcmeTracker()
    board.create("App", "Payroll export", "It stops.", "ada", [])
    board.create("Site", "New front page", "", "ada", [])
    board.claim("App-1", "bo")
    board.create("Secret", "Nobody asked for this", "", "ada", [])
    board.create("App", "Old wish", "", "ada", [])
    board.close("App-4", "ada", "done")


def test_the_list_holds_what_is_open_in_the_named_projects_the_newest_first(booted):
    kernel = booted(tracker())
    fill()
    found = client(kernel).get("/api/tracker/list", headers=AUTH).json()
    assert [(item["key"], item["title"], item["project"]) for item in found["items"]] == [
        ("App-1", "Payroll export", "App"),
        ("Site-2", "New front page", "Site"),
    ]
    assert found["items"][0]["assignee"] == "bo"
    assert (found["left_out"], found["unread"]) == (0, [])
    assert Reads.asked == ["App", "Site"]
    closed = operate("cli", kernel, "tracker.list", which="closed").payload
    assert [item["key"] for item in closed["items"]] == ["App-4"]
    cut = operate("cli", kernel, "tracker.list", which="all", limit=1).payload
    assert ([item["key"] for item in cut["items"]], cut["left_out"]) == (["App-4"], 2)


def test_a_project_the_settings_do_not_name_never_reaches_the_tracker(booted):
    kernel = booted(tracker())
    fill()
    for operation, arguments in (
        ("tracker.list", {"project": "Secret"}),
        ("tracker.file", {"project": "Secret", "title": "Look"}),
        ("tracker.show", {"key": "Secret-3"}),
        ("tracker.note", {"key": "Secret-3", "text": "Hello"}),
    ):
        refused = operate("cli", kernel, operation, **arguments)
        assert refused.status != 0, operation
        assert "Nobody asked" not in str(refused.detail)
    assert "Secret" not in Reads.asked
    assert [event for _, _, event in AcmeTracker.events if "Hello" in event] == []
    said = json.loads(str(operate("cli", kernel, "tracker.list", project="Secret").detail))["error"]
    assert """`hz system config set tracker.projects '["App", "Site", "NAME"]'`""" in said


def test_a_project_that_fails_hides_no_other_and_says_so_in_one_plain_line(booted):
    kernel = booted(tracker(), projects=("Away", "App"))
    fill()
    found = operate("cli", kernel, "tracker.list").payload
    assert [item["key"] for item in found["items"]] == ["App-1"]
    [unread] = found["unread"]
    assert unread["project"] == "Away"
    assert "\n" not in unread["problem"]
    assert "\x1b" not in unread["problem"]
    assert operate("cli", booted(tracker(), projects=("Away",)), "tracker.list").status != 0


@pytest.mark.parametrize(("adapter", "created"), [(Reads, "type=bug"), (OlderTracker, "")], ids=["fields", "plain"])
def test_filing_and_noting_happen_in_the_person_s_name(booted, adapter, created):
    kernel = booted(tracker(adapter))
    answer = client(kernel).post(
        "/api/tracker/file", headers=AUTH, json={"title": "It  hangs\n", "text": "On start.", "kind": "bug"}
    )
    assert answer.status_code == 200, answer.text
    assert (answer.json()["key"], answer.json()["title"], answer.json()["project"]) == ("App-1", "It hangs", "App")
    assert operate("cli", kernel, "tracker.note", key="App-1", text="Since Monday.").status == 0
    owner = kernel.resolve(CurrentUser).owner().id
    assert {actor for _, actor, _ in AcmeTracker.events} == {owner}
    assert AcmeTracker.issues["App-1"].labels == ["from-hz", "bug"]
    assert AcmeTracker.events[0][2].endswith(created)
    assert "Since Monday." in AcmeTracker.events[-1][2]
    shown = operate("cli", kernel, "tracker.show", key="App-1").payload
    assert (shown["title"], shown["reporter"]) == ("It hangs", owner)


@pytest.mark.parametrize("provided", [None, tracker(modes=frozenset({"read"}))], ids=["none", "read-only"])
def test_a_computer_without_a_tracker_that_takes_changes_is_no_finding_and_says_so_when_asked(booted, provided):
    kernel = booted(provided)
    refused = operate("cli", kernel, "tracker.file", title="It hangs")
    assert refused.status != 0
    assert "tracker" in str(refused.detail)
    uses = operate("cli", kernel, "system.capability.list").payload["uses"]
    assert "tracker file" in {use["requester"] for use in uses}, "where data can go stays complete"
    findings = [check for check in kernel.resolve(CapabilityService).checks() if check.status != "up"]
    assert [check.name for check in findings if "tracker" in check.name] == []


def test_no_head_without_a_person_s_own_sign_in_has_the_work_items(booted):
    kernel = booted(tracker())
    for head in ("api", "mcp-http"):
        assert not [item for item in exposed(kernel, head) if item.path[0] == "tracker"], head


class Turns:
    """The conversation of one Heinzel with its owner, moved on by hand."""

    def __init__(self, kernel: Kernel) -> None:
        self.kernel, self.user, self.crud = kernel, kernel.resolve(CurrentUser), kernel.resolve(SessionCrud)
        self.session = self.crud.new_chat("create", "Pip").session_id

    def tools(self, request: str, *, say: bool = True):
        if say:
            self.crud.accept(self.session, MessageRequest(request_id=request, text="What are you working on for me?"))
        self.turn = turn = interactive_turn_id(request)
        with self.crud.repository.control_writer(self.session) as writer:
            writer.append("interactive.started", key=turn, turn=turn, data={"message_id": request})
        rights = TurnDataRights(self.user, self.crud.repository, self.session, turn, attended=True)
        box = turn_toolbox(self.kernel, self.session, self.user.owner().id, attended=True, rights=rights)
        assert box is not None
        self.actions = box.actions
        return {tool.name: tool for tool in box.tools}

    def press(self, answer: str) -> str:
        with self.crud.repository.control_writer(self.session) as writer:
            writer.append("message.replied", key=self.turn, turn=self.turn, data={})
        question = questions(self.crud.repository.control_read(self.session).events)[-1]
        message = press(self.crud, self.session, question.id, answer)
        assert message is not None
        return message.request_id


def test_a_heinzel_asks_then_reads_and_files_only_what_the_person_confirms(booted):
    kernel = booted(tracker())
    fill()
    with kernel.resolve(CurrentUser).local("cli"):
        turns = Turns(kernel)
        first = turns.tools("first")
        with pytest.raises(ChatToolError) as asked:
            first["tracker_list"].call({})
        assert "Payroll" not in str(asked.value)
        assert Reads.asked == [], "without an answer nothing is read"
        then = turns.tools(turns.press("once"), say=False)
        assert "Payroll export" in then["tracker_list"].call({})
        said = then["tracker_file"].call({"title": "Export stops", "kind": "bug"})
        assert said.startswith("Not run")
        assert "App-6" not in AcmeTracker.issues
        assert "App-5" not in AcmeTracker.issues
        done = kernel.resolve(ChatService).confirm(turns.actions, "a1").actions[-1]
        assert done.status == "done", done.result
    assert AcmeTracker.issues["App-5"].title == "Export stops"


def test_the_card_names_the_project_it_was_proposed_for_and_a_changed_setting_sends_it_nowhere_else(booted):
    kernel = booted(tracker())
    with kernel.resolve(CurrentUser).local("cli"):
        turns = Turns(kernel)
        file = turns.tools("first")["tracker_file"]
        file.call({"title": "Export stops"})
        file.call({"title": "Export stops", "project": "Site"})
        chats = kernel.resolve(ChatService)
        [card, named] = chats._store.load(turns.actions).actions
        assert named.arguments["project"] == "Site"
        assert {each.name: each.value for each in card.values}["Project"] == card.arguments["project"] == "App"
        assert card.more == "It gets the label from-hz and its kind."
        kernel.bind(TrackerSettings, TrackerSettings(projects=["Site"]))
        [done, _] = chats.confirm(turns.actions, "a1").actions
    assert done.status == "failed"
    assert "name no such project" in str(done.result)
    assert AcmeTracker.issues == {}
