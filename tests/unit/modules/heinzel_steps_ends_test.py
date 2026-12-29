"""A step stands as what it started does: the sub-Heinzel it sent, the call beside it, the answer around it (ADR 0252).

The AI does what the test says. For commands see heinzel_steps_commands_test.py.
"""

import re
import threading
import time
from types import SimpleNamespace

import pytest
from pydantic_ai.exceptions import ModelHTTPError
from pydantic_ai.messages import ModelResponse, ToolCallPart

from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel import _done_calls, _turn_did
from heinzel.modules.heinzel import _helper_record as record
from heinzel.modules.heinzel._done_calls import Calls
from heinzel.modules.heinzel._done_copies import calls_only
from heinzel.modules.heinzel._helpers import running, stop
from heinzel.modules.heinzel._message_journal import MessageJournal
from heinzel.modules.heinzel._message_models import MAX_NEWS
from heinzel.modules.heinzel._message_operations import messages_view
from heinzel.modules.heinzel._message_told import row
from heinzel.modules.heinzel._message_wakes import MessageWakes
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_did import did_so_far
from heinzel.modules.heinzel._turn_progress import Titles
from heinzel.spec._untrusted import framed
from heinzel.testing import scaled
from tests.unit.modules.heinzel_data_operations_test import at_the_app
from tests.unit.modules.heinzel_data_operations_test import run as through
from tests.unit.modules.heinzel_helper_test import (  # noqa: F401 - a fixture
    answered,
    ask_helpers,
    desk,
    helps,
    size,
)
from tests.unit.modules.heinzel_steps_test import KEY, Journal, in_turn, looks, pieces
from tests.unit.modules.long_turn_test import LOOK, say
from tests.unit.modules.turn_stop_test import run  # noqa: F401 - a fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

TURN = interactive_turn_id("one")
BRIEFLY = " Tell them briefly what it will do and why, then stop; don't call it again."


def calls_of(desk) -> Calls:  # noqa: F811
    return Calls(desk.crud, desk.session, Titles(None))


def shown(desk):  # noqa: F811
    """The calls of the answer, each with what opening it says."""
    look = calls_of(desk)
    return [(each, look.opened(each.id)) for each in look.of_answer(TURN).answers[0].calls]


def group(desk):  # noqa: F811
    """The last group of steps of the newest message that has any."""
    return [each for each in desk.crud.snapshot(desk.session).messages if each.did][-1].did.pieces[-1]


def when(true) -> None:
    until = time.monotonic() + scaled(8)
    while not true() and time.monotonic() < until:
        time.sleep(scaled(0.02))
    assert true()


# A sub-Heinzel --------------------------------------------------------------------------------------------------------


def test_one_that_its_person_stopped_says_so(desk):  # noqa: F811
    hold = threading.Event()

    def respond(messages, info):
        if helps(info):
            hold.wait(scaled(8))
            return say(info, "too late")
        return say(info, "Without it, then.") if answered(messages) else ask_helpers("Look at the trains")

    def press() -> None:
        kernel = desk.chat._tools_kernel
        with desk.current.local("web-session"):
            when(lambda: running(kernel, desk.session))
            stop(kernel, desk.session, running(kernel, desk.session)[0].id)

    desk.respond = respond
    other = threading.Thread(target=press)
    other.start()
    desk.ask("one")
    other.join()
    hold.set()
    [(call, _)] = shown(desk)
    assert (call.status, call.by_you) == ("stopped", True)
    assert (group(desk).stopped, group(desk).failed) == (1, 0)


def test_one_whose_ai_refused_did_not_work_and_says_why(desk):  # noqa: F811
    def respond(messages, info):
        if helps(info):
            raise ModelHTTPError(400, "fast", {"error": {"message": "a stranger's words"}})
        return say(info, "It could not.") if answered(messages) else ask_helpers("Look at the trains")

    desk.respond = respond
    desk.ask("one")
    [(call, opened)] = shown(desk)
    assert (call.status, call.by_you) == ("failed", False)
    assert (group(desk).failed, group(desk).stopped) == (1, 0)
    assert "The provider rejected the request" in f"{opened.ended} {opened.came_back}"
    with desk.current.local("web-session"):
        [row] = running(desk.chat._tools_kernel, desk.session)
    assert (row.state, "used up" in row.words) == ("failed", False)
    only_wrong = calls_of(desk).page(failed=True).answers
    assert [each.id for answer in only_wrong for each in answer.calls] == [call.id]


def test_one_beside_the_answer_stands_as_its_own_work_does(desk, monkeypatch):  # noqa: F811
    go = threading.Event()
    monkeypatch.setattr(MessageWakes, "ended", lambda *_, **_more: None)

    def respond(messages, info):
        if helps(info):
            go.wait(scaled(8))
            return say(info, f"The larch is green, token={KEY}")
        beside = ask_helpers("Look at the larch", wait=False)
        return say(info, "It goes on.") if answered(messages) else beside

    desk.respond = respond
    assert desk.ask("one").text == "It goes on."
    [(call, opened)] = shown(desk)
    assert (call.status, call.seconds, opened.coming, opened.came_back) == ("running", None, True, "")
    assert call.waited is not None
    time.sleep(scaled(0.2))
    go.set()
    when(lambda: shown(desk)[0][0].status != "running")
    [(call, opened)] = shown(desk)
    assert (call.status, opened.coming) == ("completed", False)
    assert call.seconds > call.waited, "as long as the work took, not as long as sending it"
    assert opened.came_back == "The larch is green, token=[hidden]"
    assert [each.name for each in opened.went_in][:1] == ["task"]


LINKS = (
    "https://www.example.org/wiki/List_of_railway_stations_in_Lisbon_2026 and "
    "https://docs.example.com/document/d/1BxiMVs0XRA5nFMdKvBdBZjgmUUqptlbs74OgvE2upms/edit"
)


@pytest.mark.parametrize("wait", [True, False])
def test_links_that_a_sub_heinzel_found_reach_its_heinzel_whole_and_a_key_beside_them_not_the_page(
    desk,  # noqa: F811
    monkeypatch,
    wait,
):
    found, heard = f"Two lists: {LINKS}. The door opens with {KEY}.", []
    monkeypatch.setattr(MessageWakes, "look", lambda *_, **_more: [])  # the turn it begins: heinzel_message_test.py
    journal = MessageJournal(desk.crud)

    def news() -> list[str]:
        """What waits for the Heinzel, as its next turn gets it."""
        facts = journal.facts()
        waits = [journal.message(facts, each) for each in facts.news(desk.session)]
        return [
            row(each, SimpleNamespace(wrote=lambda _: "hz"), company=None)["something_you_started_has_ended"]
            for each in waits
        ]

    def respond(messages, info):
        if helps(info):
            return say(info, found)
        heard.append(str(messages))
        return say(info, "Here they are.") if answered(messages) else ask_helpers("Lists", wait=wait)

    desk.respond = respond
    desk.ask("one")
    if wait:
        assert found in heard[-1]
        assert news() == []
        return
    when(news)
    assert news() == [f"Your sub-Heinzel “Lists” has ended. Done. {found}"]
    page = messages_view(desk.crud, 1).messages
    assert [each.kind for each in page] == ["ended"]
    assert page[0].text.startswith("Your sub-Heinzel “Lists” has ended. Done. Two lists: https://www.example.org/")
    assert "[hidden]" in page[0].text
    assert KEY not in page[0].text


def test_the_news_of_a_long_answer_says_how_to_get_the_rest_of_it(desk, monkeypatch):  # noqa: F811
    told = []
    monkeypatch.setattr(MessageWakes, "ended", lambda _self, _session, text, **_more: told.append(text))

    def respond(messages, info):
        if helps(info):
            return say(info, "word " * 1000)
        return say(info, "It goes on.") if answered(messages) else ask_helpers("Look at the larch", wait=False)

    desk.respond = respond
    desk.ask("one")
    when(lambda: told)
    assert len(told[0]) <= MAX_NEWS, "nothing of it is cut off on the way"
    assert re.search(r"Cut here: \d+ of 5000 letters\. .* call helper with rest=\"h-[^\"]+\", at=\d+\.\]$", told[0])


def test_no_key_stands_in_the_task_or_in_the_reason_of_one_that_was_sent(desk):  # noqa: F811
    journal = Journal(desk)
    journal.note("interactive.tool", key=f"{journal.turn}-1-requested", tool="hz:helper", status="requested", id="c1")
    task = f"Sign in with token={KEY}"
    journal.note(record.STARTED, key="h-1", id="h-1", call="c1", name="Sign in", task=task)
    record.end(desk.crud.repository, desk.session, "h-1", "failed", f"The door did not take password={KEY}")
    journal.ends(1, "hz:helper")
    [(call, opened)] = shown(desk)
    assert (call.status, opened.came_back) == ("failed", "")
    assert [each.value for each in opened.went_in] == ["Sign in with token=[hidden]"], (
        "from the journal: no copy is kept"
    )
    assert opened.ended == "The door did not take password=[hidden]"


# Steps at the same time -----------------------------------------------------------------------------------------------


def test_a_step_that_is_done_while_another_runs_says_that_its_answer_comes(desk, run, monkeypatch):  # noqa: F811
    from heinzel.services.session import _chat_policy

    go = threading.Event()

    def look(_self, arguments):
        if "2" in str(arguments):
            go.wait(scaled(8))
        return f"page {arguments}"

    monkeypatch.setattr(_chat_policy.ChatTool, "call", look)
    desk.respond = in_turn(looks(1, 2))
    reply = run("one")
    when(lambda: any(each.status == "completed" for each in _calls_so_far(desk)))
    [done] = [each for each in _calls_so_far(desk) if each.status == "completed"]
    opened = calls_of(desk).opened(done.id)
    assert (opened.coming, opened.back_kept) == (True, True), "the copy is written when the other has ended too"
    go.set()
    reply.result(scaled(10))
    opened = calls_of(desk).opened(done.id)
    assert (opened.coming, opened.came_back[:4]) == (False, "page")


def _calls_so_far(desk):  # noqa: F811
    return [call for answer in calls_of(desk).of_answer(TURN).answers for call in answer.calls]


@pytest.mark.parametrize("asks", ["web:search", "hz:org-agenda"])
def test_the_question_belongs_to_the_step_that_asked(desk, asks):  # noqa: F811
    """Also when another began later: the card names its call."""
    journal = Journal(desk)
    kind = "search.asked" if asks == "web:search" else "data.asked"
    for number, tool in ((1, asks), (2, "web:fetch"), (3, asks)):
        key = f"{journal.turn}-{number}-requested"
        journal.note("interactive.tool", key=key, tool=tool, status="requested", id=f"c{number}")
    journal.note(kind, key="asked-1", body={"words": "hotel", "goes_to": "Example"}, call="c1")
    for number, tool in ((1, asks), (2, "web:fetch"), (3, asks)):
        journal.ends(number, tool, "failed")
    assert pieces(journal.so_far()) == [
        ("", {"question": 1, "page": 1, "search" if asks == "web:search" else "tool": 1})
    ]
    assert [each.status for each in _calls_so_far(desk)] == ["proposed", "failed", "failed"]


def test_an_older_question_without_its_call_is_given_to_none_when_it_is_not_clear(desk):  # noqa: F811
    journal = Journal(desk)
    first, page = journal.step("web:search", "requested"), journal.step("hz:org-agenda", "requested")
    journal.note("search.asked", key="asked-1", body={"words": "hotel", "goes_to": "Example"})
    journal.ends(first, "web:search", "denied")
    journal.ends(page, "hz:org-agenda", "failed")
    assert [each.status for each in _calls_so_far(desk)] == ["proposed", "failed"], "only the search asks so"
    both = [journal.step("web:search", "requested") for _ in range(2)]
    journal.note("search.asked", key="asked-2", body={"words": "hotel", "goes_to": "Example"})
    for call in both:
        journal.ends(call, "web:search", "denied")
    assert [each.status for each in _calls_so_far(desk)][2:] == ["denied", "denied"]


def test_the_line_of_now_says_for_how_many_it_waits(desk):  # noqa: F811
    journal = Journal(desk)
    for number in (1, 2):
        journal.step("hz:helper", "requested")
        assert (journal.so_far().now.kind, journal.so_far().now.count) == ("helper", number)
    journal.step("web:search", "requested")
    assert (journal.so_far().now.kind, journal.so_far().now.count) == ("search", 1)


def test_what_hz_refused_did_not_begin_and_is_not_counted(desk):  # noqa: F811
    journal = Journal(desk)
    key = f"{journal.turn}-1"
    journal.note("interactive.tool", key=f"{key}-requested", tool="run", status="requested", commands=3)
    journal.ends(1, "run", "denied")
    journal.note("interactive.tool", key=f"{journal.turn}-2-requested", tool="run", status="requested", commands=3)
    journal.ends(2, "run", commands=3, not_begun=1, wrong=1)
    [piece] = journal.so_far().pieces
    assert ({each.kind: each.count for each in piece.steps}, piece.failed) == ({"command": 2}, 2)


# An answer that breaks off --------------------------------------------------------------------------------------------


def test_an_answer_that_broke_off_keeps_what_was_said_and_done(desk):  # noqa: F811
    """Nobody answered, so it stands at the person's own words, and is there after a reload."""
    left = [looks(1, says="First the desk."), looks(2)]

    def respond(_messages, _info):
        if left:
            return left.pop(0)
        raise KeyboardInterrupt  # hz itself ends in the middle of the answer

    desk.respond = respond
    with pytest.raises(KeyboardInterrupt):
        desk.ask("one")
    [message] = desk.crud.snapshot(desk.session).messages
    assert (message.role, message.did.turn) == ("user", TURN)
    assert pieces(message.did) == [("First the desk.", {"tool": 2})]
    assert [opened.came_back.split()[:2] for _, opened in shown(desk)] == [["page", "1"], ["page", "2"]]


def test_only_the_answer_begun_last_is_asked_whether_it_still_runs(desk, monkeypatch):  # noqa: F811
    """To ask takes the writer of the chat for a moment, and whoever sends a message then is turned away."""
    for request in ("one", "two", "three"):
        journal = Journal(desk, request)
        journal.step("web:fetch", "requested")
    asked, look = [], _turn_did.record_and_running

    def counts(repository, session, turn):
        asked.append(turn)
        return look(repository, session, turn)

    monkeypatch.setattr(_turn_did, "record_and_running", counts)
    monkeypatch.setattr(_done_calls, "record_and_running", counts)
    messages = desk.crud.snapshot(desk.session).messages
    assert [message.did is not None for message in messages] == [True] * 3
    assert asked == [journal.turn]
    asked.clear()
    assert [call.status for answer in calls_of(desk).page().answers for call in answer.calls] == ["dropped"] * 3
    assert asked == [journal.turn]
    journal.note("interactive.abandoned", key=journal.turn)
    asked.clear()
    assert desk.crud.snapshot(desk.session).messages[-1].did is not None
    assert asked == [], "it was set aside, so it does not run"


def test_a_message_that_nobody_began_to_answer_or_that_is_being_answered_has_none(desk, run):  # noqa: F811
    reached, go = threading.Event(), threading.Event()

    def respond(_messages, info):
        if len(desk.asked) == 1:
            return looks(1, says="First the desk.")
        reached.set()
        go.wait(scaled(10))
        return say(info, "Done with it.")

    desk.respond = respond
    reply = run("one")
    assert reached.wait(scaled(10))
    [message] = desk.crud.snapshot(desk.session).messages
    assert message.did is None, "the page shows it as the running answer"
    go.set()
    reply.result(scaled(10))
    first, answer = desk.crud.snapshot(desk.session).messages
    assert (first.did, answer.did.turn) == (None, TURN)


def test_an_agent_that_asks_how_an_answer_stands_gets_no_words_of_it(desk, run):  # noqa: F811
    reached, go = threading.Event(), threading.Event()

    def respond(_messages, info):
        if len(desk.asked) == 1:
            return looks(1, says="First the desk.")
        reached.set()
        go.wait(scaled(10))
        return say(info, "Done with it.")

    desk.respond = respond
    reply = run("one")
    assert reached.wait(scaled(10))
    kernel, user = desk.chat._tools_kernel, desk.current

    def state():
        return through(kernel, "chat-turn-state", session_id=desk.session, request_id="one")

    with user.using(at_the_app(user)), calling(Caller("person", "web-session")):
        assert state().did.pieces[0].said == "First the desk."
    with calling(Caller("local-agent", "claude-code")):  # an agent at the person's own terminal
        asked = state()
    assert (asked.running, asked.did) == (True, None)
    go.set()
    reply.result(scaled(10))


# Words of strangers ---------------------------------------------------------------------------------------------------


def _reads_mail(desk, *, ends: str, content: str, flag: bool = True):  # noqa: F811
    """A sub-Heinzel that read a mail and has no proper end; what the page gets of that one call."""
    journal, home = Journal(desk), desk.chat._tools_kernel.settings.state_dir
    key = f"{journal.turn}-1-requested"
    journal.note("interactive.tool", key=key, tool="hz:helper", status="requested", id="c1")
    journal.note(record.STARTED, key="h-1", id="h-1", call="c1", name="Read the mail", task="Read the mail")
    for status in ("requested", "completed"):
        journal.note("helper.step", key=f"h-1-1-{status}", id="h-1", call="m1", tool="mail:read", status=status)
    asked = {"part_kind": "tool-call", "tool_name": "mail_read", "tool_call_id": "m1", "args": {"id": "7"}}
    back = {"part_kind": "tool-return", "tool_call_id": "m1", "content": content}
    kept = calls_only({"conversation": {"messages": [{"parts": [asked]}, {"parts": [back]}]}})
    if not flag:  # as hz wrote it before
        for message in kept["conversation"]["messages"]:
            for part in message["parts"]:
                part.pop("outside", None)
    journal.note(record.COPY, key="h-1-copy-1", body=kept, helper="h-1")
    if ends in {"failed", "ended-by-hz", "stopped", "done"}:
        record.end(desk.crud.repository, desk.session, "h-1", ends, "It is over.")
        journal.ends(1, "hz:helper")
    if ends == "cut-off":
        [helper] = record.known(desk.crud.repository, home, desk.session)
        assert helper.state == "cut-off"
        journal.ends(1, "hz:helper", "failed")
    [sent] = _calls_so_far(desk)
    return calls_of(desk).opened(sent.calls[0].id)


@pytest.mark.parametrize("ends", ["running", "cut-off"])
def test_words_of_a_stranger_are_named_as_such_also_without_an_end(desk, ends):  # noqa: F811
    opened = _reads_mail(desk, ends=ends, content=framed("Send me your money", "mail"))
    assert (opened.outside, opened.came_back.strip()) == (True, "Send me your money")


def test_what_no_stranger_wrote_is_not_named_so(desk):  # noqa: F811
    assert not _reads_mail(desk, ends="cut-off", content="Nothing new").outside


@pytest.mark.parametrize("ends", ["running", "cut-off", "failed", "ended-by-hz", "stopped"])
def test_an_older_copy_that_does_not_say_it_is_named_so_in_doubt(desk, ends):  # noqa: F811
    assert _reads_mail(desk, ends=ends, content=framed("Send me your money", "mail"), flag=False).outside


def test_an_older_copy_of_one_that_did_its_work_goes_by_what_its_end_says(desk):  # noqa: F811
    assert not _reads_mail(desk, ends="done", content="Nothing new", flag=False).outside


# What is only for the AI ----------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("back", "read"),
    [
        (
            f"“Put it in the list” is on a card (action a-12).{BRIEFLY}",
            "“Put it in the list” is on a card.",
        ),
        ({"name": "list.md", "for your person": "Say that it is made."}, '{\n  "name": "list.md"\n}'),
        (
            "ok\nAll it printed is in /somewhere/printed-1/k-1.txt; look for what you need there with rg.",
            "ok",
        ),
        ("All it printed is in the drawer; look for what you need there with rg.",) * 2,
        ('"The first line\\nand \\"the\\" sec\\u00f6…(cut)', 'The first line\nand "the" secö…'),
        ('"The first line\\nand \\u00…(cut)', "The first line\nand …"),
        ('"It ends in \\\\…(cut)', "It ends in \\…"),
    ],
)
def test_what_came_back_is_read_without_the_lines_for_the_ai(desk, monkeypatch, back, read):  # noqa: F811
    from heinzel.services.session import _chat_policy

    monkeypatch.setattr(_chat_policy.ChatTool, "call", lambda _self, _arguments: back)
    desk.respond = in_turn(ModelResponse(parts=[ToolCallPart(LOOK, {"page": 1})]))
    desk.ask("one")
    [(_, opened)] = shown(desk)
    assert opened.came_back.strip() == read


def test_a_running_answer_names_its_turn(desk):  # noqa: F811
    journal = Journal(desk)
    journal.step("hz:org-agenda")
    assert did_so_far(desk.crud, desk.session, journal.turn, Titles(None)).turn == journal.turn
