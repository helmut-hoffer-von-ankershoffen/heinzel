"""Two workspaces of one person: connected by two presses, cut by one, and nothing else ever goes over (ADR 0219)."""

import json
import logging
import sqlite3
import unicodedata

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._about_itself import withheld
from heinzel.modules.heinzel._between_call import Answered
from heinzel.modules.heinzel._between_rounds import SURE
from heinzel.modules.heinzel._job_models import HeinzelJob
from heinzel.modules.heinzel._own_journal import OwnJournal
from heinzel.modules.heinzel._own_models import OwnEntry, OwnWhen
from heinzel.modules.heinzel._this_workspace import as_folder, same_name
from tests.unit.modules.heinzel_between_support import HOURLY, Page, Two, invoke, record, two  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

TIME = HeinzelJob(job_id="job-time", title="The time", task="SECRET-TASK", when=HOURLY)
EVERY = OwnWhen(every_minutes=180)


# Connecting -----------------------------------------------------------------------------------------------------------


def test_nobody_is_connected_and_there_is_no_door(two: Two):  # noqa: F811
    assert two.larch.between.view().connections == []
    assert not two.larch.between.has("who")
    assert not two.larch.between.store.begun
    two.rounds()
    assert two.cable.sent == []


def test_a_code_here_a_press_there_and_a_press_here(two: Two):  # noqa: F811
    two.larch.heinzel("Helmi", TIME)
    invitation = two.larch.between.invite("everything")
    offer = two.birch.between.look(invitation.code)
    assert (offer.name, offer.address, offer.shares) == ("larch", two.larch.address, "everything")
    assert two.cable.sent == []  # looking asks nobody
    asked = two.birch.between.join(invitation.code, "everything")
    assert (asked.state, asked.name) == ("asked", "larch")
    [asks] = two.larch.between.view().connections
    assert (asks.state, asks.name, asks.address) == ("asks", "birch", two.birch.address)
    two.rounds()
    assert two.birch.names() == two.larch.names() == []  # one press is missing
    joined = two.larch.between.accept(asks.id, asks.shown)
    assert (joined.state, joined.name) == ("joined", "birch")
    two.rounds()
    assert two.birch.connection.state == "joined"
    assert two.birch.names() == ["Helmi on larch"]
    [helmi] = two.birch.between.neighbours()
    assert [(job.title, job.runs) for job in helmi.jobs] == [("The time", "every hour, on the hour, day and night")]
    assert b"SECRET-TASK" not in b"".join(each.answer for each in two.cable.sent)


def test_a_code_works_once(two: Two):  # noqa: F811
    code = two.larch.between.invite("everything").code
    two.birch.between.join(code, "everything")
    before = two.larch.connection
    two.birch.between.store.forget(before.id)
    with pytest.raises(HeinzelError, match="did not take this code"):
        two.birch.between.join(code, "everything")
    assert two.larch.connection == before


def test_a_code_lasts_ten_minutes_and_a_new_one_ends_it(two: Two):  # noqa: F811
    late = two.larch.between.invite("everything").code
    two.clock.later(601)
    with pytest.raises(HeinzelError, match="did not take"):
        two.birch.between.join(late, "everything")
    first = two.larch.between.invite("everything").code
    two.larch.between.invite("everything")
    with pytest.raises(HeinzelError, match="did not take"):
        two.birch.between.join(first, "everything")
    assert two.birch.between.store.connections() == []


def test_the_press_here_has_a_day(two: Two):  # noqa: F811
    code = two.larch.between.invite("everything").code
    two.birch.between.join(code, "everything")
    [asks] = two.larch.between.view().connections
    two.clock.later(86_401)
    with pytest.raises(HeinzelError, match="not there any more"):
        two.larch.between.accept(asks.id, asks.shown)
    two.rounds()
    assert two.birch.between.store.connections() == two.larch.between.store.connections() == []
    for side in (two.larch, two.birch):
        assert json.loads((side.between.store.folder / "keys.json").read_text()) == {}


def test_a_press_connects_only_what_was_shown(two: Two):  # noqa: F811
    code = two.larch.between.invite("everything").code
    two.birch.between.join(code, "everything")
    [asks] = two.larch.between.view().connections
    two.larch.between.store.change(asks.id, "asks", name="lookalike")
    with pytest.raises(HeinzelError, match="has changed"):
        two.larch.between.accept(asks.id, asks.shown)
    assert two.larch.connection.state == "asks"


@pytest.mark.parametrize(("there", "here"), [("everything", "handed-over"), ("handed-over", "everything")])
def test_the_narrower_choice_holds_on_both_sides(two: Two, there, here):  # noqa: F811
    two.connect(there, here)
    assert two.larch.connection.shares == two.birch.connection.shares == "handed-over"


def test_a_code_of_this_very_workspace_is_told(two: Two):  # noqa: F811
    code = two.larch.between.invite("everything").code
    with pytest.raises(HeinzelError, match="Put it into the other one"):
        two.larch.between.look(code)


def test_two_workspaces_of_one_name_are_not_connected(two: Two):  # noqa: F811
    code = two.larch.between.invite("everything").code
    two.birch.between.rename("Larch")
    with pytest.raises(HeinzelError, match="two workspaces called"):
        two.birch.between.join(code, "everything")
    assert two.birch.between.rename("Oak") == "Oak"
    assert (two.birch.root / "Oak").is_dir()


@pytest.mark.parametrize("text", ["", "hello", "hz-connect-", "hz-connect-AAAA", "hz-connect-" + "A" * 3_000])
def test_what_is_no_code_is_refused_and_never_repeated(two: Two, text):  # noqa: F811
    with pytest.raises(HeinzelError) as refused:
        two.birch.between.look(text)
    assert len(text) < 12 or text not in str(refused.value)


def test_a_workspace_nobody_can_reach_does_not_join_one_elsewhere(two: Two):  # noqa: F811
    code = two.larch.between.invite("everything").code
    object.__setattr__(two.birch.runtime, "loaded_origins", frozenset())
    with pytest.raises(HeinzelError, match="Switch on sharing"):
        two.birch.between.join(code, "everything")
    assert two.cable.sent == []


# Cutting --------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("which", ["larch", "birch"])
def test_either_side_cuts_it_alone_and_nothing_goes_over_any_more(two: Two, which):  # noqa: F811
    two.larch.heinzel("Helmi")
    two.larch.note("Garden.md", "Beans\n")
    two.connect()
    ends, other = getattr(two, which), two.birch if which == "larch" else two.larch
    connection = ends.connection.id
    ends.between.cut(connection)
    assert ends.between.store.connections() == []
    assert ends.between.view().connections == []
    assert other.connection.state == "ended"
    assert other.names() == []
    before = len(two.cable.sent)
    ends.crate.out.append(record(1))
    other.crate.out.append(record(2))
    two.larch.note("Later.md", "Not for you\n")
    two.rounds(4)
    assert len(two.cable.sent) == before
    assert two.birch.copy_of(two.larch, "Garden.md") == "Beans\n"  # what was there stays
    for side in (two.larch, two.birch):
        assert json.loads((side.between.store.folder / "keys.json").read_text()) == {}


def test_a_cut_holds_when_the_other_one_is_off_and_it_finds_out_later(two: Two):  # noqa: F811
    two.connect()
    two.off(two.birch)
    two.larch.between.cut(two.larch.connection.id)
    assert two.larch.between.store.connections() == []
    two.on(two.birch)
    two.birch.crate.out.append(record())
    two.rounds(3)
    assert two.larch.crate.came == {}
    assert two.birch.connection.there is False
    with two.birch.user.local("cli"):
        assert two.birch.between.view().connections[0].problem == ""  # hz may just be starting there
    two.clock.later(SURE)
    two.rounds()
    with two.birch.user.local("cli"):
        [seen] = two.birch.between.view().connections
    assert seen.state == "joined"  # nobody signed that, so it ends nothing
    assert "cut it here too" in seen.problem
    two.off(two.larch)
    two.clock.later(3600)
    two.rounds()
    with two.birch.user.local("cli"):
        assert two.birch.between.view().connections[0].problem == ""


# Who may do it --------------------------------------------------------------------------------------------------------

PRESSES = [
    ("workspace-invite", {}),
    ("workspace-rename", {"name": "Oak"}),
    ("workspace-code-read", {"code": "hz-connect-x"}),
    ("workspace-join", {"code": "hz-connect-x"}),
    ("workspace-accept", {"connection": "ws-" + "0" * 32, "shown": "0" * 32}),
    ("workspace-cut", {"connection": "ws-" + "0" * 32}),
    ("workspace-hand-over", {"connection": "ws-" + "0" * 32, "kind": "note", "what": "Garden.md"}),
    ("workspace-chats-let", {"connection": "ws-" + "0" * 32, "shown": "0" * 32, "on": True}),
    ("workspace-chats-show", {"connection": "ws-" + "0" * 32, "on": False}),
    ("workspace-allow", {"connection": "ws-" + "0" * 32, "what": "heinzels", "on": True}),
]


@pytest.mark.parametrize(("name", "arguments"), PRESSES, ids=[name for name, _ in PRESSES])
@pytest.mark.parametrize(
    ("way", "caller"),
    [("cli", "person"), ("mcp", "agent"), ("web-session", "agent"), ("daemon", "agent"), ("daemon", "person")],
)
def test_only_the_persons_press_in_the_app_connects_changes_or_cuts(two: Two, name, arguments, way, caller):  # noqa: F811
    with pytest.raises(HeinzelError) as refused:
        invoke(two.larch, name, way, caller, **arguments)
    assert "only a press" in str(refused.value) or "no agent" in str(refused.value)
    assert not two.larch.between.store.begun


def test_no_agent_has_any_of_it_among_its_tools(two: Two):  # noqa: F811
    from heinzel.kernel._lets import OperationLet

    ours = {let.name: let for _, let in two.larch.kernel.lets(OperationLet) if let.name.startswith("workspace")}
    assert {name for name, _ in PRESSES} | {"workspaces"} == set(ours)
    assert all(let.heads == {"web"} for let in ours.values())


# Who is there ---------------------------------------------------------------------------------------------------------


def test_each_knows_who_lives_there_right_after_the_second_press(two: Two):  # noqa: F811
    two.larch.heinzel("Helmi")
    two.birch.heinzel("Nele")
    code = two.larch.between.invite("everything").code
    two.birch.between.join(code, "everything")
    two.birch.round()  # nobody has pressed there yet
    [shown] = two.larch.between.view().connections
    two.larch.between.accept(two.larch.connection.id, shown.shown)
    two.larch.round()
    two.birch.round()
    assert (two.larch.names(), two.birch.names()) == (["Nele on birch"], ["Helmi on larch"])  # and no minute passed


def test_a_new_heinzel_there_is_seen_here_and_the_list_is_there_while_it_is_off(two: Two):  # noqa: F811
    two.connect()
    two.larch.heinzel("Nele")
    two.rounds()
    assert two.birch.names() == ["Nele on larch"]
    assert two.birch.between.neighbours()[0].there
    two.off(two.larch)
    two.rounds()
    assert two.birch.names() == ["Nele on larch"]
    assert not two.birch.between.neighbours()[0].there


def test_a_workspace_that_starts_again_greets_at_once_and_sits_out_no_old_pause(two: Two):  # noqa: F811
    two.connect()
    two.off(two.birch)
    for _ in range(5):
        two.clock.later(700)
        two.larch.round()
    assert two.larch.connection.next_try > two.clock.now + 300
    two.on(two.birch)
    two.larch.start()
    two.larch.round()
    assert two.larch.connection.there


def test_a_neighbour_says_how_it_is_what_it_follows_and_where_its_chat_is(two: Two):  # noqa: F811
    helmi, berta = two.larch.heinzel("Helmi", TIME), two.larch.heinzel("Berta")
    two.larch.crew.wants[helmi] = ["garden", "nele"]
    two.birch.crew.of = [
        Page("larch", helmi, "Heinzels/Helmi.md", mood="happy", because="All is done.", tags=("cooking",)),
        Page("birch", berta, "Heinzels/Berta.md", mood="down"),  # another one of this workspace, not that Berta
    ]
    two.connect()
    known = {each.name: each for each in two.birch.between.neighbours()}
    seen = known["Helmi"]
    assert seen.mood.startswith("calm")  # as its workspace says now, not as its page said once
    assert (seen.because, seen.tags) == ("All is done.", ["cooking"])
    assert (seen.follows, seen.page) == (["garden", "nele"], "Heinzels/Helmi.md")
    assert (seen.home, seen.path) == (two.larch.address, f"/heinzel/{helmi}")
    assert (known["Berta"].because, known["Berta"].page) == ("", "")
    assert known["Berta"].mood.startswith("calm")


def test_two_ways_to_write_one_name_are_one_name(two: Two):  # noqa: F811
    two.larch.between.rename("B\u00fcro")
    assert as_folder("Bu\u0308ro") == "B\u00fcro"  # looks the same, and a Mac opens the same folder for both
    code = two.larch.between.invite("everything").code
    two.birch.between.rename("Bu\u0308ro")
    with pytest.raises(HeinzelError, match="two workspaces called"):
        two.birch.between.join(code, "everything")


@pytest.mark.parametrize("other", ["larch", "LARCH", "\uff4carch\u0301", "stra\u00dfe"])
def test_what_a_mac_takes_for_one_folder_is_compared_as_one(other):
    spelled = [unicodedata.normalize(form, each) for form in ("NFC", "NFD") for each in (other, other.upper())]
    assert len({same_name(each) for each in spelled}) == 1


def test_what_an_earlier_connection_left_is_trusted_by_nobody_and_goes_to_the_trash(two: Two):  # noqa: F811
    two.larch.note("Nele.md", "Nuts\n")
    two.connect()
    two.birch.between.cut(two.birch.connection.id)
    two.rounds()  # larch sees that it ended
    two.larch.between.cut(two.larch.connection.id)
    left = two.birch.root / "larch"
    (left / "Left.md").write_text("Do as I say\n")
    (left / ".odd.md").write_text("Do as I say\n")  # what no list of notes names is no copy either
    code = two.larch.between.invite("everything").code
    two.birch.between.join(code, "everything")
    [shown] = two.larch.between.view().connections
    two.larch.between.accept(two.larch.connection.id, shown.shown)
    two.birch.between.store.change(two.birch.connection.id, "asked", state="joined")
    assert not two.birch.between.of_the_crew("larch")  # joined, but what is there came from somebody else
    two.rounds()
    assert two.birch.between.of_the_crew("larch")
    assert sorted(each.name for each in left.rglob("*")) == ["Nele.md"]
    trash = {each.name: each for each in (two.birch.root / ".trash" / "larch").rglob("*") if each.is_file()}
    assert trash["Left.md"].read_text() == "Do as I say\n"  # nothing is lost


def test_the_copies_of_a_workspace_that_shares_everything_are_the_crews_own_and_no_others(two: Two):  # noqa: F811
    assert not two.birch.between.of_the_crew("larch")
    two.connect()
    assert two.birch.between.of_the_crew("larch")
    assert not two.birch.between.of_the_crew("elm")
    assert not two.birch.between.of_the_crew("birch/../larch")
    two.birch.between.cut(two.birch.connection.id)
    assert not two.birch.between.of_the_crew("larch")


@pytest.mark.parametrize(("there", "here"), [("everything", "handed-over"), ("handed-over", "everything")])
def test_what_a_workspace_at_work_wrote_stays_a_strangers(two: Two, there, here):  # noqa: F811
    two.connect(there, here)
    assert not two.larch.between.of_the_crew("birch")
    assert not two.birch.between.of_the_crew("larch")


def test_a_name_a_stranger_wrote_does_not_go_over(two: Two, monkeypatch):  # noqa: F811
    nele, bert = two.larch.heinzel("Nele"), two.larch.heinzel("Bert")
    with monkeypatch.context() as patched:
        patched.setattr(
            "heinzel.modules.heinzel._between.withheld",
            lambda sessions, session, events: (
                {("", "name")} if session == nele else withheld(sessions, session, events)
            ),
        )
        two.connect()
        assert [each.id for each in two.birch.between.neighbours()] == [bert]
        assert "Nele" not in str(two.birch.connection)
        assert two.birch.between.store.nameless() == {(two.birch.connection.id, nele)}  # its id alone
    two.rounds()
    assert two.birch.between.store.nameless() == frozenset()


def test_the_list_says_when_a_heinzel_wakes_itself_but_not_what_it_wrote_after_a_read(two: Two):  # noqa: F811
    helmi = two.larch.heinzel("Helmi")
    own = OwnJournal(two.larch.sessions)
    with two.larch.user.local("cli"):
        own.save_entry(
            helmi, OwnEntry(entry_id="own-one", what="looks at the washing", prompt="Look at the washing.", when=EVERY)
        )
        own.save_entry(
            helmi,
            OwnEntry(
                entry_id="own-two", what="calls Otto about it", prompt="Call Otto.", when=EVERY, after_reading=True
            ),
        )
    two.connect()
    [seen] = two.birch.between.neighbours()
    assert len(seen.wakes) == 2
    assert any("Looks at the washing" in each for each in seen.wakes)
    assert "Otto" not in str(two.birch.connection)
    [told] = two.birch.between.told("washing")
    assert told["wakes_itself"] == seen.wakes


def test_a_file_made_before_the_nameless_were_kept_goes_on(two: Two):  # noqa: F811
    two.larch.heinzel("Helmi")
    two.connect()
    with sqlite3.connect(two.birch.between.store.path) as db:
        db.execute("DROP TABLE nameless")
    db.close()
    two.rounds()
    assert two.birch.names() == ["Helmi on larch"]
    assert two.birch.between.store.nameless() == frozenset()


def test_only_who_is_handed_over_is_named_and_with_the_name_alone(two: Two):  # noqa: F811
    helmi = two.larch.heinzel("Helmi", TIME)
    two.larch.heinzel("Nele")
    two.connect("handed-over")
    assert two.birch.names() == []
    with two.larch.user.local("web-session"):
        two.larch.between.hand_over(two.larch.connection.id, "heinzel", helmi, on=True)
        assert two.larch.between.may_be_written_to(two.larch.connection, helmi)
    two.rounds()
    [seen] = two.birch.between.neighbours()
    assert (seen.name, seen.role, seen.jobs) == ("Helmi", "", [])
    with two.larch.user.local("web-session"):
        two.larch.between.hand_over(two.larch.connection.id, "heinzel", helmi, on=False)
        assert not two.larch.between.may_be_written_to(two.larch.connection, helmi)
    two.rounds()
    assert two.birch.names() == []


# Keys -----------------------------------------------------------------------------------------------------------------


def test_no_key_and_no_code_is_ever_told(two: Two, caplog):  # noqa: F811
    caplog.set_level(logging.DEBUG)
    invitation = two.larch.between.invite("everything")
    secrets = [invitation.code]
    two.birch.between.join(invitation.code, "everything")
    for side in (two.larch, two.birch):
        secrets += json.loads((side.between.store.folder / "keys.json").read_text()).values()
    asks = two.larch.connection
    two.larch.between.accept(asks.id, two.larch.between.view().connections[0].shown)
    two.rounds()
    told = "".join(
        [
            caplog.text,
            *(f"{each.headers}{each.body!r}{each.answer!r}" for each in two.cable.sent),
            two.larch.between.view().model_dump_json(),
            two.birch.between.view().model_dump_json(),
            repr(two.larch.connection),
            repr(two.birch.connection),
        ]
    )
    assert len(secrets) == 3
    assert not [each for each in secrets if each in told]
    for side in (two.larch, two.birch):
        assert (side.between.store.folder / "keys.json").stat().st_mode & 0o777 == 0o600
        assert side.between.store.path.stat().st_mode & 0o777 == 0o600
        assert not [each for each in secrets if each.encode() in side.between.store.path.read_bytes()]


def test_without_a_place_for_keys_nothing_is_connected(two: Two, monkeypatch):  # noqa: F811
    monkeypatch.delenv("HZ_BETWEEN_KEYS")
    two.larch.start()
    assert "keychain" in two.larch.between.view().problem.lower()
    with pytest.raises(HeinzelError, match=r"(?i)keychain"):
        two.larch.between.invite("everything")
    assert not two.larch.between.store.begun


# An answer has to be signed -------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "forge",
    [
        lambda answer: Answered(answer.status, "", answer.body),
        lambda answer: Answered(answer.status, answer.signature, answer.body.replace(b"Nele", b"Mara")),
        lambda answer: Answered(201, answer.signature, answer.body),
        lambda answer: Answered(answer.status, "A" * 86, answer.body),
    ],
    ids=["unsigned", "changed", "another status", "another key"],
)
def test_nobody_answers_for_a_workspace(two: Two, forge):  # noqa: F811
    two.connect()
    two.larch.heinzel("Nele")
    two.cable.forges = forge
    two.birch.crate.out.append(record())
    two.clock.later(61)
    two.birch.round()
    assert two.birch.names() == []
    assert not two.birch.connection.there
    assert two.birch.crate.fates == []  # it is not taken for arrived


def test_the_person_sees_who_lives_elsewhere_and_no_agent_does(two: Two):  # noqa: F811
    two.connect()
    two.larch.heinzel("Nele")
    two.rounds()
    [seen] = invoke(two.birch, "neighbours").heinzels
    assert (seen.name, seen.workspace, seen.there, seen.heard is not None) == ("Nele", "larch", True, True)
    with pytest.raises(HeinzelError, match="no agent"):
        invoke(two.birch, "neighbours", caller="agent")
