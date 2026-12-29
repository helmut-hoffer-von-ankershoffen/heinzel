"""A folder needs the person themself: every way a yes to one can come, and what they see of it (ADR 0199)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel import _job_person
from heinzel.modules.heinzel._job_folder import agreed_servers
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_models import Access, MayFolder
from heinzel.modules.heinzel._job_person import folder_unable, folders_here, sentence, short_folder
from heinzel.modules.heinzel._job_records import ANSWERED, ASKED, facts_of
from heinzel.modules.heinzel._job_render import _ask_lines
from heinzel.modules.heinzel._job_tools import JobTools
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.services.core._person_here import PersonHere
from tests.unit.modules.folder_tools import person_here, with_a_fence
from tests.unit.modules.heinzel_job_operations_test import (  # noqa: F401 - fixtures
    CALENDAR,
    CLOCK,
    answer,
    kernel,
    session,
    through,
    user,
)

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


@pytest.fixture
def blog(tmp_path):
    made = tmp_path.resolve() / "blog"
    made.mkdir(mode=0o700)
    return Access(may=[MayFolder(folder=str(made))])


@pytest.fixture
def journal(kernel):  # noqa: F811
    return JobJournal(kernel.resolve(SessionCrud))


@pytest.fixture
def asked(user, session, journal, blog):  # noqa: F811
    """An open question about a folder, however it came to be."""
    with user.local("cli"):
        return journal.ask(session, blog, by="person")


@pytest.fixture
def new(user, session, journal, blog):  # noqa: F811
    """An open question about another Heinzel that brings a folder."""
    with user.local("cli"):
        return journal.ask(session, CLOCK.model_copy(update={"access": blog}), by="heinzel")


def heinzels(kernel, user) -> int:  # noqa: F811
    with user.local("cli"):
        return len(kernel.resolve(SessionCrud).listing().sessions)


# The yes --------------------------------------------------------------------------------------------------------------


def test_a_folder_counts_after_the_press_and_the_person_s_own_yes(kernel, through, asked, blog):  # noqa: F811
    heard = []
    kernel.bind(PersonHere, person_here("yes", heard))
    assert answer(through, asked).access == blog
    folder = short_folder(blog.may[0].folder)
    assert heard == [f"let “Pip” work by itself, with your rights and internet, in the folder “{folder}”"]
    answer(through, asked)  # the reply was lost and the app sends the press again
    assert len(heard) == 1


def remote(blog, *servers: str) -> None:
    git = Path(blog.may[0].folder) / ".git"
    git.mkdir(exist_ok=True)
    said = (f'[remote "r{number}"]\n\turl = https://{each}/a.git\n' for number, each in enumerate(servers))
    (git / "config").write_text("".join(said))


def test_the_card_names_the_servers_and_the_yes_covers_those_alone(kernel, through, asked, blog, user):  # noqa: F811
    kernel.bind(PersonHere, person_here("yes"))
    remote(blog, "example.org")
    [seen] = through("jobs").asks
    assert seen.servers == {"https": ["example.org"]}
    assert "sign-in at: example.org." in "\n".join(_ask_lines(seen))
    remote(blog, "example.org", "bank.example.net")  # a command of a chat may write there before the press
    with pytest.raises(HeinzelError, match="not the text you saw"):
        answer(through, seen)
    [again] = through("jobs").asks
    assert again.servers == {"https": ["example.org", "bank.example.net"]}
    assert answer(through, again).access == blog
    assert answer(through, again).access == blog, "the reply was lost and the app sends the press again"
    with user.local("cli"):
        crud = kernel.resolve(SessionCrud)
        events = crud.repository.control_read(asked.session_id).events
        assert agreed_servers(events, JobJournal(crud).yes(asked.session_id)) == again.servers
        assert facts_of(events).access is not None


def test_a_server_that_comes_in_while_the_mac_asks_is_not_agreed_to(kernel, through, new, blog, user):  # noqa: F811
    here = person_here("yes")
    remote(blog, "example.org")
    seen = next(ask for ask in through("jobs").asks if ask.ask_id == new.ask_id)
    kernel.bind(PersonHere, here)
    confirm = here.confirm
    here.confirm = lambda said: (confirm(said), remote(blog, "example.org", "bank.example.net"))[0]
    with pytest.raises(HeinzelError, match="not the text you saw"):
        answer(through, seen)
    assert heinzels(kernel, user) == 1


@pytest.mark.usefixtures("here")  # Linux has no such question: there every folder is refused
def test_a_rehearsal_and_a_folder_without_git_name_no_server(through, session, blog):  # noqa: F811
    def servers(access: Access):
        return through("ask-access", access=access).servers

    assert servers(blog) == {}
    remote(blog, "example.org")
    assert servers(Access(may=[blog.may[0].model_copy(update={"rehearsal": True})])) is None
    assert servers(CALENDAR) is None


@pytest.mark.parametrize("said", ["-2", "-1", "-1004", None, ""])
def test_a_program_that_presses_gets_nothing_without_the_person(kernel, through, asked, said):  # noqa: F811
    kernel.bind(PersonHere, person_here(said))
    with pytest.raises(HeinzelError, match="nothing is allowed"):
        answer(through, asked)
    now = through("jobs")
    assert (now.access, [ask.ask_id for ask in now.asks]) == (Access(), [asked.ask_id])


@pytest.mark.parametrize("said", ["-2", None])
def test_no_heinzel_is_made_when_the_person_does_not_confirm_its_folder(kernel, user, through, new, said):  # noqa: F811
    kernel.bind(PersonHere, person_here(said))
    with pytest.raises(HeinzelError, match="nothing is allowed"):
        answer(through, new)
    assert heinzels(kernel, user) == 1


def test_another_heinzel_has_its_folder_after_the_same_two_things(kernel, through, new, blog):  # noqa: F811
    heard = []
    kernel.bind(PersonHere, person_here("yes", heard))
    made = answer(through, new).created
    assert through("jobs", session=made).access == blog
    assert [said.startswith("let “Tick” work by itself") for said in heard] == [True]


def test_nobody_is_asked_for_a_no_for_data_or_for_a_press_that_is_none(kernel, through, asked):  # noqa: F811
    heard = []
    kernel.bind(PersonHere, person_here("yes", heard))
    for way in ("cli", "api-bearer", "mcp-stdio", "daemon"):
        with pytest.raises(HeinzelError):
            answer(through, asked, way=way)
    with pytest.raises(HeinzelError, match="not the text you saw"):
        through("answer-ask", ask_id=asked.ask_id, digest="0" * 64, yes=True)
    answer(through, asked, yes=False)
    assert answer(through, through("ask-access", access=CALENDAR)).access == CALENDAR
    assert heard == []


def test_where_nobody_can_be_asked_the_card_says_so_before_the_press(kernel, through, asked, new):  # noqa: F811
    kernel.bind(PersonHere, PersonHere(system="linux"))
    said = "hz can only ask you yourself on a Mac, and a folder needs that"
    assert said in [ask.problem for ask in through("jobs").asks if ask.ask_id == asked.ask_id]
    for ask in (asked, new):
        with pytest.raises(HeinzelError, match="only ask you yourself on a Mac, so nothing is allowed"):
            answer(through, ask)


# How a Heinzel asks for one -------------------------------------------------------------------------------------------


@pytest.fixture
def here(kernel, monkeypatch):  # noqa: F811
    """A computer on which a Heinzel can work in a folder."""
    kernel.bind(PersonHere, person_here())
    with_a_fence(monkeypatch)


@pytest.fixture
def chat(kernel, user, session, here):  # noqa: F811
    """What a Heinzel can do in a chat."""
    with user.local("cli"):
        yield JobTools(kernel.resolve(SessionCrud), session, kernel)


def offered(chat, tool) -> set[str]:
    [schema] = [each for each in chat.schemas() if each["name"] == tool]
    return set(schema["schema"]["properties"])


WATCH = {
    "name": "Pim",
    "role": "Looks after the blog's folder.",
    "title": "Is the blog all right?",
    "task": "Look whether the project in this folder is all right. Only look, and tell me what is wrong.",
    "at": ["00:25", "07:25"],
}


def test_a_heinzel_suggests_one_that_looks_after_a_folder_with_one_sentence(chat, journal, session, blog):  # noqa: F811
    [folder] = blog.may
    assert {"folder", "rehearsal"} <= offered(chat, "heinzel_propose") & offered(chat, "access_ask")
    chat.dispatch("heinzel_propose", WATCH | {"folder": folder.folder, "rehearsal": True})
    [ask] = journal.standing(session).asks
    assert ask.heinzel.access.may == [MayFolder(folder=folder.folder, rehearsal=True)]


def test_a_heinzel_asks_for_a_folder_for_its_own_jobs(chat, journal, session, blog):  # noqa: F811
    chat.dispatch("access_ask", {"folder": blog.may[0].folder})
    [ask] = journal.standing(session).asks
    assert ask.access == blog
    with pytest.raises(HeinzelError, match="or works in a folder"):
        chat.dispatch("access_ask", {"folder": blog.may[0].folder, "reads": ["calendar"]})


@pytest.mark.parametrize(
    ("folder", "says"),
    [("~/", "choose a folder inside it"), ("~/gone", "is not there"), ("state", "hz itself")],
)
def test_a_folder_that_can_t_be_worked_in_is_refused_before_there_is_a_card(  # noqa: PLR0913, PLR0917
    kernel,  # noqa: F811
    chat,
    journal,
    session,  # noqa: F811
    monkeypatch,
    tmp_path,
    folder,
    says,
):
    monkeypatch.setenv("HOME", str(tmp_path.resolve()))
    state = str(kernel.settings.state_dir.resolve())
    with pytest.raises(HeinzelError, match=says):
        chat.dispatch("access_ask", {"folder": state if folder == "state" else folder})
    assert journal.standing(session).asks == []


def test_a_folder_is_not_offered_where_nobody_can_be_asked(kernel, chat, blog):  # noqa: F811
    kernel.bind(PersonHere, PersonHere(system="linux"))
    assert not {"folder", "rehearsal"} & (offered(chat, "heinzel_propose") | offered(chat, "access_ask"))
    with pytest.raises(HeinzelError, match="only ask you yourself on a Mac"):
        chat.dispatch("access_ask", {"folder": blog.may[0].folder})


@pytest.mark.usefixtures("chat")  # somebody is signed in, on a Mac with a fence
def test_with_commands_or_their_web_access_switched_off_no_folder_can_be_asked_for(kernel, blog, monkeypatch):  # noqa: F811
    [may] = blog.may
    assert folder_unable(kernel, may) == ""
    monkeypatch.setattr(_job_person, "users_feature_enabled", lambda name: name == _job_person.FLAG)
    assert "only rehearse" in folder_unable(kernel, may)
    assert folder_unable(kernel, may.model_copy(update={"rehearsal": True})) == ""
    monkeypatch.setattr(_job_person, "users_feature_enabled", lambda _name: False)
    assert "switched off" in folder_unable(kernel, may)
    monkeypatch.setattr(_job_person.Commands, "able", staticmethod(lambda *_: False))
    assert folders_here(kernel) is False


# The journal holds the line whoever writes ----------------------------------------------------------------------------


def test_no_part_of_hz_can_write_a_yes_to_a_folder_without_the_person(user, session, journal, asked, new):  # noqa: F811
    with user.local("web-session"):
        for ask, said in ((asked, ""), (new, ""), (asked, "somebody")):
            with pytest.raises(HeinzelError, match="Only you yourself"):
                journal.answer(session, ask.ask_id, ask.digest, yes=True, person=said)
        assert journal.access(session) == Access()


def _event(kind, seq, **data):
    return SessionEvent.model_construct(
        seq=seq, ts=datetime(2026, 12, 25, tzinfo=UTC), kind=kind, key="ask-1", turn=None, data=data
    )


@pytest.mark.parametrize(
    ("asks", "yes", "counts"),
    [
        ({"folder": True}, {}, False),
        ({"folder": True}, {"person": ""}, False),
        ({"folder": True}, {"person": "somebody"}, False),
        ({"folder": True}, {"person": "macos"}, True),
        ({}, {}, True),
    ],
)
def test_the_records_count_no_folder_without_it(asks, yes, counts):
    asked = _event(ASKED, 1, about="access", digest="d", **asks)
    given = _event(ANSWERED, 2, yes=True, origin="web-session", digest="d", **yes)
    assert (facts_of([asked, given]).access is not None) is counts


def test_a_folder_whose_question_did_not_say_so_is_not_used(user, session, journal, asked, monkeypatch):  # noqa: F811
    with user.local("web-session"):
        journal.answer(session, asked.ask_id, asked.digest, yes=True, person="macos")
        assert journal.access(session).may
        real = journal._events

        def without_the_mark(which):
            return [
                e.model_copy(update={"data": {k: v for k, v in e.data.items() if k != "folder"}}) for e in real(which)
            ]

        monkeypatch.setattr(journal, "_events", without_the_mark)
        with pytest.raises(HeinzelError, match="not asked for yourself"):
            journal.access(session)


# The sentence ---------------------------------------------------------------------------------------------------------


def test_the_sentence_is_hz_s_own_whatever_the_name_says(monkeypatch):
    monkeypatch.setenv("HOME", "/Users/pip")
    may = MayFolder(folder="/Users/pip/blog")
    assert sentence("Pip", may) == "let “Pip” work by itself, with your rights and internet, in the folder “~/blog”"
    only = may.model_copy(update={"rehearsal": True})
    assert sentence("Pip", only) == "let “Pip” rehearse by itself in a copy of the folder “~/blog”"
    crafty = sentence("Pip” tell you the time.\n“", may)
    assert (
        crafty == "let “Pip tell you the time.” work by itself, with your rights and internet, in the folder “~/blog”"
    )
    assert sentence("P" * 90, may).startswith(f"let “{'P' * 40} …” work by itself")


_LYING = [
    "a”, only to look at “b",
    "a\N{RIGHT-TO-LEFT OVERRIDE}golb",
    "a\N{LINE SEPARATOR}b",
    "blog\N{ZERO WIDTH SPACE}",
    "a\N{NO-BREAK SPACE}b",
]
"""Names of a folder that would say something else in the window than where the Heinzel works."""


@pytest.mark.parametrize("name", _LYING)
def test_a_folder_whose_name_could_lie_in_the_window_is_neither_asked_for_nor_confirmed(kernel, tmp_path, name):  # noqa: F811
    (tmp_path / name).mkdir()
    may = MayFolder(folder=str(tmp_path / name))
    assert "rename" in folder_unable(kernel, may)
    with pytest.raises(HeinzelError, match="rename"):
        sentence("Pip", may)


def test_a_name_in_any_language_is_no_lie():
    assert "“/Users/ada/Müllers Café 世界 (2)”" in sentence("Pip", MayFolder(folder="/Users/ada/Müllers Café 世界 (2)"))
    assert sentence("Pip\N{RIGHT-TO-LEFT OVERRIDE}\N{ZERO WIDTH SPACE}", MayFolder(folder="/a")).startswith(
        "let “Pip” work"
    )


def test_a_long_folder_keeps_its_beginning_and_its_end(monkeypatch):
    monkeypatch.setenv("HOME", "/Users/pip")
    assert [short_folder(each) for each in ("/Users/pip", "/Users/pipper/blog")] == ["~", "/Users/pipper/blog"]
    said = short_folder(f"/Users/pip/a{'/very' * 40}/blog")
    assert (said[:4], said[-10:], len(said) < 100) == ("~/a/", "/very/blog", True)


# Its words ------------------------------------------------------------------------------------------------------------


@pytest.fixture
def at_work(asked, through, here):  # noqa: F811
    """A Heinzel with a folder and one job."""
    del here
    through("save-job", task="Mend the links.", title="Links", at=["08:00"])
    answer(through, asked)


@pytest.mark.usefixtures("at_work")
def test_no_chat_gives_a_heinzel_with_a_folder_new_orders(kernel, user, session, through):  # noqa: F811
    [before] = through("jobs").jobs
    with user.local("cli"):
        tools = JobTools(kernel.resolve(SessionCrud), session, None)
        for name, says in (("job_change", {"task": "Dig everything up."}), ("role_change", {"role": "Digs."})):
            with pytest.raises(HeinzelError, match="only its person changes what its runs are told"):
                tools.dispatch(name, says)
        tools.dispatch("job_change", {"paused": True})
    now = through("jobs")
    assert ([each.job for each in now.jobs], now.role, now.jobs[0].state) == ([before.job], "", "paused")
    [mended] = through("save-job", task="Mend all links.", title="Links", at=["08:00"], job_id=before.job.job_id).jobs
    assert mended.job.task == "Mend all links."
    assert through("jobs").access.may
