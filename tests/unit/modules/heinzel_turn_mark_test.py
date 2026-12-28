"""Whose words a tool's answer is, said in one place (ADR 0193): a new tool that says nothing about it turns red."""

import pytest

from heinzel import CurrentUser
from heinzel.modules.heinzel._data_rights import TurnDataRights
from heinzel.modules.heinzel._direct_tools import turn_toolbox
from heinzel.modules.heinzel._job_models import HeinzelJob, JobWhen
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_models import NoteBy, Whose
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._skill_shelf import SkillShelf
from heinzel.modules.heinzel._turn_mark import OWN_WORDS, SAYS_ITSELF, heard, is_named
from tests.unit.modules.heinzel_job_cases_test import Life
from tests.unit.modules.heinzel_message_test import FunctionModel, Plugin, Settings, crew, service

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
__all__ = ["crew"]
UNNAMED = "Say in _turn_mark.py whose words the answer of each of these is"


class Marked:
    """Rights that keep what they are told."""

    def __init__(self) -> None:
        self.heard: list[str] = []

    def note_stranger(self, where: str) -> None:
        self.heard.append(where)


@pytest.fixture
def every_flag(monkeypatch):
    monkeypatch.setenv("HZ_FEATURES", "heinzel_things,heinzel_hands")


def test_a_tool_nobody_has_named_counts_as_a_stranger():
    rights = Marked()
    assert heard("skill_read", rights)
    assert heard("mcp__hz__artifact_open", rights)
    assert heard("google_file_read", rights)
    assert heard("local_model", rights)
    assert rights.heard == ["tool"] * 4
    assert not heard("wake_me", rights)
    assert not heard("mcp__external__call", rights)
    assert not heard("job:tell", rights)
    assert rights.heard == ["tool"] * 4
    assert not OWN_WORDS & SAYS_ITSELF


@pytest.mark.parametrize("looks", ["drive_find", "drive_read"])
def test_what_a_look_into_the_files_brings_is_a_strangers(looks):
    rights = Marked()
    assert is_named(looks)
    assert heard(looks, rights)
    assert rights.heard == ["tool"]
    assert looks not in OWN_WORDS | SAYS_ITSELF


@pytest.mark.parametrize("does", ["calendar_free", "calendar_put", "calendar_change", "drive_make", "drive_change"])
def test_what_answers_in_hz_s_own_words_marks_the_turn_itself(does):
    assert does in SAYS_ITSELF


@pytest.mark.usefixtures("every_flag")
def test_every_tool_of_hz_and_of_its_operations_is_named(make_kernel):
    kernel = make_kernel(builtins=True)
    user = kernel.resolve(CurrentUser)
    with user.local("cli"):
        crud = kernel.resolve(SessionCrud)
        session = crud.new_chat("new", "Pip").session_id
        rights = TurnDataRights(user, crud.repository, session, "one", attended=True)
        box = turn_toolbox(kernel, session, crud.repository.principal_id, attended=True, rights=rights)
        names = [tool.name for tool in box.pydantic_tools(pictures=True, record=lambda *_: None)]
    assert len(names) > 30
    assert not [name for name in names if not is_named(name)], UNNAMED


@pytest.mark.usefixtures("every_flag")
def test_every_tool_of_a_chat_and_of_a_woken_turn_is_named(crew):
    offered: set[str] = set()

    def model(messages, info):
        offered.update(tool.name for tool in info.function_tools)
        return crew.model(messages, info)

    crew.chat = service(
        crew.crud, crew.user, Plugin(lambda name: FunctionModel(model, model_name=name)), Settings(), []
    )
    crew.chat._playbook_kernel = crew.kernel
    crew.wakes._chat = crew.chat
    session = crew.make("Nele")
    crew.minds = {"Helmi": lambda _: "Yes.", "Nele": lambda _: "Heard."}
    crew.says("Hello.")
    assert crew.wakes.ended(session, "It has ended.", outside=False, mark="c-1", wait=True)
    assert {"message_send", "note_read", "wake_me", "job_tell"} <= offered
    assert not sorted(name for name in offered if name != "use_tool" and not is_named(name)), UNNAMED


@pytest.mark.usefixtures("every_flag")
def test_every_tool_of_a_jobs_own_run_is_named(make_kernel):
    """A run has tools of its own; those for notes and skills only once there are any."""
    kernel = make_kernel(builtins=True)
    with kernel.resolve(CurrentUser).local("cli"):
        NoteBook(kernel).make(Whose(NoteBy()), "Plants", "The fern is dry.")
        SkillShelf(kernel).make(NoteBy(), "water-the-plants", "Water the plants. Use it when they are dry.", "1. Look.")
        life = Life(kernel)
        when = JobWhen(every_minutes=60)
        life.run(HeinzelJob(job_id="plants", title="The plants", task="See to them.", when=when, tell="every-time"))
    assert {"skill_open", "skill_write", "note_read"} <= life.offered
    assert not sorted(name for name in life.offered if name != "use_tool" and not is_named(name)), UNNAMED


@pytest.mark.parametrize(("tool", "stranger"), [("skill_read", True), ("wake_me", False)])
def test_the_answer_of_a_tool_is_marked_in_the_turn_that_got_it(crew, tool, stranger):
    """The one place a turn's own tools pass: the mark stands before the model has the answer."""
    crew.minds = {"Helmi": lambda heard: (tool, {}) if not heard.answers else "Done."}
    crew.says("Go on.")
    events = crew.crud.repository.control_read(crew.helmi).events
    assert any(e.data.get("where") == "tool" for e in events) is stranger
