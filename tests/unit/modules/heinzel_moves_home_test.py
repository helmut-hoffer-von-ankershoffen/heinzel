"""A real Heinzel leaves one workspace and lives in the other with all that is its own (ADR 0225)."""

import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _move_views
from heinzel.modules.heinzel._about_itself import about_itself
from heinzel.modules.heinzel._crew import Crew
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_models import Access, HeinzelJob, JobWhen, MayFolder, MayRead
from heinzel.modules.heinzel._message_journal import MessageJournal
from heinzel.modules.heinzel._message_models import Address
from heinzel.modules.heinzel._move_between import Moves
from heinzel.modules.heinzel._move_gave import waits
from heinzel.modules.heinzel._move_marks import LEFT, MOVED, leaves_by
from heinzel.modules.heinzel._move_models import MoveAsk, MoveWord
from heinzel.modules.heinzel._move_operations import Removals
from heinzel.modules.heinzel._move_tool import Where, goes, move, move_schemas
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_models import NoteBy, Whose
from heinzel.modules.heinzel._own_journal import OwnJournal
from heinzel.modules.heinzel._own_models import OwnEntry, OwnWhen
from heinzel.modules.heinzel._rewind_operations import Rewinds
from heinzel.modules.heinzel._session_crud import immutable_body, is_retired
from heinzel.modules.heinzel._session_models import MessageRequest, SessionMessage
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from tests.unit.modules.heinzel_between_support import Side, Two, invoke, two  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

NOON = HeinzelJob(job_id="job-noon", title="Noon look", task="Look at the door.", when=JobWhen(times=["12:00"]))

HELMI = "hz-01ARZ3NDEKTSV4RRFFQ69G5FAV"
FIRST = interactive_turn_id(f"{1:032x}")
"""The turn that answers the first message of a test."""


class PowerOffError(BaseException):
    """The computer goes off here."""


class Removal:
    """Helmi lives in larch and may move to birch."""

    def __init__(self, two: Two) -> None:  # noqa: F811
        self.two, self.larch, self.birch = two, two.larch, two.birch
        for side in (two.larch, two.birch):
            side.moves = Moves(side.kernel, two.clock)
            side.start()
        self.moves = {side.name: side.moves for side in (two.larch, two.birch)}
        self.helmi = two.larch.heinzel("Helmi", NOON)
        two.connect()

    def go(self, old: Side | None = None, *, rounds: int = 4) -> None:
        """Its person sends it to the other workspace."""
        old = old or self.larch
        with old.user.local("cli"):
            self.moves[old.name].going.begin(self.helmi, old.connection.id, "Helmi", old.connection.name)
        self.two.rounds(rounds)

    def events(self, side: Side) -> list:
        with side.user.local("cli"):
            return side.sessions.repository.control_read(self.helmi).events

    def says(self, side: Side, number: int, text: str, answer: str = "") -> None:
        """Its person writes to it, and it answers."""
        asked = f"{number:032x}"
        turn = interactive_turn_id(asked)
        with side.user.local("cli"):
            side.sessions.accept(self.helmi, MessageRequest(request_id=asked, text=text))
            if answer:
                said = SessionMessage(
                    id=f"reply-{turn}", seq=1, turn_id=turn, role="assistant", text=answer, at=datetime.now(UTC)
                )
                with side.sessions.repository.control_writer(self.helmi) as writer:
                    body = immutable_body(writer, "reply", said.model_dump(mode="json"), control=True)
                    data = {"message_id": said.id, **body.model_dump(mode="json")}
                    writer.append("message.replied", key=turn, turn=turn, data=data)

    def chat(self, side: Side) -> list[str]:
        with side.user.local("cli"):
            return [each.text for each in side.sessions.snapshot(self.helmi).messages]

    def works(self, side: Side) -> bool:
        with side.user.local("cli"):
            known = self.helmi in side.sessions.repository.reserved_session_ids()
        return known and not is_retired(self.events(side))

    def places(self) -> list[str]:
        return [side.name for side in (self.larch, self.birch) if self.works(side)]


@pytest.fixture
def helmi(two: Two) -> Removal:  # noqa: F811
    return Removal(two)


def test_it_lives_there_with_its_name_chat_jobs_and_own_times(helmi: Removal):
    helmi.says(helmi.larch, 1, "Nele is allergic to nuts.", "I keep that in mind.")
    with helmi.larch.user.local("cli"):
        JobJournal(helmi.larch.sessions).set_role(helmi.helmi, "Looks after the house")
        entry = OwnEntry(entry_id="own-1", what="asks about the day", prompt="Ask.", when=OwnWhen(times=["19:00"]))
        OwnJournal(helmi.larch.sessions).save_entry(helmi.helmi, entry)
    before = helmi.events(helmi.larch)
    helmi.go()
    assert helmi.places() == ["birch"]
    assert helmi.chat(helmi.birch) == ["Nele is allergic to nuts.", "I keep that in mind."]
    with helmi.birch.user.local("cli"):
        jobs, own = JobJournal(helmi.birch.sessions), OwnJournal(helmi.birch.sessions)
        [job] = jobs.jobs(helmi.helmi)
        assert (job.job, job.paused) == (NOON, False)
        assert jobs.role(helmi.helmi) == "Looks after the house"
        assert [each.entry.what for each in own.kept(helmi.helmi)] == ["asks about the day"]
        assert helmi.birch.sessions.snapshot(helmi.helmi).name == "Helmi"
    after = helmi.events(helmi.birch)
    assert [(each.seq, each.ts, each.kind) for each in after[: len(before)]] == [
        (each.seq, each.ts, each.kind) for each in before
    ]
    [moved] = [each for each in after if each.kind == MOVED]
    assert (moved.data["from"], moved.data["to"]) == ("larch", "birch")


def test_a_yes_holds_only_where_it_was_pressed_and_is_asked_for_in_one_list(helmi: Removal):
    access = Access(may=[MayRead(data="calendar")])
    with helmi.larch.user.local("web-session"):  # a yes is a press in the app
        jobs = JobJournal(helmi.larch.sessions)
        ask = jobs.ask(helmi.helmi, access, by="heinzel")
        jobs.answer(helmi.helmi, ask.ask_id, ask.digest, yes=True)
        assert jobs.access(helmi.helmi) == access
    helmi.go()
    with helmi.birch.user.local("cli"):
        assert JobJournal(helmi.birch.sessions).access(helmi.helmi) == Access()
    _, gave = waits(helmi.events(helmi.birch))
    assert gave.access == access


def test_what_is_not_known_to_come_along_leaves_an_empty_line(helmi: Removal):
    with helmi.larch.user.local("cli"), helmi.larch.sessions.repository.control_writer(helmi.helmi) as writer:
        writer.append("newer.yes", key="k", data={"may": "everything"})
    helmi.go()
    [left] = [each for each in helmi.events(helmi.birch) if each.kind == LEFT]
    assert (left.data, left.key) == ({"kind": "newer.yes"}, None)


def test_one_that_somebody_waits_for_answers_first(helmi: Removal):
    helmi.says(helmi.larch, 1, "How is the door?")
    helmi.go()
    assert helmi.places() == ["larch"]
    with helmi.larch.user.local("cli"), helmi.larch.sessions.repository.control_writer(helmi.helmi) as writer:
        writer.append("interactive.abandoned", key=FIRST, turn=FIRST, data={})
    helmi.two.rounds(4)
    assert helmi.places() == ["birch"]


def test_it_comes_back_and_goes_on_below_what_it_left(helmi: Removal):
    helmi.go()
    helmi.says(helmi.birch, 2, "Now on birch", "Yes")
    helmi.go(helmi.birch)
    assert helmi.places() == ["larch"]
    assert helmi.chat(helmi.larch) == ["Now on birch", "Yes"]
    assert [each.data["to"] for each in helmi.events(helmi.larch) if each.kind == MOVED] == ["birch", "larch"]
    helmi.go()
    assert helmi.places() == ["birch"]


def test_one_that_came_home_is_no_neighbour_however_old_the_others_list_is(helmi: Removal):
    """Else the page asks the other computer for the chat of one that lives here (ADR 0243)."""

    def neighbours(side: Side) -> list[str]:
        with side.user.local("cli"):
            return [each.id for each in side.between.neighbours()]

    helmi.go()
    assert neighbours(helmi.larch) == [helmi.helmi]
    there = helmi.larch.connection
    helmi.go(helmi.birch)
    with helmi.larch.user.local("cli"):
        helmi.larch.between.store.people(there.id, there.people, helmi.two.clock())  # as heard before it came home
    assert neighbours(helmi.larch) == []


def test_what_the_person_went_back_from_does_not_count_there_either(helmi: Removal):
    helmi.says(helmi.larch, 1, "Nele is allergic to nuts.", "I keep that in mind.")
    helmi.says(helmi.larch, 2, "Forget the guest", "Yes")
    with helmi.larch.user.local("cli"):
        Rewinds(helmi.larch.sessions, helmi.helmi).to(f"{2:032x}", look=False)
    assert helmi.chat(helmi.larch) == ["Nele is allergic to nuts.", "I keep that in mind."]
    helmi.go()
    assert helmi.chat(helmi.birch) == ["Nele is allergic to nuts.", "I keep that in mind."]


def test_one_whose_old_record_was_changed_since_stays_where_it_is(helmi: Removal):
    helmi.go()
    # Every writer of this hz refuses it (`heinzel_moves_left_test`); an older one that still runs may do it.
    with helmi.larch.user.local("cli"), helmi.larch.sessions.repository.mover_writer(helmi.helmi) as writer:
        writer.append("mood.thanked", key="late", data={})
    helmi.go(helmi.birch)
    assert helmi.places() == ["birch"]
    [last] = [each for each in helmi.moves["birch"].store.all_leaving() if each.connection]
    assert last.state == "stays"
    assert last.why.endswith("was changed since, so it can't go on below it. It stays where it is")


def test_nobody_restores_the_one_that_left(helmi: Removal):
    helmi.go()
    with helmi.larch.user.local("cli"), pytest.raises(HeinzelError, match="another workspace"):
        helmi.larch.sessions.retire(helmi.helmi, "restore-1", retired=False)
    assert helmi.places() == ["birch"]


@pytest.mark.parametrize("act", ["_put", "take_in", "_bring_the_rest", "_goes_on_here", "_close", "started", "drop"])
def test_the_power_goes_off_while_it_moves_in(helmi: Removal, monkeypatch, act):
    helmi.says(helmi.larch, 1, "Hello", "Hi")
    arriving, store = helmi.moves["birch"].coming._arrives, helmi.moves["birch"].store
    on = {"take_in": type(helmi.birch.sessions.repository), "started": type(store)}.get(act, type(arriving))
    real, done = getattr(on, act), []

    def cut(*told, **more):
        if not done:
            done.append(act)
            real(*told, **more)
            raise PowerOffError
        return real(*told, **more)

    monkeypatch.setattr(on, act, cut)
    with pytest.raises(PowerOffError):
        helmi.go()
    assert len(helmi.places()) <= 1
    helmi.two.rounds(4)
    assert helmi.places() == ["birch"]
    assert helmi.chat(helmi.birch) == ["Hello", "Hi"]
    assert sum(each.kind == MOVED for each in helmi.events(helmi.birch)) == 1


def test_a_damaged_text_and_nothing_of_it_is_there(helmi: Removal, monkeypatch):
    helmi.says(helmi.larch, 1, "Hello", "Hi")
    leaving = type(helmi.moves["larch"].going._goes)
    real = leaving.piece

    def damaged(self, move, at, most):
        piece = real(self, move, at, most)
        return piece[:-3] + b"xyz"

    monkeypatch.setattr(leaving, "piece", damaged)
    helmi.go()
    assert helmi.places() == ["larch"]
    with helmi.birch.user.local("cli"):
        assert helmi.helmi not in helmi.birch.sessions.repository.reserved_session_ids()
    with helmi.larch.user.local("cli"):
        [job] = JobJournal(helmi.larch.sessions).jobs(helmi.helmi)
    assert not job.paused


def test_its_page_and_its_diary_come_with_every_version(helmi: Removal):
    helmi_wrote = Whose(NoteBy(heinzel=helmi.helmi, name="Helmi", turn="t-1"))
    with helmi.larch.user.local("cli"):
        book = NoteBook(helmi.larch.kernel)
        made = book.make(helmi_wrote, "Diary of Helmi", "Monday", kind="Diary")
        book.go_on(helmi_wrote, made.note, add="Tuesday")
        versions = book.versions.all(made.note)
        book.make(helmi_wrote, "Shopping", "Milk")
    helmi.go()
    with helmi.birch.user.local("cli"):
        there = NoteBook(helmi.birch.kernel)
        with there.looking() as look:
            own = [each for each in look.all() if each.workspace == "birch"]
            assert [each.title for each in own] == ["Diary of Helmi"]
            assert "Tuesday" in there.open(look, made.note).text
        assert there.versions.all(made.note) == versions
        assert len(versions) == 2


def test_a_message_it_has_not_read_waits_for_it_there(helmi: Removal):
    with helmi.larch.user.local("cli"):
        nele = helmi.larch.heinzel("Nele")
        said = MessageJournal(helmi.larch.sessions).write(
            Address(heinzel=nele, name="Nele"), [Address(heinzel=helmi.helmi, name="Helmi")], "The door is open"
        )
    helmi.go()
    with helmi.birch.user.local("cli"):
        journal = MessageJournal(helmi.birch.sessions)
        [news] = journal.facts().news(helmi.helmi)
        came = journal.message(journal.facts(), news)
    assert (came.message_id, came.text) == (said.message_id, "The door is open")
    assert (came.by.name, came.by.workspace_name) == ("Nele", "larch")


def test_the_record_that_came_is_kept_as_it_was(helmi: Removal):
    helmi.go()
    [closed] = (helmi.birch.state_dir / "heinzel" / "moves" / "closed").glob("*.control.jsonl")
    kinds = [json.loads(line)["kind"] for line in closed.read_text().splitlines()]
    assert kinds[-1] == "heinzel.retired"
    assert leaves_by(helmi.events(helmi.larch)) == closed.name.split(".")[0]


def test_a_workspace_that_goes_off_half_way_leaves_it_in_one_place(helmi: Removal):
    helmi.go(rounds=0)
    helmi.larch.round()
    helmi.two.off(helmi.birch)
    helmi.two.rounds(3)
    assert len(helmi.places()) <= 1
    helmi.two.on(helmi.birch)
    helmi.two.clock.later(timedelta(minutes=20).total_seconds())
    helmi.two.rounds(6)
    assert len(helmi.places()) == 1


# What the person presses and sees -------------------------------------------------------------------------------------


@pytest.fixture
def person(helmi: Removal) -> Removal:
    """The same two, where hz's own services are the ones between them."""
    for side in (helmi.larch, helmi.birch):
        side.removals = Removals(side.kernel, side.sessions, side.between, side.moves)
    return helmi


def view(side: Side, heinzel: str):
    with side.user.local("cli"):
        return side.removals.view(heinzel)


def start(helmi: Removal) -> None:
    with helmi.larch.user.local("cli"):
        there = helmi.larch.removals.start(helmi.helmi, helmi.larch.removals.named("Birch"))
    assert there == "birch"


def test_its_page_says_how_far_it_is_and_where_it_lives(person: Removal):
    assert [each.model_dump() for each in view(person.larch, person.helmi).homes] == [
        {"connection": person.larch.connection.id, "name": "birch", "problem": ""}
    ]
    person.says(person.larch, 1, "How is the door?")
    start(person)
    person.larch.round()
    now = view(person.larch, person.helmi)
    assert (now.way, now.to, now.can_stay) == ("waits", "birch", True)
    with person.larch.user.local("cli"), person.larch.sessions.repository.control_writer(person.helmi) as writer:
        writer.append("interactive.abandoned", key=FIRST, turn=FIRST, data={})
    person.two.rounds(4)
    now = view(person.larch, person.helmi)
    assert (now.way, now.to, now.can_stay, now.says) == ("elsewhere", "birch", False, "It lives on birch now")
    there = view(person.birch, person.helmi)
    assert (there.way, there.moved_in.came_from, there.moved_in.again) == ("here", "larch", [])


def test_it_stays_when_its_person_says_so_in_time(person: Removal):
    person.says(person.larch, 1, "How is the door?")
    start(person)
    person.larch.round()
    with person.larch.user.local("cli"):
        person.larch.removals.stay(person.helmi)
    person.two.rounds(2)
    now = view(person.larch, person.helmi)
    assert (now.way, now.says) == ("here", "")
    assert person.places() == ["larch"]


def test_it_moves_to_none_that_is_off_or_shares_less(two: Two):  # noqa: F811
    helmi = Removal(two)
    side = helmi.larch
    side.removals = Removals(side.kernel, side.sessions, side.between, side.moves)
    two.off(helmi.birch)
    two.rounds(3)
    with side.user.local("cli"), pytest.raises(HeinzelError, match="birch is not there now"):
        side.removals.start(helmi.helmi, side.connection.id)


@pytest.mark.parametrize("off", ["larch", "birch"])
def test_the_switch_on_either_side_keeps_every_heinzel_where_it_is(person: Removal, off):
    side = getattr(person, off)
    side.between.allow(side.connection.id, "heinzels", on=False)
    person.two.rounds(2)
    for old in (person.larch, person.birch):
        [home] = old.removals.homes()
        assert "switch" in home.problem
    with person.larch.user.local("cli"), pytest.raises(HeinzelError, match="switch"):
        person.larch.removals.start(person.helmi, person.larch.connection.id)
    person.go()  # also one that began just before the press
    assert person.places() == ["larch"]
    side.between.allow(side.connection.id, "heinzels", on=True)
    person.two.rounds(2)
    person.go()
    assert person.places() == ["birch"]


@pytest.mark.parametrize("off", ["larch", "birch"])
@pytest.mark.parametrize("step", range(1, 7))
def test_switched_off_at_any_step_of_a_move_it_lives_in_one_place(person: Removal, step, off):
    side, sides = getattr(person, off), [person.larch, person.birch]
    person.go(rounds=0)
    for number in range(step):
        sides[number % 2].round()
    side.between.allow(side.connection.id, "heinzels", on=False)
    for _ in range(6):
        assert len(person.places()) <= 1
        person.two.rounds(1)
    person.two.clock.later(timedelta(minutes=20).total_seconds())
    person.two.rounds(6)
    assert len(person.places()) == 1


def test_one_press_gives_again_what_it_was_allowed_and_only_what_was_shown(person: Removal, monkeypatch):
    monkeypatch.setattr(_move_views, "_missing", lambda _kernel, may: "" if may.data == "calendar" else "Sign in first")
    access = Access(may=[MayRead(data="calendar"), MayRead(data="mail")])
    with person.larch.user.local("web-session"):  # a yes is a press in the app
        jobs = JobJournal(person.larch.sessions)
        ask = jobs.ask(person.helmi, access, by="heinzel")
        jobs.answer(person.helmi, ask.ask_id, ask.digest, yes=True)
    person.go()
    came = view(person.birch, person.helmi).moved_in
    assert [(each.says, each.needs) for each in came.again] == [
        ("Read your calendar in its jobs", ""),
        ("Read your mail in its jobs", "Sign in first"),
    ]
    with person.birch.user.local("web-session"):
        with pytest.raises(HeinzelError, match="not the list you saw"):
            _move_views.give_again(person.birch.kernel, person.birch.sessions, person.helmi, "0" * 32, yes=True)
        _move_views.give_again(person.birch.kernel, person.birch.sessions, person.helmi, came.shown, yes=True)
        assert JobJournal(person.birch.sessions).access(person.helmi).may == [MayRead(data="calendar")]
    left = view(person.birch, person.helmi).moved_in
    assert [each.needs for each in left.again] == ["Sign in first"]
    with person.birch.user.local("web-session"):
        _move_views.give_again(person.birch.kernel, person.birch.sessions, person.helmi, left.shown, yes=False)
    assert view(person.birch, person.helmi).moved_in.again == []


@pytest.mark.parametrize(("way", "caller"), [("cli", "person"), ("web-session", "agent"), ("api-bearer", "person")])
def test_only_a_press_in_the_app_moves_it(helmi: Removal, way, caller):
    for name, more in {
        "heinzel-move-start": {"connection": helmi.larch.connection.id},
        "heinzel-move-stop": {},
        "heinzel-move-take-back": {},
        "heinzel-move-allow": {"shown": "0" * 32},
    }.items():
        with pytest.raises(HeinzelError):
            invoke(helmi.larch, name, way, caller, heinzel=helmi.helmi, **more)
    helmi.two.rounds(4)
    assert helmi.places() == ["larch"]


def test_a_workspace_that_shares_less_can_neither_send_nor_fetch_one(two: Two):  # noqa: F811
    for side in (two.larch, two.birch):
        side.moves = Moves(side.kernel, two.clock)
        side.start()
    two.connect("handed-over", "handed-over")
    asked = MoveAsk(step="offer", move="move-" + "1" * 32, heinzel=HELMI, sealed="0" * 64, size=9)
    word = two.larch.between._asking.ask(two.larch.connection, "move", asked, MoveWord)
    assert (word.word, word.piece) == ("never", "")
    assert not two.birch.moves.store.begun


def test_nobody_can_fetch_one_that_lives_here(helmi: Removal):
    asked = MoveAsk(step="bring", move="move-" + "1" * 32, heinzel=helmi.helmi)
    word = helmi.birch.between._asking.ask(helmi.birch.connection, "move", asked, MoveWord)
    assert (word.word, word.piece) == ("never", "")
    assert helmi.places() == ["larch"]


@pytest.mark.parametrize("hidden", [False, True, "unreadable"])
def test_it_says_there_in_whose_chat_it_was_made_but_no_name_that_was_written_after_a_read(
    helmi: Removal, monkeypatch, hidden
):
    nele = helmi.larch.heinzel("Nele")
    with (
        helmi.larch.user.local("cli"),
        helmi.larch.sessions.repository.control_writer(nele) as writer,
    ):
        writer.append("crew.did", data={"did": "made", "other": helmi.helmi})

    def withheld(_, session):
        if hidden == "unreadable" and session == nele:
            msg = "no"
            raise HeinzelError(msg)
        return {("", "name")} if hidden and session == nele else frozenset()

    monkeypatch.setattr("heinzel.modules.heinzel._move_home.withheld", withheld)
    helmi.go()
    [moved] = [each for each in helmi.events(helmi.birch) if each.kind == MOVED]
    assert moved.data["made_by"] == {"heinzel": nele, "name": "" if hidden else "Nele"}


def test_who_lives_here_is_what_the_list_of_all_says_of_one_that_moved_too(helmi: Removal):
    def lives() -> list[bool]:
        said = list[bool]()
        for side in (helmi.larch, helmi.birch):
            with side.user.local("cli"):
                here = side.between.lives_here(helmi.helmi)
                assert here == any(each.session == helmi.helmi for each in side.between._living())
                said.append(here)
        return said

    assert lives() == [True, False]
    helmi.go()
    assert lives() == [False, True]


def test_it_knows_that_it_has_moved(helmi: Removal):
    with helmi.larch.user.local("cli"):
        assert "where_you_live" not in about_itself(helmi.larch.sessions, helmi.helmi)
    helmi.go()
    with helmi.birch.user.local("cli"):
        assert "In the workspace birch. You moved here from larch" in about_itself(helmi.birch.sessions, helmi.helmi)


def test_its_own_page_says_why_it_takes_no_message(helmi: Removal):
    helmi.go()
    with helmi.larch.user.local("cli"), pytest.raises(HeinzelError, match="its page says where"):
        helmi.larch.sessions.accept(helmi.helmi, MessageRequest(request_id="f" * 32, text="Hello"))


# Its person says it in the chat ---------------------------------------------------------------------------------------


@pytest.fixture
def chat(person: Removal):
    """A turn of Helmi's chat in which the person asked for it."""
    side = person.larch
    kernel = SimpleNamespace(provides=lambda kind: kind is Removals, resolve=lambda _: side.removals)

    def says(theirs: bool = True, **where):
        with side.user.local("cli"):
            crew = Crew(JobJournal(side.sessions), person.helmi)
            return move(kernel, crew, person.helmi, Where.model_validate(where), theirs=theirs)

    says.schemas = lambda: move_schemas(kernel)
    return says


def test_its_persons_word_moves_it(person: Removal, chat):
    [tool] = chat.schemas()
    assert tool["schema"]["properties"]["to"]["enum"] == ["birch"]
    assert chat(to="birch") == ("Helmi", "birch")
    person.two.rounds(4)
    assert person.places() == ["birch"]
    assert goes("Helmi", "Helmi", "birch").startswith("Helmi moves to birch")


def test_nobody_elses_word_moves_it_and_no_unknown_place(person: Removal, chat):
    with pytest.raises(HeinzelError, match="Only your person's own words"):
        chat(theirs=False, to="birch")
    with pytest.raises(HeinzelError, match="You can move to: birch"):
        chat(to="oak")
    person.two.rounds(4)
    assert person.places() == ["larch"]


def test_without_a_place_to_go_there_is_no_tool(person: Removal, chat):
    person.two.off(person.birch)
    person.two.rounds(3)
    assert chat.schemas() == []
    assert move_schemas(None) == []


def test_beside_a_folder_the_data_from_before_waits_with_a_reason(person: Removal, monkeypatch, tmp_path):
    monkeypatch.setattr(_move_views, "_missing", lambda _kernel, _may: "")
    folder = Access(may=[MayFolder(folder=str(tmp_path))])
    for side, access in ((person.larch, Access(may=[MayRead(data="calendar")])), (person.birch, folder)):
        with side.user.local("web-session"):
            jobs = JobJournal(side.sessions)
            ask = jobs.ask(person.helmi, access, by="person")
            jobs.answer(person.helmi, ask.ask_id, ask.digest, yes=True, person="macos")
        if side is person.larch:
            person.go()
    came = view(person.birch, person.helmi).moved_in
    [again] = came.again
    assert "calendar" in again.says
    assert "take the folder back first" in again.needs
    with person.birch.user.local("web-session"):
        _move_views.give_again(person.birch.kernel, person.birch.sessions, person.helmi, came.shown, yes=True)
        assert [may.kind for may in JobJournal(person.birch.sessions).access(person.helmi).may] == ["folder"]
