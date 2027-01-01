"""What a person looks back on: files, ended work and every call, told as it was and without a key (ADR 0242)."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart

from heinzel import CallIdentity, CurrentUser, HeinzelError, Principal
from heinzel.kernel._lets import OperationLet
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel import _commands, _done_copies, _helper_run, _helper_tools, _thing_models
from heinzel.modules.heinzel import _done_calls as done_calls
from heinzel.modules.heinzel._artifact_journal import ArtifactJournal
from heinzel.modules.heinzel._artifact_models import Artifact, GivenValue, Page, PageValue, Read, Report
from heinzel.modules.heinzel._change_models import THE_PERSON, Author
from heinzel.modules.heinzel._command_operations import given_place
from heinzel.modules.heinzel._commands import Commands
from heinzel.modules.heinzel._done_calls import Calls
from heinzel.modules.heinzel._done_files import Files
from heinzel.modules.heinzel._done_hidden import hidden
from heinzel.modules.heinzel._done_work import Works, last_lines
from heinzel.modules.heinzel._file_hands import FileDone
from heinzel.modules.heinzel._hands_journal import HandsJournal
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_models import HeinzelJob, JobRun, JobWhen
from heinzel.modules.heinzel._made_files import MadeThings
from heinzel.modules.heinzel._own_journal import OwnJournal
from heinzel.modules.heinzel._own_models import OwnEntry, OwnWhen
from heinzel.modules.heinzel._rule_models import Rule, RuleWords
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._shared_space import FILES, NOTES, shared_folder
from heinzel.modules.heinzel._space_record import Whose
from heinzel.modules.heinzel._step_ends import commands_as
from heinzel.modules.heinzel._turn_progress import Titles
from heinzel.modules.heinzel._web_tools import SEARCH
from heinzel.spec._files import StoredFile
from tests.unit.modules import heinzel_helper_test as bench
from tests.unit.modules.heinzel_data_operations_test import at_the_app, run
from tests.unit.modules.heinzel_make_file_test import Maker
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac
from tests.unit.modules.heinzel_thing_turn_test import Chat
from tests.unit.modules.long_turn_test import LOOK, say

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
desk, size = bench.desk, bench.size
KEY = "sk-ant-api03-Zz9Yy8Xx7Ww6Vv5Uu4Tt3"
"""Made up."""


def calls_of(desk) -> Calls:
    kernel = desk.chat._tools_kernel
    works = Works(desk.crud, desk.session, kernel.settings.state_dir, None)
    return Calls(desk.crud, desk.session, Titles(kernel), commands_as(works.commands))


def flat(page):
    return [(each.title, each.about, each.status) for answer in page.answers for each in answer.calls]


# Calls ----------------------------------------------------------------------------------------------------------------


def test_each_call_stands_under_its_answer_and_opens_to_what_went_in_and_came_back(desk):
    def respond(messages, info):
        if bench.answered(messages):
            return say(info, "done")
        return ModelResponse(parts=[ToolCallPart(LOOK, {"page": 1}), ToolCallPart(LOOK, {"page": 2})])

    desk.respond = respond
    desk.ask("one", "Look at two pages")
    desk.ask("two", "And once more")
    page = calls_of(desk).page()
    assert [(each.why.asked, each.why.by) for each in page.answers] == [
        ("And once more", "person"),
        ("Look at two pages", "person"),
    ]
    first = page.answers[1].calls
    assert [each.status for each in first] == ["completed", "completed"]
    assert all(each.seconds is not None and each.seconds >= 0 for each in first)
    assert [(each.title, each.calls) for each in page.tools] == [("Look at one page on the desk", 4)]
    opened = [calls_of(desk).opened(each.id) for each in first]
    # They ran at the same time, and still each has its own.
    assert sorted((each.went_in[0].name, each.went_in[0].value, each.came_back) for each in opened) == [
        ("page", "1", "page 1"),
        ("page", "2", "page 2"),
    ]
    assert page.before == ""


def test_a_key_in_a_call_and_in_its_answer_is_never_shown_nor_found(desk, monkeypatch):
    given = {"page": 1}
    monkeypatch.setattr(
        "heinzel.modules.heinzel._done_copies._call",
        with_more(given, {"note": f"use {KEY}", "password": "larch77", "headers": {"Authorization": f"Bearer {KEY}"}}),
    )
    monkeypatch.setattr(
        "heinzel.modules.heinzel._done_copies._said", lambda content: f"{content}, signed in with token={KEY}"
    )

    def respond(messages, info):
        return say(info, "done") if bench.answered(messages) else ModelResponse(parts=[ToolCallPart(LOOK, given)])

    desk.respond = respond
    desk.ask("one", f"My key is {KEY}")
    page = calls_of(desk).page()
    [call] = page.answers[0].calls
    opened = calls_of(desk).opened(call.id)
    told = page.model_dump_json() + opened.model_dump_json()
    assert KEY not in told
    assert "larch77" not in told
    assert opened.hidden
    assert "[hidden]" in opened.came_back
    assert calls_of(desk).page(words="zz9yy8").answers == []
    assert calls_of(desk).page(words="larch77").answers == []
    assert len(calls_of(desk).page(words="signed in").answers) == 1


def with_more(given, more):
    """The call as the copy has it, with `more` in it, as a tool with other fields would have."""
    whole = _done_copies._call

    def call(part, which, number):
        if part["args"] not in (given, json.dumps(given)):  # the answer itself, which is a call too
            return whole(part, which, number)
        return whole({**part, "args": {**given, **more}}, which, number)

    return call


def test_the_calls_of_a_sub_heinzel_lie_in_the_call_that_sent_it(desk):
    def respond(messages, info):
        if bench.helps(info):
            if bench.answered(messages):
                return say(info, f"found {bench.task_of(messages)}")
            page = {"alpha": 1, "beta": 2, "gamma": 3}[bench.task_of(messages)]
            return ModelResponse(parts=[ToolCallPart(LOOK, {"page": page})])
        return say(info, "done") if bench.answered(messages) else bench.ask_helpers("alpha", "beta", "gamma")

    desk.respond = respond
    desk.ask("one")
    calls = calls_of(desk)
    [answer] = calls.page().answers
    assert sorted(each.about for each in answer.calls) == ["alpha", "beta", "gamma"]
    for each in answer.calls:
        [inner] = each.calls
        page = {"alpha": "1", "beta": "2", "gamma": "3"}[each.about]
        opened = calls.opened(inner.id)
        assert (opened.copy_kept, opened.went_in[0].value, opened.came_back) == ("yes", page, f"page {page}")
        assert f"found {each.about}" in calls.opened(each.id).came_back
        assert [step.id for step in calls.of_helper(each.helper)] == [inner.id]


def test_a_filter_keeps_the_answer_and_only_what_fits(desk, monkeypatch):
    def respond(messages, info):
        if bench.answered(messages):
            return say(info, "done")
        return ModelResponse(
            parts=[
                ToolCallPart(LOOK, {"page": 1}),
                ToolCallPart("mcp__hz__desk_publish", {"title": "Larch"}),
                ToolCallPart(bench.HELPER, {"task": ""}),
            ]
        )

    desk.respond = respond
    desk.ask("one", "Look and publish")
    calls = calls_of(desk)
    assert sorted(status for *_, status in flat(calls.page())) == ["completed", "denied", "proposed"]
    assert [title for title, *_ in flat(calls.page(failed=True))] == ["Ask a sub-Heinzel"]
    tool = next(each.tool for each in calls.page().tools if "Publish" in each.title)
    assert [about for _, about, _ in flat(calls.page(tool=tool))] == ["Larch"]
    assert [about for _, about, _ in flat(calls.page(words="LARCH"))] == ["Larch"]
    assert len(flat(calls.page(words="look and publish"))) == 3, "the question it belongs to counts as well"


def test_the_list_goes_back_to_the_first_call_in_pieces(desk, monkeypatch):
    monkeypatch.setattr(done_calls, "PIECE", 2)
    turns = iter(range(100))

    def respond(messages, info):
        return (
            say(info, "done")
            if bench.answered(messages)
            else ModelResponse(parts=[ToolCallPart(LOOK, {"page": next(turns)}) for _ in range(2)])
        )

    desk.respond = respond
    for request in ("one", "two", "three"):
        desk.ask(request, request)
    calls, before, asked = calls_of(desk), "", []
    for _ in range(3):
        page = calls.page(before=before)
        asked += [each.why.asked for each in page.answers]
        assert [len(each.calls) for each in page.answers] == [2]
        before = page.before
    assert (asked, before) == (["three", "two", "one"], "")
    with pytest.raises(HeinzelError):
        calls.page(before="yesterday")
    with pytest.raises(HeinzelError):
        calls.opened(1)


def test_of_an_answer_that_searched_the_web_there_is_no_copy_and_it_says_so(desk, monkeypatch):
    monkeypatch.setattr(
        "heinzel.modules.heinzel._search_ways.service_search",
        lambda *_a: SimpleNamespace(
            goes_to="Made-up Search",
            standing=SimpleNamespace(key="ok"),
            search=lambda *_: [],
        ),
    )
    monkeypatch.setattr("heinzel.modules.heinzel._search_ways.own_search", lambda *_a: None)

    def respond(messages, info):
        if bench.helps(info):
            if bench.answered(messages):
                return say(info, "nothing")
            return ModelResponse(parts=[ToolCallPart(SEARCH, {"words": "moon"})])
        return say(info, "done") if bench.answered(messages) else bench.ask_helpers("look for the moon")

    desk.respond = respond
    desk.ask("one")
    assert desk.events("helper.checkpoint") == []
    calls = calls_of(desk)
    [sent] = calls.page().answers[0].calls
    [search] = sent.calls
    assert calls.opened(search.id).copy_kept == "search"
    assert calls.opened(search.id).came_back == ""


def kept_on_disk(desk, copy) -> str:
    """The whole file the copy lies in, as it stands on the disk."""
    folder = desk.chat._tools_kernel.settings.state_dir
    found = [each for each in folder.rglob(f"*{copy.data['body_id']}*") if each.is_file()]
    return "".join(each.read_text(encoding="utf-8") for each in found)


def test_what_is_kept_of_a_sub_heinzel_is_its_calls_alone_without_keys(desk):
    def respond(messages, info):
        if bench.helps(info):
            look = ModelResponse(parts=[ToolCallPart(LOOK, {"page": 1, "note": f"token={KEY}"})])
            return say(info, "found") if bench.answered(messages) else look
        return say(info, "done") if bench.answered(messages) else bench.ask_helpers(f"look, my key is {KEY}")

    desk.respond = respond
    desk.ask("one")
    [copy] = desk.events("helper.checkpoint")
    kept = json.dumps(desk.crud.read_body(desk.session, copy))
    assert KEY not in kept
    assert "[hidden]" in kept_on_disk(desk, copy)
    assert KEY not in kept_on_disk(desk, copy), "nor in the file itself"
    assert "[hidden]" in kept
    assert "You are a" not in kept, "none of what it was told"


def test_one_that_broke_leaves_no_copy_with_a_key(desk):
    """It is written once, at the end, and never before its keys are taken out."""

    def respond(messages, info):
        if bench.helps(info):
            if bench.answered(messages):
                raise RuntimeError
            return ModelResponse(parts=[ToolCallPart(LOOK, {"page": 1, "note": f"token={KEY}"})])
        return say(info, "done") if bench.answered(messages) else bench.ask_helpers("look")

    desk.respond = respond
    desk.ask("one")
    assert desk.events("helper.step")
    assert not any(KEY in kept_on_disk(desk, copy) for copy in desk.events("helper.checkpoint"))


def test_the_answer_is_there_also_when_no_copy_can_be_written(desk, monkeypatch):
    def full(*_body):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr("heinzel.modules.heinzel._helpers.calls_only", full)

    def respond(messages, info):
        if bench.helps(info):
            look = ModelResponse(parts=[ToolCallPart(LOOK, {"page": 1})])
            return say(info, "in the cellar") if bench.answered(messages) else look
        return say(info, " ".join(bench.results(messages))) if bench.answered(messages) else bench.ask_helpers("look")

    desk.respond = respond
    assert "in the cellar" in desk.ask("one").text
    assert desk.events("helper.checkpoint") == []


def test_no_copy_is_kept_of_one_that_a_run_sent():
    """A run reads mail and keeps none of itself; its sub-Heinzels may read the same."""
    assert _helper_run._keeps_nothing(SimpleNamespace(job=object()))


def test_no_copy_is_kept_of_one_that_an_answer_sent_after_it_had_searched(desk, monkeypatch):
    """What it is told may be what the search found (ADR 0226)."""
    run = _helper_tools.Helpers._run

    def after_a_search(self, *more, **named):
        with desk.crud.repository.control_writer(desk.session) as writer:
            data = {"tool": "web:search", "status": "requested"}
            writer.append("interactive.tool", key=f"{self.caller.turn}-90-requested", turn=self.caller.turn, data=data)
        return run(self, *more, **named)

    monkeypatch.setattr(_helper_tools.Helpers, "_run", after_a_search)

    def respond(messages, info):
        if bench.helps(info):
            look = ModelResponse(parts=[ToolCallPart(LOOK, {"page": 1})])
            return say(info, "ok") if bench.answered(messages) else look
        return say(info, "done") if bench.answered(messages) else bench.ask_helpers("alpha")

    desk.respond = respond
    desk.ask("one")
    assert desk.events("helper.step")
    assert desk.events("helper.checkpoint") == []


def test_nothing_of_a_deleted_heinzel_stays_in_memory(desk, monkeypatch):
    """Also not what a read brings that began before it was deleted."""
    desk.respond = lambda messages, info: (
        say(info, "done") if bench.answered(messages) else ModelResponse(parts=[ToolCallPart(LOOK, {"page": 1})])
    )
    desk.ask("one")
    storage = desk.crud.repository.search_storage_id
    held = lambda: [key for key in _done_copies._COPIES if key[1] == desk.session]  # noqa: E731
    _done_copies.forget(storage, desk.session)  # harmless when none is held
    calls = calls_of(desk)
    [call] = calls.page().answers[0].calls
    assert held()
    _done_copies.forget(storage, "hz-other")
    assert held(), "only that Heinzel's are dropped"
    _done_copies.forget(storage, desk.session)
    assert held() == []

    read = desk.crud.read_body

    def deleted_meanwhile(*asked):
        body = read(*asked)
        _done_copies.forget(storage, desk.session)
        return body

    monkeypatch.setattr(desk.crud, "read_body", deleted_meanwhile)
    assert calls.opened(call.id).copy_kept == "yes", "who asked still gets it"
    assert held() == []
    monkeypatch.undo()
    assert calls.opened(call.id).copy_kept == "yes"
    assert held(), "a later read is held again"


# Ended work -----------------------------------------------------------------------------------------------------------


def works_of(desk) -> Works:
    return Works(desk.crud, desk.session, desk.chat._tools_kernel.settings.state_dir, None)


def test_a_sub_heinzel_that_ended_long_ago_is_still_there_with_all_it_said(desk, monkeypatch):
    def respond(messages, info):
        if bench.helps(info):
            return say(info, "It is in the cellar.\n" + "larch " * 2000)
        return say(info, "done") if bench.answered(messages) else bench.ask_helpers("find the ladder")

    desk.respond = respond
    desk.ask("one", "Where is my ladder?")
    monkeypatch.setattr("heinzel.modules.heinzel._helper_record.SHOWN", timedelta(0))
    [work] = works_of(desk).page().works
    assert (work.kind, work.name, work.state, work.words) == ("helper", "find the ladder", "done", "Done.")
    assert (work.why.asked, work.model, work.effort) == ("Where is my ladder?", "fast", "")
    opened = works_of(desk).opened(work.id)
    assert opened.text.count("larch") == 2000
    assert opened.whole
    assert works_of(desk).page(words="cellar").works == [work]
    assert works_of(desk).page(words="attic").works == []


# With commands --------------------------------------------------------------------------------------------------------


class Pip(Chat):
    """A Heinzel with hands, and a person who looks back."""

    def __init__(self, kernel, user) -> None:
        super().__init__(kernel, user)
        self.kernel = kernel
        self.space, notes = (shared_folder(kernel.settings).resolve() / name for name in (FILES, NOTES))
        self.space.mkdir(parents=True)
        notes.mkdir()

    @property
    def hands(self) -> Commands:
        return Commands(self.kernel, self.crud, self.session)

    def run(self, text, *commands):
        given = [{"name": name, "command": line} for name, line in commands]
        self.says(text, calls=[("run", {"commands": given})])

    def works(self) -> Works:
        return Works(self.crud, self.session, self.kernel.settings.state_dir, self.hands)

    def changes(self) -> Files:
        return Files(self.crud, self.session, self.hands, self.works().commands)

    def calls(self) -> Calls:
        return Calls(self.crud, self.session, Titles(self.kernel), commands_as(self.works().commands))


@pytest.fixture
def pip(make_kernel, monkeypatch):
    monkeypatch.setattr(_commands, "users_feature_enabled", lambda _name: True)
    kernel = make_kernel(builtins=True)
    user = kernel.resolve(CurrentUser)
    made = Pip(kernel, user)
    with user.local("web-session"):
        yield made


@on_a_mac
def test_a_file_is_told_from_its_making_to_its_end_and_comes_back(pip):
    pip.run("Write my list", ("Write it", "printf 'milk\\nbread\\n' > list.txt"))
    pip.run("No bread", ("Mend it", "printf 'milk\\neggs\\n' > list.txt"))
    pip.run("Away with it", ("Remove it", "rm list.txt"))
    [once] = pip.changes().page().files
    assert (once.what, once.path) == ("removed", "list.txt")
    assert (once.earlier.made, once.earlier.changed, once.earlier.removed, once.earlier.later) == (1, 1, 0, False)
    files = pip.changes().page(file=once.id).files
    assert [(each.what, each.who[0].name, each.why.asked) for each in files] == [
        ("removed", "Remove it", "Away with it"),
        ("changed", "Mend it", "No bread"),
        ("made", "Write it", "Write my list"),
    ]
    assert [each.can_restore for each in files] == [True, True, False]
    mended = pip.changes().opened(files[1].id)
    assert [(line.sign, line.text) for line in mended.lines] == [(" ", "milk"), ("-", "bread"), ("+", "eggs")]
    assert mended.text == "milk\neggs\n"
    assert pip.changes().opened(files[2].id).text == "milk\nbread\n"
    assert pip.changes().opened(files[0].id).text == "milk\neggs\n", "of a removed one, what it was"
    pip.hands.record().restore(files[0].number)
    assert (pip.space / "list.txt").read_text() == "milk\neggs\n"
    again = pip.changes().page(file=once.id).files
    assert len(again) == 3, "what its person did is no work of the Heinzel"
    assert pip.changes().page().files[0].earlier.later, "somebody else was at it since"
    assert (again[0].restored, again[0].can_restore) == (True, False)


@on_a_mac
@pytest.mark.timeout(20)
def test_when_two_commands_ran_at_once_nobody_is_named_as_the_one(pip):
    # The second still runs when the first ends: two that end at the same moment can be told as one.
    pip.run("Both", ("First", "sleep 3; echo a > a.txt"), ("Second", "echo b > b.txt; sleep 8"))
    files = pip.changes().page().files
    assert {each.path for each in files} == {"a.txt", "b.txt"}
    assert max(len(each.who) for each in files) == 2
    assert {each.why.asked for each in files if each.why} == {"Both"}, "both ran for the same answer"


def test_the_line_of_a_change_stays_for_good_and_what_it_was_goes_after_a_month(pip):
    record, mine = pip.hands.record(), Whose(pip.session, "", "a copy to work on")
    (pip.space / "a.txt").write_text(f"one\npassword: larch77\n{KEY}")
    record.look()
    (pip.space / "a.txt").write_text(f"two\npassword: larch78\n{KEY}")
    record.look([mine])
    [file] = pip.changes().page().files
    opened = pip.changes().opened(file.id)
    assert (file.who[0].name, file.who[0].command, file.why) == ("a copy to work on", "", None)
    assert opened.hidden
    assert not any(word in opened.model_dump_json() for word in ("larch7", KEY))
    with record._list() as db:
        db.execute("UPDATE changes SET at = 0")
    (pip.space / "b.txt").write_text("b")
    record.look([Whose("hz-other", "c-1", "Nora's")])
    [old] = pip.changes().page().files
    assert (old.path, old.can_restore) == ("a.txt", False)
    assert not pip.changes().opened(old.id).kept_before
    with pytest.raises(HeinzelError):
        pip.changes().opened("0-2")  # another Heinzel's
    with pytest.raises(HeinzelError):
        pip.changes().opened("7-1")


def test_the_list_of_files_comes_in_pieces_and_is_looked_through(pip):
    record = pip.hands.record()
    record.look()
    for number in range(5):
        (pip.space / f"Käse {number}.txt").write_text("x")
    record.look([Whose(pip.session, "", "Tidy up")])
    seen, before = [], ""
    for _ in range(3):
        page = pip.changes().page(before=before, most=2)
        seen += [each.path for each in page.files]
        before = page.before
    assert (sorted(seen), before) == ([f"Käse {number}.txt" for number in range(5)], "")
    assert len(pip.changes().page(words="kase 3").files) == 1
    assert len(pip.changes().page(words="tidy").files) == 5
    (pip.space / "Käse 0.txt").write_text("y")
    record.look([Whose("hz-other", "c-9", "Nora's")])
    first = next(each for each in pip.changes().page().files if each.path == "Käse 0.txt")
    assert (first.what, first.earlier.later) == ("made", True)
    assert [each.what for each in pip.changes().page(file=first.id).files] == ["made"]


@on_a_mac
def test_a_command_is_told_with_its_output_and_the_call_that_started_it(pip):
    pip.run("Count", ("Count to 900", "seq 900"), ("Fail", f"echo token={KEY}; exit 3"))
    works = pip.works().page().works
    assert {(each.name, each.state) for each in works} == {("Count to 900", "done"), ("Fail", "failed")}
    count = next(each for each in works if each.state == "done")
    assert count.why.asked == "Count"
    last = pip.works().opened(count.id)
    assert (last.first, last.text.splitlines()[-1], last.line) == (501, "900", "seq 900")
    middle = pip.works().opened(count.id, until=last.first)
    assert (middle.first, middle.text.splitlines()[-1]) == (101, "500")
    failed = pip.works().opened(next(each.id for each in works if each.state == "failed"))
    assert failed.hidden
    assert KEY not in failed.model_dump_json()
    [answer] = pip.calls().page(failed=True).answers
    assert (answer.calls[0].commands_failed, len(answer.calls[0].commands)) == (1, 2)
    assert answer.calls[0].about == "Count to 900, Fail"
    opened = pip.calls().opened(answer.calls[0].id)
    assert KEY not in opened.model_dump_json()
    assert "closing marker" not in opened.came_back, "the frame is for the AI"
    assert "900" in opened.came_back


@on_a_mac
def test_the_list_of_what_runs_and_its_output_hold_no_key(pip):
    """Neither one in the line nor one printed, also when it begins above the last lines."""
    begins, inside = "-----BEGIN PRIVATE " + "KEY-----", [f"MIIEvQIBADAN{number}Bgkqhkizz" for number in range(6)]
    prints = f"echo '{begins}'; for n in 0 1 2 3 4 5; do echo MIIEvQIBADAN${{n}}Bgkqhkizz; done"
    pip.run("Try", (f"Sign in, token={KEY}", f"echo token={KEY}"), ("Show it", prints))
    with pip.user.using(at_the_app(pip.user)), calling(Caller("person", "web-session")):
        listed = run(pip.kernel, "commands", session_id=pip.session)
        assert len(listed.ended) == 2
        said = [listed.model_dump_json()]
        said += [
            run(pip.kernel, "command-printed", session_id=pip.session, command=each.id).text for each in listed.ended
        ]
    assert not any(secret in text for text in said for secret in (KEY, *inside))
    assert {each.last for each in listed.ended} == {"token=[hidden]", "[hidden]"}
    assert all(text.endswith("[hidden]") for text in said[1:])


@on_a_mac
def test_a_command_stays_in_the_list_after_a_week(pip, monkeypatch):
    pip.run("Once", ("Once", "echo larch > a.txt; echo hello"))
    [work] = pip.works().page().works
    monkeypatch.setattr(_commands.Known, "is_old", lambda _self: True)
    assert pip.hands.pack() == 1
    [old] = pip.works().page().works
    assert (old.id, old.name, old.why) == (work.id, "Once", work.why)
    assert pip.works().opened(old.id).text == "hello"
    assert pip.changes().page().files[0].why == work.why


@pytest.fixture
def maker(make_kernel, monkeypatch):
    """A Heinzel with hz's own file tools; commands are off."""
    monkeypatch.setattr(_thing_models, "users_feature_enabled", lambda _name: True)
    kernel = make_kernel(builtins=True)
    return Maker(kernel, kernel.resolve(CurrentUser))


@on_a_mac
def test_with_commands_off_the_files_of_hz_s_own_tools_stand_there_and_come_back(maker, tmp_path):
    def files(**wanted):
        return run(maker.kernel, "done-files", session_id=maker.session, **wanted)

    with maker.user.using(at_the_app(maker.user)), calling(Caller("person", "web-session")):
        assert files().able
        assert files().files == []
        [first] = maker.makes("Pack", {"name": "packing.txt", "content": "tent\nstove"})
        maker.makes("No stove", {"file": first["file"], "content": "tent"})
        [packing] = files().files
        assert (packing.what, packing.path, packing.earlier.made, packing.earlier.changed) == (
            *("changed", "packing.txt"),
            *(1, 0),
        )
        assert packing.why.asked == "No stove"
        assert [each.session_id for each in packing.who] == [maker.session]
        assert [each.why.asked for each in files(file=packing.id).files] == ["No stove", "Pack"]
        assert [(each.sign, each.text) for each in files(open=packing.id).opened.lines][-1] == ("-", "stove")
        run(maker.kernel, "space-restore", number=packing.number, session_id=maker.session)
        assert maker.there == {"packing.txt": b"tent\nstove\n"}
        assert files().files[0].restored


@on_a_mac
def test_a_call_names_the_file_as_its_person_knows_it(maker):
    [made] = maker.makes("Pack", {"name": "packing.txt", "content": "tent"})
    given = maker.added("kitchen.txt", b"stove")
    maker.does("Look", "file_read", {"file": made["file"]}, {"file": given}, files=[given])
    with maker.user.using(at_the_app(maker.user)), calling(Caller("person", "web-session")):
        answers = run(maker.kernel, "done-calls", session_id=maker.session).answers
        looks = answers[0].calls
        assert [(each.title, each.about) for each in looks] == [
            ("Read a file it made", "packing.txt"),
            ("Read a file you gave it", "kitchen.txt"),
        ]
        opened = run(maker.kernel, "done-calls", session_id=maker.session, open=looks[0].id).opened
        assert [each.value for each in opened.went_in if each.name == "file"] == ["packing.txt"]
        assert run(maker.kernel, "done-calls", session_id=maker.session, words="kitchen").answers


def test_a_file_in_a_folder_of_its_person_comes_back_too(maker, tmp_path):
    club = tmp_path / "Club"
    club.mkdir()
    (club / "plan.txt").write_text("old\n")
    record = Commands(maker.kernel, maker.crud, maker.session).record(club)
    record.look([])
    mine = Whose(maker.session, "", "Change plan.txt")
    change = record.placed("plan.txt", b"new\n", mine, outside=0, over=record.digest("plan.txt"))
    with maker.user.using(at_the_app(maker.user)), calling(Caller("person", "web-session")):
        MadeThings(maker.crud, maker.session).made("turn-1", "m-1", [(record.folder, str(club), change)])
        [plan] = run(maker.kernel, "done-files", session_id=maker.session).files
        assert (plan.where, plan.path, plan.folder) == ("Club", "plan.txt", str(club))
        with pytest.raises(HeinzelError):
            run(maker.kernel, "space-restore", number=1, session_id=maker.session, folder="/etc")
        run(maker.kernel, "space-restore", number=plan.number, session_id=maker.session, folder=plan.folder)
    assert (club / "plan.txt").read_text() == "old\n"


def test_a_folder_is_opened_only_if_a_command_could_change_it(pip):
    with pytest.raises(HeinzelError):
        given_place(pip.hands, "/etc")


def test_a_long_output_is_shown_without_a_key_that_begins_above_the_lines_shown(tmp_path):
    key = [f"MIIEvQIBADAN{number:02}Bgkqhkizz" for number in range(30)]
    begins, ends = (f"-----{word} PRIVATE " + "KEY-----" for word in ("BEGIN", "END"))
    lines = ["a", begins, *key, ends, *map(str, range(385))]
    (tmp_path / "out").write_text("\n".join(lines) + "\n")
    for until in (0, 20):
        text, first = last_lines(tmp_path / "out", until)
        assert not any(line in text for line in key)
        assert first == (19 if until == 0 else 1)
    (tmp_path / "out").write_text("\n".join([begins, *key, ends[:12], "after"]) + "\n")
    assert not any(line in last_lines(tmp_path / "out")[0] for line in key), "nor of one whose last line is cut"
    (tmp_path / "out").write_text("x" * 100_000 + "\nend\n")
    assert last_lines(tmp_path / "out")[0].endswith("x…\nend")


def test_a_key_without_its_end_hides_no_other_words(tmp_path):
    begins, key = "-----BEGIN PRIVATE " + "KEY-----", [f"MIIEvQIBADAN{number:02}Bgkqhkizz" for number in range(9)]
    cut = "\n".join(["a", begins, *key, "result: 5 passed", "all is well"])
    escaped = begins + "\\n" + "\\n".join(key)
    (tmp_path / "out").write_text(cut + "\n")
    for text in (hidden(cut), last_lines(tmp_path / "out")[0]):
        assert text.endswith("result: 5 passed\nall is well")
        assert not any(line in text for line in key)
    assert hidden(escaped) == "[hidden]"
    (tmp_path / "out").write_text("\n".join(["x" * 40_000 + begins, *key, "that was all"]) + "\n")
    text = last_lines(tmp_path / "out")[0]
    assert text.endswith("that was all")
    assert not any(line in text for line in key), "nor of one that begins behind what is shown of its line"


@pytest.mark.parametrize(
    "text",
    [
        "login anna password Quark9",
        "mysql -u anna -pQuark9 shop",
        "https://a.example/cb?code=Quark9abc&x=1",
        "Kennwort für WLAN: Quark9",
        "WLAN-Schlüssel: Quark9",
        "https://hooks.slack.com/services/T0/B0/Quark9",
        "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEQuark9",
        "https://ada:Quark9@a.example/",
        '{"password": "Quark9"}',
        "export SOME_API_KEY=Quark9",
    ],
)
def test_what_looks_like_a_key_is_hidden(text):
    assert "Quark9" not in hidden(text)


@pytest.mark.parametrize("text", ["TAN: 482913", "482913 is your code", "Dein Anmeldecode: 482913"])
def test_a_code_for_once_is_hidden(text):
    assert "482913" not in hidden(text)


@pytest.mark.parametrize(
    "text",
    [
        "/Users/ada/Code/heinzel-inside-done/src/heinzel/modules/HeinzelPage2",
        "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
        "The key to success is: patience",
        "my key is on the table, tokens: 1200",
    ],
)
def test_other_words_stay(text):
    assert hidden(text) == text


# Who may ask ----------------------------------------------------------------------------------------------------------


@pytest.fixture
def through(make_kernel):
    """Each of the three, asked for by somebody."""
    kernel = make_kernel(builtins=True)
    user = kernel.resolve(CurrentUser)
    with user.local("cli"):
        session = kernel.resolve(SessionCrud).new_chat("create", "Pip").session_id

    def ask(name, caller=None, owner=None):
        with user.using(at_the_app(user, owner=owner)), calling(caller or Caller("person", "web-session")):
            return run(kernel, name, session_id=session)

    return ask


LISTS = ["done-files", "done-work", "done-calls", "workflow"]


def test_workflow_uses_real_rules_and_runs_never_the_words_in_a_prompt(make_kernel):
    kernel = make_kernel(builtins=True)
    user, crud = kernel.resolve(CurrentUser), kernel.resolve(SessionCrud)
    with user.using(at_the_app(user)), calling(Caller("person", "web-session")):
        session = crud.new_chat("create", "Pip").session_id
        journal = JobJournal(crud)
        watch = {"file": "Files/trip.md", "take": "open"}
        rule = Rule(
            when={
                "any": [
                    {"of": watch, "more": 0},
                    {"of": {**watch, "take": "done"}, "more": 2},
                    {"of": {"file": "/private/sensitive.md", "take": "open"}, "more": 1},
                ]
            },
            said=RuleWords(en="private rule wording", de="private rule wording"),
        )
        job = HeinzelJob(job_id="trip", title="Travel", task="Read secret.txt", when=JobWhen(rule=rule))
        journal.save(session, job)
        journal.save(session, HeinzelJob(job_id="wait", title="Wait", task="Watch secret.txt"))
        start = datetime.now(UTC)
        began = JobRun(run_id="one", job_id="trip", started_at=start, outcome="running")
        journal.start_run(session, began, timedelta(minutes=5))
        journal.end_run(session, began.model_copy(update={"outcome": "failed", "report": "Private report"}))
        evidence = run(kernel, "workflow", session_id=session)
        trip, wait = evidence.jobs
        assert trip.watches == ["Files/trip.md"]
        assert len(trip.watch_ids) == 1
        assert len(trip.watch_ids[0]) == 24
        assert "trip" not in trip.watch_ids[0]
        assert (trip.last_run, trip.outcome) == (start, "failed")
        assert (wait.last_run, wait.outcome, wait.watches) == (None, None, [])
        assert "private rule wording" not in evidence.model_dump_json()
        assert "sensitive.md" not in evidence.model_dump_json()
        assert "Private report" not in evidence.model_dump_json()
        assert "secret.txt" not in evidence.model_dump_json()


def test_workflow_widgets_follow_current_session_definitions_and_recorded_values(make_kernel):
    kernel = make_kernel(builtins=True)
    user, crud = kernel.resolve(CurrentUser), kernel.resolve(SessionCrud)
    with user.using(at_the_app(user)), calling(Caller("person", "web-session")):
        session = crud.new_chat("create", "Pip").session_id
        other = crud.new_chat("another", "Bee").session_id
        journal = ArtifactJournal(crud)
        for who, name in ((session, "here"), (other, "away")):
            JobJournal(crud).save(who, HeinzelJob(job_id=name, title="Same title", task="Private task"))
        widget = Artifact(
            artifact_id="art-01234567",
            title="Same title",
            places=["today", "top", "device"],
            shows=Page(
                script="private script",
                data=[
                    PageValue(name="current", own=Report(job_id="here")),
                    PageValue(name="stale", own=Report(job_id="away")),
                    PageValue(name="tool", read=Read(tool="private-tool", args={"account": "private"}, asks=True)),
                ],
            ),
            made_at=datetime.now(UTC),
        )
        journal.make(session, widget)
        journal.make(other, widget.model_copy(update={"title": "Private other title"}))
        [item] = run(kernel, "workflow", session_id=session).widgets
        assert (item.title, item.job_ids, item.status) == ("Same title", ["here"], "needs_approval")
        assert item.id == widget.artifact_id
        assert item.on_today
        assert item.on_top
        assert item.on_device
        assert "private" not in item.model_dump_json().lower()
        updated = widget.model_copy(update={"shows": GivenValue(value="Private reading"), "places": []})
        journal.change(session, item.id, lambda _: updated, Author(after_reading=True))
        journal.say(session, item.id, GivenValue(value="Private update"), THE_PERSON)
        last = crud.repository.control_read(session).events[-1]
        [item] = run(kernel, "workflow", session_id=session).widgets
        assert (item.title, item.job_ids, item.status, item.updated_at) == ("", [], "hidden", last.ts)
        assert not item.on_today
        assert not item.on_top
        journal.change(session, item.id, lambda old: old.model_copy(update={"shows": Report(job_id="here")}))
        assert run(kernel, "workflow", session_id=session).widgets[0].job_ids == ["here"]
        with crud.repository.control_writer(session) as writer:
            writer.append("artifact.saved", data={"artifact_id": "art-ffffffff"})
        assert [each.id for each in run(kernel, "workflow", session_id=session).widgets] == [item.id]
        journal.remove(session, item.id)
        assert not run(kernel, "workflow", session_id=session).widgets


@pytest.mark.parametrize("permissions", [set(), {"private:read"}, {"private:write"}])
def test_workflow_requires_both_scopes_at_a_remote_device(make_kernel, permissions):
    kernel = make_kernel(builtins=True)
    user = kernel.resolve(CurrentUser)
    with user.local("cli"):
        session = kernel.resolve(SessionCrud).new_chat("create", "Pip").session_id
    identity = CallIdentity(user.owner(), "web-device", "device", "hz-web", frozenset(permissions))
    with user.using(identity), calling(Caller("person", "web-device")), pytest.raises(HeinzelError):
        run(kernel, "workflow", session_id=session)


def test_reading_workflow_creates_no_files_and_refuses_a_retired_heinzel(make_kernel):
    kernel = make_kernel(builtins=True)
    user, crud = kernel.resolve(CurrentUser), kernel.resolve(SessionCrud)
    with user.using(at_the_app(user)), calling(Caller("person", "web-session")):
        session = crud.new_chat("create", "Pip").session_id
        files = shared_folder(kernel.settings) / FILES
        journal = Commands(kernel, crud, session).record_list(None)
        assert not files.exists()
        assert not journal.exists()
        assert not run(kernel, "workflow", session_id=session).changes
        assert not files.exists()
        assert not journal.exists()
        crud.retire(session, "ended")
        with pytest.raises(HeinzelError, match="retired"):
            run(kernel, "workflow", session_id=session)


def test_workflow_shows_a_shared_change_without_assigning_it_to_one_heinzel(pip):
    record = pip.hands.record()
    record.look()
    (pip.space / "plan.txt").write_text("never returned")
    record.look([Whose(pip.session, "a", "One"), Whose("hz-other", "b", "Two")])
    with pip.user.using(at_the_app(pip.user)), calling(Caller("person", "web-session")):
        graph = run(pip.kernel, "workflow", session_id=pip.session)
    [change] = graph.changes
    assert (change.path, change.uncertain, change.connected) == ("Files/plan.txt", True, False)
    assert "never returned" not in graph.model_dump_json()


def test_workflow_keeps_active_own_entries_and_only_recent_connected_file_metadata(make_kernel):
    kernel = make_kernel(builtins=True)
    user, crud = kernel.resolve(CurrentUser), kernel.resolve(SessionCrud)
    with user.using(at_the_app(user)), calling(Caller("person", "web-session")):
        session = crud.new_chat("create", "Pip").session_id
        entry = OwnEntry(
            entry_id="own-check", what="Review stock", prompt="Private task", when=OwnWhen(times=["12:00"])
        )
        OwnJournal(crud).save_entry(session, entry)
        hands = HandsJournal(crud)
        for index in range(22):
            doc = StoredFile(
                ref=f"opaque-{index}", title=f"Report {index}", url="https://example.test/private", kind="text"
            )
            hands.did(session, "", FileDone(did="make", after=doc), "Private record")
        doc = doc.model_copy(update={"title": "Latest report"})
        hands.did(session, "", FileDone(did="change", after=doc), "Private update")
        gone = hands.did(session, "", FileDone(did="trash", after=doc), "Private removal")
        hands.end(session, gone)
        graph = run(kernel, "workflow", session_id=session)
        [own] = graph.jobs
        assert own.title == "Review stock"
        assert own.last_run is None
        assert graph.more
        assert len(graph.changes) == 20
        first = graph.changes[0]
        assert (first.path, first.what, first.connected, first.uncertain) == ("Latest report", "changed", True, False)
        assert all(item.path != "Report 21" for item in graph.changes)
        assert all(word not in graph.model_dump_json() for word in ("Private", "opaque-", "example.test"))


@on_a_mac
def test_workflow_distinguishes_a_watched_file_from_evidence_of_a_change(maker):
    with maker.user.using(at_the_app(maker.user)), calling(Caller("person", "web-session")):
        [file] = maker.makes("Pack", {"name": "packing.txt", "content": "tent"})
        maker.makes("Check", {"file": file["file"], "content": "sleeping bag"})
        [change] = run(maker.kernel, "done-files", session_id=maker.session).files
        evidence = run(maker.kernel, "workflow", session_id=maker.session)
        [record] = evidence.changes
        assert (record.path, record.what, record.at) == (f"{change.where}/packing.txt", "changed", change.at)
        assert not record.uncertain
        assert "sleeping bag" not in evidence.model_dump_json()


@pytest.mark.parametrize("name", LISTS)
@pytest.mark.parametrize("kind", ["heinzel", "local-agent", "token", "daemon"])
def test_no_agent_looks_back_even_with_the_app_s_session(through, name, kind):
    assert through(name) is not None
    with pytest.raises(HeinzelError, match="no agent does it for you"):
        through(name, Caller(kind, "someone"))


@pytest.mark.parametrize("name", LISTS)
def test_another_person_sees_nothing_of_it(through, name):
    with pytest.raises(HeinzelError):
        through(name, owner=Principal("u-" + "a" * 32))


@pytest.mark.parametrize("name", LISTS)
def test_no_agent_is_offered_the_lists(make_kernel, name):
    lets = make_kernel(builtins=True).lets(OperationLet)
    [let] = [let for record, let in lets if (record.qualname, let.name) == ("heinzel", name)]
    assert let.heads is not None
    assert (let.private, "mcp" in let.heads) == (True, False)


@pytest.mark.parametrize(
    "secret",
    [
        "ghp_" + "a1B2" * 6,
        "pin: 48215",
        "Bearer " + "plums-" * 3,
        "--token larch77plum",
        "-u mira:larch77plum",
        "login mira password larch77plum",
        "TAN 48215",
        "48215 is your code",
        "eyJ" + "plumcake" + "." + "plumcake" * 2,
        "mysql -plarch77plum",
        "wifi key: larch77plum",
    ],
)
def test_a_key_behind_a_line_break_is_found_in_json_as_well(secret):
    """What a server answers is often JSON, in which a line break is a sign and a letter."""
    word = max(secret.replace("mysql -p", "").replace("mira:", "").split(), key=lambda each: (len(each), each))
    word = "48215" if "48215" in secret else word
    for text in (f"See\n{secret}\nthere", json.dumps({"says": f"See\n{secret}\nthere"})):
        assert word not in hidden(text), text
        assert "See" in hidden(text)
    assert hidden("a\\nbasic plan and a pin") == "a\\nbasic plan and a pin"
