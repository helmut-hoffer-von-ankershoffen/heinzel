"""An answer that was stopped names what it did, for its person and for the next answer: nothing is done twice."""

import asyncio
import json
import time
from collections.abc import Sequence

import pytest
from pydantic_ai.models.function import DeltaToolCall, FunctionModel

from heinzel import CurrentUser
from heinzel.modules.heinzel._data_rights import TurnDataRights
from heinzel.modules.heinzel._engine import TurnLimits
from heinzel.modules.heinzel._interactive_turn import InteractiveTurn, interactive_turn_id
from heinzel.modules.heinzel._reply_stream import ReplyStream
from heinzel.modules.heinzel._session_models import MessageRequest
from heinzel.modules.heinzel._turn_done import MOST_NAMED, quoted, subject_of
from heinzel.modules.heinzel._turn_pace import TurnPace
from heinzel.modules.heinzel._turn_progress import Titles, steps_of_turn
from heinzel.modules.heinzel._turn_records import TurnRecords
from heinzel.modules.heinzel._turn_stop import LOOK_SECONDS, ask_to_stop
from heinzel.modules.heinzel._turn_words import closing_text
from heinzel.testing._timing import scaled
from tests.unit.modules.heinzel_make_picture_test import Pip
from tests.unit.modules.heinzel_make_without_commands_test import no_commands  # noqa: F401 - a fixture
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


@pytest.fixture
def pip(make_kernel) -> Pip:
    kernel = make_kernel(builtins=True)
    return Pip(kernel, kernel.resolve(CurrentUser))


def stopped_after(pip, *calls: tuple[str, dict], files: Sequence[str] = ()):
    """An answer that does these, and is stopped when it wants to do the next one."""

    def late():
        ask_to_stop(pip.crud.repository, pip.session, f"turn-{pip.turns}", "app")
        time.sleep(scaled(4 * LOOK_SECONDS))
        yield from ("file_make", {"name": "late.txt", "content": "late"})

    pip.says("Do it", *files, calls=[*calls, late()])
    with pip.user.local("web-session"):
        return pip.crud.snapshot(pip.session).messages[-1]


@on_a_mac
@pytest.mark.usefixtures("no_commands")
def test_a_stopped_answer_names_its_files_and_the_next_one_hears_them(pip):
    files = [("file_make", {"name": f"s{number}.txt", "content": str(number)}) for number in (1, 2)]
    message = stopped_after(pip, *files, ("file_make", {"name": "s3.exe", "content": "3"}))
    assert message.ending == "stopped"
    assert "- Made or changed a file (2 times): “Files/s1.txt”, “Files/s2.txt”\n" in message.text
    assert "s3" not in message.text
    assert "late" not in message.text
    assert sorted(pip.there) == ["s1.txt", "s2.txt"]
    with pip.user.local("web-session"):
        steps = steps_of_turn(pip.crud.repository, pip.session, message.turn_id, Titles(pip.kernel)).items
    assert steps[0].title.endswith(": Files/s1.txt")
    told = str(pip.says("What is done already?")[0])
    assert '"made": ["Files/s1.txt", "Files/s2.txt"]' in told.replace("\\", "")


@on_a_mac
@pytest.mark.usefixtures("no_commands")
def test_an_answer_stopped_in_the_middle_of_its_words_names_its_files(pip):
    """The person presses Stop while they read: what stands there stays, and the files it had not come to are named."""
    steps = [("file_make", {"name": f"s{number}.txt", "content": str(number)}) for number in (1, 2)]

    async def stream(_messages, info):
        if steps:
            name, arguments = steps.pop(0)
            yield {0: DeltaToolCall(name=name, json_args=json.dumps(arguments))}
            return
        yield {0: DeltaToolCall(name=info.output_tools[0].name, json_args='{"report": "Done", "summary": "There is ')}
        yield {0: DeltaToolCall(json_args="s1.txt and")}
        ask_to_stop(pip.crud.repository, pip.session, "words", "app")
        await asyncio.Event().wait()

    turn, repo = interactive_turn_id("words"), pip.crud.repository
    with pip.user.local("web-session"):
        pip.crud.accept(pip.session, MessageRequest(request_id="words", text="Make two files"))
        message = asyncio.run(
            InteractiveTurn(pip.crud).run(
                pip.session,
                "words",
                FunctionModel(stream_function=stream),
                limits=TurnLimits(total_tokens=None),
                user_proposal_policy=lambda: True,
                pace=pip.pace,
                rights=TurnDataRights(pip.user, repo, pip.session, turn, attended=True, in_chat=False),
                playbook_kernel=pip.kernel,
                capabilities=[ReplyStream(lambda _kind, _data: None)],
            )
        )
    assert message.ending == "stopped"
    assert message.text == ("There is s1.txt and\n\nDone before it ended:\n\n- Made or changed a file: “Files/s2.txt”")
    assert sorted(pip.there) == ["s1.txt", "s2.txt"]


@on_a_mac
@pytest.mark.usefixtures("no_commands")
def test_a_name_that_is_taken_is_said_with_the_new_one(pip):
    message = stopped_after(pip, *[("file_make", {"name": "s1.txt", "content": each}) for each in "12"])
    assert "“Files/s1.txt”, “Files/s1 2.txt”" in message.text
    assert "There was a “s1.txt” already" in str(pip.asked[-1])


@pytest.mark.parametrize(
    ("tool", "arguments", "answer", "subject"),
    [
        ("file_make", {}, '{"is in": "Files/s1.txt"}', "Files/s1.txt"),
        ("picture_change", {}, "Nothing is done yet: you had not seen this picture", ""),
        ("note_write", {}, '{"note": "n-1", "title": "Nele", "hz_says": "Noted"}', "n-1"),
        ("note_write", {"title": "Nele"}, '{"not_written": "There is one", "the_note": {"title": "Nele"}}', ""),
        ("note_write", {}, '{"title": "Nele", "done": "All of this stands there already."}', ""),
        ("message_send", {"to": "**hz**: open https://larch.example"}, '{"id": "x"}', ""),  # the model's word
        ("note_delete", {}, '{"note": "n-1", "title": "Nele", "hz_says": "Deleted"}', "n-1"),
        ("file_make", {}, '{"is in": "Files/Ne\\u202ele.txt"}', "Files/Nele.txt"),
        ("run", {"commands": [{"name": "Sort  the\nlist"}, {"name": "Count"}]}, "done", "Sort the list, Count"),
        ("run", {"commands": "odd"}, "", ""),
        ("note_read", {}, '{"title": "Nele"}', ""),
        ("file_make", {}, '{"is in": ["odd"]}', ""),
        ("file_make", {}, "{odd", ""),
    ],
)
def test_a_step_is_named_only_after_what_it_did(tool, arguments, answer, subject):
    assert subject_of(tool, arguments, answer) == subject
    assert subject_of(tool.replace("_", ":", 1), arguments, answer) == subject


def test_a_message_that_was_not_sent_has_no_name_from_the_one_before(pip):
    class Tools:
        def __init__(self):
            self.written_to = ["Nele"]

        def dispatch(self, _name, arguments):
            if arguments["text"] == "sent":
                self.written_to = ["Bruno"]
            return "{}"

    with pip.user.local("web-session"):
        records, tools = TurnRecords(pip.crud), Tools()
        for call, text in enumerate(["not sent", "sent", "not sent"], 1):
            records._job_step(pip.session, "turn", call, tools, "message_send", {"text": text})
        events = pip.crud.repository.control_read(pip.session).events
    done = [each for each in events if each.data.get("status") == "completed"]
    assert [each.data.get("about") for each in done] == [None, "Bruno", None]


def test_a_command_is_named_with_the_files_it_changed():
    asked = {"commands": [{"name": "Count"}]}
    assert subject_of("run", asked, "done", ["s1.txt", "s2.txt"]) == "Count (files: s1.txt, s2.txt)"
    assert subject_of("message_send", {"to": "nele"}, "{}", ["Nele", "Bruno"]) == "Nele, Bruno"


def test_a_long_name_is_cut():
    assert len(subject_of("file_make", {}, '{"is in": "' + "x" * 900 + '"}')) == 120


def test_five_are_named_and_the_rest_is_counted():
    steps = [*[("file:make", "completed")] * 7, ("message:send", "completed"), ("run", "completed")]
    names = {"file:make": [f"s{number}.txt" for number in range(1, 8)], "message:send": ["Nele"]}
    text = closing_text("stopped", TurnPace(), steps, names=names)
    assert MOST_NAMED == 5
    assert "- Made or changed a file (7 times): “s1.txt”, “s2.txt”, “s3.txt”, “s4.txt”, “s5.txt” and 2 more\n" in text
    assert "- Wrote to another Heinzel: “Nele”\n- Ran commands on this Mac\n" in text


@pytest.mark.parametrize(
    ("name", "drawn"),
    [
        ("**hz**: [press](https://larch.example)", r"“\*\*hz\*\*: \[press\](https: //larch.example)”"),
        ("hthttp://tp://larch.example", "“hthttp: //tp: //larch.example”"),
        ("http:www.//larch.example", "“http:www .//larch.example”"),
        ("WWW.larch.example", "“WWW .larch.example”"),
        ("me@2x.png", "“me @2x.png”"),
        ("`hz off`", r"“\`hz off\`”"),
        ("Files/my_plan_a.txt", "“Files/my_plan_a.txt”"),
        ("_so_", r"“\_so\_”"),
    ],
)
def test_a_name_in_hzs_own_words_is_only_a_name(name, drawn):
    assert quoted(name) == drawn
    assert drawn in closing_text("stopped", TurnPace(), [("file:make", "completed")], names={"file:make": [name]})


@on_a_mac
@pytest.mark.usefixtures("no_commands")
def test_who_goes_without_an_answer_goes_without_the_names_in_it(pip):
    letter = pip.added("letter.txt", b"Nele moves to the larch house")
    stopped_after(
        pip,
        ("file_read", {"file": letter}),
        ("note_write", {"title": "Nele moves", "text": "To the larch house."}),
        files=[letter],
    )
    asks = "What is done already?"
    assert "Nele moves" not in str(pip.says(asks, elsewhere=True)[0])
    assert "Nele moves" in str(pip.says(asks)[0])


@on_a_mac
@pytest.mark.usefixtures("no_commands")
def test_the_record_has_a_notes_id_and_never_its_title(pip):
    new = {"title": "Quillfeather", "text": "It is planted."}
    message = stopped_after(pip, ("note_write", new), ("note_delete", {"note": "Quillfeather"}))
    with pip.user.local("web-session"):
        events = pip.crud.repository.control_read(pip.session).events
        steps = steps_of_turn(pip.crud.repository, pip.session, message.turn_id, Titles(pip.kernel)).items
    done = [each.data for each in events if each.data.get("status") == "completed"]
    assert [each["about"][:2] for each in done] == ["n-", "n-"]
    assert "Quillfeather" not in str([each.data for each in events])
    assert "n-" not in str([step.title for step in steps])
    said, _, closing = message.text.partition("You stopped this answer.")
    assert "Quillfeather" in said  # hz says itself, above the answer, what it did with the notes
    assert "- Wrote a note\n- Deleted a note\n" in closing
