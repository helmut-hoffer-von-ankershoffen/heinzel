"""What still goes on for a Heinzel when it is told to move, and what may be written where it has left (ADR 0225)."""

import asyncio
import contextlib
import shutil
import subprocess
import sys
import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _dream, _helpers, _move_home, _turn_summary
from heinzel.modules.heinzel import _helper_record as record
from heinzel.modules.heinzel._at_work import at_work
from heinzel.modules.heinzel._between_call import TIMEOUT, NotThereError
from heinzel.modules.heinzel._chat_places import switch_here
from heinzel.modules.heinzel._chat_room import ChatRoom
from heinzel.modules.heinzel._data_journal import ANSWERED, always_since
from heinzel.modules.heinzel._dream import Night
from heinzel.modules.heinzel._dream_day import DREAMED
from heinzel.modules.heinzel._dream_models import Gathered
from heinzel.modules.heinzel._helper_run import Asked, Caller, Done
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_limit import set_limit
from heinzel.modules.heinzel._job_models import Access, JobRun, MayRead
from heinzel.modules.heinzel._job_records import TAKEN
from heinzel.modules.heinzel._job_runs import JobRuns
from heinzel.modules.heinzel._message_journal import MessageJournal
from heinzel.modules.heinzel._move_gave import waits
from heinzel.modules.heinzel._move_home import Arriving
from heinzel.modules.heinzel._move_marks import MOVED
from heinzel.modules.heinzel._move_models import MoveAsk, MoveWord
from heinzel.modules.heinzel._thing_journal import ThingJournal
from heinzel.modules.heinzel._turn_history import SUMMARY
from heinzel.testing._timing import scaled
from tests.unit.modules.heinzel_between_support import Side, two  # noqa: F401
from tests.unit.modules.heinzel_moves_home_test import FIRST, PowerOffError, Removal, chat, helmi, person  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

HELPER = f"h-{1:010x}"


def comes_home(helmi: Removal) -> None:  # noqa: F811
    """It goes as soon as it can, and it can come back."""
    helmi.two.rounds(4)
    assert helmi.places() == ["birch"]
    helmi.go(helmi.birch)
    assert helmi.places() == ["larch"], [each.why for each in helmi.moves["birch"].store.all_leaving()]


# What goes on beside its answers -------------------------------------------------------------------------------------


def test_a_helper_ends_first_and_its_heinzel_gets_the_answer(helmi: Removal, monkeypatch):  # noqa: F811
    helmi.says(helmi.larch, 1, "Look it up, tell me later", "I will")
    larch, ends, begun = helmi.larch, threading.Event(), threading.Event()

    async def work(_caller, _asked, _rights, hears):
        begun.set()
        await asyncio.to_thread(ends.wait, scaled(60))
        hears.step(1, "web:search", "done")
        return Done("done", "It is done.", "The door is green")

    monkeypatch.setattr(_helpers, "work", work)
    with larch.user.local("cli"):
        caller = Caller(SimpleNamespace(_crud=larch.sessions), larch.kernel, helmi.helmi, FIRST, None, lambda: None)
        before = set(threading.enumerate())
        over, _ = _helpers.start(caller, Asked(HELPER, "look it up"), wait=False)
        [thread] = [each for each in threading.enumerate() if each not in before and each.name == "hz-helper"]
        assert begun.wait(scaled(20))
    helmi.go(rounds=1)
    assert helmi.places() == ["larch"]
    ends.set()
    assert over.wait(scaled(20))
    thread.join(scaled(20))
    helmi.two.rounds(3)
    assert helmi.places() == ["birch"]
    assert helmi.events(larch)[-1].kind == "heinzel.retired"  # nothing below it, so nothing shuts the way back
    birch = helmi.birch
    with birch.user.local("cli"):
        [helper] = record.known(birch.sessions.repository, birch.state_dir, helmi.helmi)
        assert (helper.state, helper.answer) == ("done", "The door is green")
        journal = MessageJournal(birch.sessions)
        [news] = journal.facts().news(helmi.helmi)
        assert "The door is green" in journal.message(journal.facts(), news).text


def test_a_helper_lost_with_its_process_holds_up_no_move_and_no_way_back(helmi: Removal):  # noqa: F811
    larch = helmi.larch
    with larch.user.local("cli"), larch.sessions.repository.control_writer(helmi.helmi) as writer:
        writer.append(record.STARTED, key=HELPER, data={"id": HELPER, "wait": False})
    helmi.go()
    for side in (larch, helmi.birch):
        with side.user.local("cli"):
            [helper] = record.known(side.sessions.repository, side.state_dir, helmi.helmi)
        assert helper.state == "cut-off"
    comes_home(helmi)


def test_a_summary_written_ahead_is_finished_first(helmi: Removal, monkeypatch):  # noqa: F811
    larch, meanwhile = helmi.larch, []
    for number in range(1, 13):
        helmi.says(larch, number, f"Question {number} " + "word " * 300, f"Answer {number} " + "word " * 300)

    async def asked(*_):
        await asyncio.to_thread(helmi.go, rounds=2)
        meanwhile.append(helmi.places())
        return SimpleNamespace(
            outcome=SimpleNamespace(summary="- they talked"), conversation=SimpleNamespace(usage=None)
        )

    async def aside(*_, **__):
        return None, []

    monkeypatch.setattr(_turn_summary, "_asked", asked)
    monkeypatch.setattr(_turn_summary, "counted", lambda *_: 0)
    pace = SimpleNamespace(history_bytes=30_000)
    service = SimpleNamespace(
        plugin_selected=lambda _: None, pace_of=lambda _: pace, pace_with=lambda *_: pace, aside=aside
    )
    with larch.user.local("web-session"):
        assert asyncio.run(ChatRoom(service, larch.sessions, larch.user).prepare(helmi.helmi))
    assert meanwhile == [["larch"]]
    comes_home(helmi)
    assert sum(each.kind == SUMMARY for each in helmi.events(larch)) == 1


def test_a_night_ends_first(helmi: Removal, monkeypatch):  # noqa: F811
    larch, meanwhile = helmi.larch, []
    helmi.says(larch, 1, "The choir sings on Tuesdays", "Noted")

    class Asking:
        requests, cost = 1, 0.0

        def __init__(self, *_: object) -> None:
            pass

        def fits(self, *_: object) -> bool:
            return True

        has_room = fits

        async def ask(self, *_: object) -> Gathered:
            await asyncio.to_thread(helmi.go, rounds=2)
            meanwhile.append(helmi.places())
            return Gathered()

    monkeypatch.setattr(_dream, "Asking", Asking)
    service = SimpleNamespace(current=larch.user, person=lambda: None)
    with larch.user.local("web-session"):
        night = Night(larch.kernel, larch.sessions, service, helmi.helmi).run()
    assert (night.problem, meanwhile) == ("", [["larch"]])
    comes_home(helmi)
    assert sum(each.kind == DREAMED for each in helmi.events(larch)) == 1


def test_no_night_begins_where_it_has_left(helmi: Removal):  # noqa: F811
    helmi.says(helmi.larch, 1, "The choir sings on Tuesdays", "Noted")
    helmi.go()
    service = SimpleNamespace(current=helmi.larch.user, person=lambda: None)
    with helmi.larch.user.local("web-session"), pytest.raises(HeinzelError, match="retired"):
        Night(helmi.larch.kernel, helmi.larch.sessions, service, helmi.helmi).run()
    comes_home(helmi)


def test_a_run_tells_its_end_first(helmi: Removal, monkeypatch):  # noqa: F811
    larch, meanwhile = helmi.larch, []

    def report(*_: object) -> None:  # its end is written down, and the notice is only being sent
        helmi.go(rounds=2)
        meanwhile.append(helmi.places())

    monkeypatch.setattr(JobRuns, "_report", report)
    chats = SimpleNamespace(current=larch.user, _ends=None)
    with larch.user.local("cli"):
        runs = JobRuns(larch.kernel, larch.sessions, chats)
        run = JobRun(run_id="run-" + "1" * 40, job_id="job-noon", started_at=datetime.now(UTC), outcome="running")
        job = runs._journal.start_run(helmi.helmi, run, timedelta(minutes=5))
        runs._finish(helmi.helmi, job, run.model_copy(update={"outcome": "done"}), None)
    assert meanwhile == [["larch"]]
    comes_home(helmi)


def test_what_another_process_does_for_it_counts_too(helmi: Removal):  # noqa: F811
    with helmi.larch.user.local("cli"), at_work(helmi.larch.sessions, helmi.helmi):
        pass
    [lock] = helmi.larch.user.directory.parent.rglob(f"{helmi.helmi}/at-work.lock")
    holds = (
        "import fcntl, sys; held = open(sys.argv[1]); fcntl.flock(held, fcntl.LOCK_SH); "
        "print('held', flush=True); sys.stdin.read()"
    )
    other = subprocess.Popen(
        [sys.executable, "-c", holds, str(lock)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
    )
    try:
        assert other.stdout.readline() == "held\n"
        helmi.go(rounds=2)
        assert helmi.places() == ["larch"]
    finally:
        other.communicate(timeout=scaled(20))
    comes_home(helmi)


# What is written where it has left ------------------------------------------------------------------------------------


def _rename(side: Side, heinzel: str) -> None:
    now = side.sessions.snapshot(heinzel)
    side.sessions.profile(heinzel, "rename-1", now.profile_revision, name="Nora")


def _file(side: Side, heinzel: str) -> str:
    [thing] = [each for each in ThingJournal(side.sessions, heinzel).all() if each.kind == "text"]
    return thing.file


WRITES = {
    "name": _rename,
    "access": lambda side, heinzel: JobJournal(side.sessions).take_access(heinzel),
    "file": lambda side, heinzel: ThingJournal(side.sessions, heinzel).note(_file(side, heinzel), name="other.txt"),
    "no file": lambda side, heinzel: ThingJournal(side.sessions, heinzel).drop(_file(side, heinzel)),
    "limit": lambda side, heinzel: set_limit(side.sessions, heinzel, 3.0),
    "place": lambda side, heinzel: switch_here(side.sessions, heinzel, "mcp:any", on=False),
}


@pytest.mark.parametrize("what", WRITES)
def test_a_change_where_it_left_is_refused_and_shuts_no_way_back(helmi: Removal, what):  # noqa: F811
    larch = helmi.larch
    with larch.user.local("web-session"):
        jobs = JobJournal(larch.sessions)
        ask = jobs.ask(helmi.helmi, Access(may=[MayRead(data="calendar")]), by="heinzel")
        jobs.answer(helmi.helmi, ask.ask_id, ask.digest, yes=True)
        ThingJournal(larch.sessions, helmi.helmi).take(b"The door is green", "door.txt", "chat")
    helmi.go()
    before = helmi.events(larch)
    with larch.user.local("web-session"), pytest.raises(HeinzelError, match="only there you can change it"):
        WRITES[what](larch, helmi.helmi)
    assert helmi.events(larch) == before
    comes_home(helmi)


def test_what_was_said_before_it_left_may_be_said_again(helmi: Removal):  # noqa: F811
    repository = helmi.larch.sessions.repository
    with helmi.larch.user.local("cli"):
        with repository.control_writer(helmi.helmi) as writer:
            said = writer.append("mood.thanked", key="once", data={})
        helmi.go()
        with repository.control_writer(helmi.helmi) as writer:
            assert writer.append("mood.thanked", key="once", data={}) == said
        with repository.main_writer(helmi.helmi) as writer, pytest.raises(HeinzelError, match="another workspace"):
            writer.append("mood.thanked", key="twice", data={})


# Guards that nothing else holds ---------------------------------------------------------------------------------------


def test_an_always_for_its_persons_data_ends_with_a_move(person: Removal):  # noqa: F811
    repository = person.larch.sessions.repository
    with person.larch.user.local("web-session"), repository.control_writer(person.helmi) as writer:
        who = {"owner": repository.principal_id, "origin": repository.authentication}
        writer.append(ANSWERED, key="data-1", data={"kind": "mail", "answer": "always", **who})
    assert list(always_since(person.events(person.larch))) == ["mail"]
    person.go()
    assert person.places() == ["birch"]
    assert always_since(person.events(person.birch)) == {}


@pytest.mark.parametrize("step", ["offer", "settle"])
def test_switched_off_no_new_one_comes_whatever_the_other_side_asks(helmi: Removal, step):  # noqa: F811
    birch, larch = helmi.birch, helmi.larch
    birch.between.allow(birch.connection.id, "heinzels", on=False)
    asked = MoveAsk(step=step, move="move-" + "1" * 32, heinzel=helmi.helmi, name="Helmi", sealed="0" * 64, size=9)
    word = larch.between._asking.ask(larch.connection, "move", asked, MoveWord)
    assert (word.word, "switched off" in word.why) == ("never", True)
    assert not birch.moves.arriving()
    if step == "settle":  # its last word: switched on again, that one does not come either
        birch.between.allow(birch.connection.id, "heinzels", on=True)
        assert larch.between._asking.ask(larch.connection, "move", asked, MoveWord).word == "never"
        assert not birch.moves.arriving()


def test_one_that_lives_here_from_an_old_copy_of_the_disk_does_not_come_in_over_itself(
    helmi: Removal,  # noqa: F811
    tmp_path,
):
    helmi.go()
    records = helmi.birch.user.directory.parent / "heinzel-sessions"
    shutil.copytree(records, tmp_path / "copy")
    helmi.go(helmi.birch)
    assert helmi.places() == ["larch"]
    shutil.rmtree(records)
    shutil.copytree(tmp_path / "copy", records)
    helmi.go()
    last = max(helmi.moves["larch"].store.all_leaving(), key=lambda each: each.began)
    assert (last.state, last.why) == ("stays", "This Heinzel lives here already")
    assert helmi.works(helmi.larch)


# One side is gone, or its list is ------------------------------------------------------------------------------------


class Stuck:
    """Helmi has all its things at birch, birch has written down `here`, and Helmi could not begin there."""

    def __init__(self, helmi: Removal, monkeypatch, problem: type[BaseException] = OSError) -> None:  # noqa: F811
        self.helmi, self.is_so = helmi, True
        real, tries = Arriving.begin, list[str]()

        def begin(arriving, heinzel, move, may):
            tries.append(move)
            if self.is_so:
                raise problem
            return real(arriving, heinzel, move, may)

        monkeypatch.setattr(Arriving, "begin", begin)
        helmi.go(rounds=0)
        while not tries:
            with contextlib.suppress(PowerOffError):
                helmi.birch.round()
                helmi.larch.round()
        [there] = helmi.moves["birch"].store.all_coming()
        assert (there.state, there.begun, helmi.places()) == ("here", False, [])

    def taken_back(self) -> None:
        """Its person cuts the connection at larch, sees that it does not live on birch, and takes it back."""
        larch, moves = self.helmi.larch, self.helmi.moves["larch"]
        with larch.user.local("web-session"):
            larch.between.cut(larch.connection.id)
            moves.going.take_back(moves.one_of(self.helmi.helmi).move)
        assert self.helmi.places() == ["larch"]

    def later(self) -> None:
        """What was in the way at birch is gone, and birch looks after its connections."""
        self.is_so = False
        for _ in range(2):
            self.helmi.two.clock.later(3600)
            self.helmi.birch.round()


@pytest.mark.parametrize(
    "then",
    [
        "birch is on again",
        "larch is off",
        "the power was cut",
        "it is cut on birch too",
        "birch visits another",
        "birch hears of the cut",
    ],
)
def test_one_that_was_taken_back_never_begins_where_it_was_decided(helmi: Removal, monkeypatch, then):  # noqa: F811
    stuck = Stuck(helmi, monkeypatch, PowerOffError if then == "the power was cut" else OSError)
    larch, birch = helmi.larch, helmi.birch
    if then == "birch hears of the cut":
        stuck.is_so = False
    else:
        helmi.two.off(birch)
    stuck.taken_back()
    if then == "larch is off":
        helmi.two.off(larch)
    helmi.two.on(birch)
    if then == "the power was cut":
        birch.start()
    stuck.is_so = False
    with birch.user.local("web-session"):
        if then == "it is cut on birch too":
            birch.between.cut(birch.connection.id)
        if then == "birch visits another":
            other = SimpleNamespace(id="ws-" + "2" * 32, shares="everything")
            helmi.moves["birch"].visit(other, lambda _: MoveWord(word="wait"))
    assert helmi.places() == ["larch"]
    stuck.later()
    assert helmi.places() == ["larch"]


def test_one_that_is_decided_begins_there_only_once_its_old_computer_asks_again(
    helmi: Removal,  # noqa: F811
    monkeypatch,
):
    stuck = Stuck(helmi, monkeypatch)
    helmi.two.off(helmi.larch)
    stuck.later()
    assert helmi.places() == []
    helmi.two.on(helmi.larch)
    helmi.two.rounds(2)
    assert helmi.places() == ["birch"]
    assert [each.state for each in helmi.moves["larch"].store.all_leaving()] == ["gone"]


class HeldUp:
    """Birch stalls in the middle of a question of larch, which stops waiting."""

    def __init__(self, helmi: Removal, monkeypatch, act: str, *, hears: bool = True, waits: bool = True) -> None:  # noqa: F811
        """`hears`: birch hears of a cut; `waits`: larch waits as long as it does for any answer."""
        self.helmi, self.waits, self.go_on = helmi, waits, threading.Event()
        self._real, self._inside, self._threads = helmi.two.cable.ask, threading.Event(), list[threading.Thread]()
        self._hears, self._went_on, real = hears, list[bool](), getattr(Arriving, act)

        def stalls(*told):
            self._inside.set()
            self._went_on.append(self.go_on.wait(scaled(30)))
            return real(*told)

        monkeypatch.setattr(Arriving, act, stalls)
        monkeypatch.setattr(helmi.two.cable, "ask", self._ask)
        helmi.go(rounds=0)
        helmi.larch.round()
        while not self._inside.is_set():
            helmi.birch.round()
            helmi.larch.round()

    def _ask(self, address, door, headers, body):
        if door == "cut" and not self._hears:
            raise NotThereError
        if self.go_on.is_set() or (door != "cut" and b'"settle"' not in body):
            return self._real(address, door, headers, body)
        answers, done = list[object](), threading.Event()

        def asks() -> None:
            with contextlib.suppress(Exception):
                answers.append(self._real(address, door, headers, body))
            done.set()

        self._threads.append(threading.Thread(target=asks, daemon=True))
        self._threads[-1].start()
        while not done.wait(scaled(0.01)):
            if door == "cut" and self.helmi.birch.connection.state == "ended":
                raise NotThereError  # heard, and it waits for the question before it
            if door == "move" and self._inside.is_set():
                if self.waits:
                    self.helmi.two.clock.later(TIMEOUT)
                raise NotThereError  # at once, if the line breaks
        return answers[0]

    def ends(self) -> None:
        """Birch goes on where it stalled."""
        self.go_on.set()
        for each in self._threads:
            each.join(scaled(30))
            assert not each.is_alive()
        assert self._went_on[0], "birch went on by itself before the end of the test"


@pytest.mark.parametrize("act", ["make", "begin", "_goes_on_here"])
@pytest.mark.parametrize(
    ("hears", "waits"),
    [(True, True), (False, True), (True, False)],
    ids=["birch hears of the cut", "birch hears nothing", "the line breaks and birch hears of the cut"],
)
def test_one_taken_back_while_its_new_home_stalls_never_begins_there(
    helmi: Removal,  # noqa: F811
    monkeypatch,
    act,
    hears,
    waits,
):
    stall = HeldUp(helmi, monkeypatch, act, hears=hears, waits=waits)
    larch, moves = helmi.larch, helmi.moves["larch"]
    with larch.user.local("web-session"):
        larch.between.cut(larch.connection.id)
        assert helmi.places() == []
        moves.going.take_back(moves.one_of(helmi.helmi).move)
    stall.ends()
    assert helmi.places() == ["larch"]
    for _ in range(2):
        helmi.two.clock.later(3600)
        helmi.birch.round()
        larch.round()
    assert helmi.places() == ["larch"]


@pytest.mark.parametrize("act", ["make", "begin", "_goes_on_here"])
def test_one_whose_new_home_stalled_begins_there_at_the_next_question(helmi: Removal, monkeypatch, act):  # noqa: F811
    stall = HeldUp(helmi, monkeypatch, act)
    stall.ends()
    assert helmi.places() == []
    helmi.two.rounds(1)
    assert helmi.places() == ["birch"]
    assert [each.state for each in helmi.moves["larch"].store.all_leaving()] == ["gone"]


@pytest.mark.parametrize("act", ["write_beside", "put_in_place"])
@pytest.mark.parametrize("then", ["it goes on", "it is taken back"])
def test_the_power_goes_off_right_before_it_works(helmi: Removal, monkeypatch, act, then):  # noqa: F811
    """It begins with the next question all the same, or, once taken back, it can move there another time."""
    larch, birch, access = helmi.larch, helmi.birch, Access(may=[MayRead(data="calendar")])
    with larch.user.local("web-session"):
        jobs = JobJournal(larch.sessions)
        ask = jobs.ask(helmi.helmi, access, by="heinzel")
        jobs.answer(helmi.helmi, ask.ask_id, ask.digest, yes=True)
    real, mark = getattr(_move_home, act), Arriving._mark

    def cut_off(*told):
        if act == "write_beside":
            real(*told)
        raise PowerOffError

    def marks(*told):
        with monkeypatch.context() as power:
            power.setattr(_move_home, act, cut_off)
            mark(*told)

    with monkeypatch.context() as last:
        last.setattr(Arriving, "_mark", marks)
        with pytest.raises(PowerOffError):
            helmi.go()
    assert (helmi.places(), helmi.events(birch)[-1].kind) == ([], "heinzel.retired")
    if then == "it is taken back":
        with larch.user.local("web-session"):
            larch.between.cut(larch.connection.id)
            helmi.moves["larch"].going.take_back(helmi.moves["larch"].one_of(helmi.helmi).move)
        with birch.user.local("web-session"):
            birch.between.cut(birch.connection.id)
        assert helmi.places() == ["larch"]
        helmi.two.connect()
        helmi.go(rounds=0)
    helmi.two.rounds(3)
    assert helmi.places() == ["birch"], [each.why for each in helmi.moves["larch"].store.all_leaving()]
    events = helmi.events(birch)
    assert [each.kind for each in events[-3:]] == [MOVED, TAKEN, "heinzel.restored"]
    assert waits(events)[1].access == access


def test_one_that_works_there_gets_the_rest_of_its_things_while_its_old_computer_is_off(
    helmi: Removal,  # noqa: F811
    monkeypatch,
):
    real, broken = Arriving._bring_the_rest, [True]

    def rest(self, head, folder):
        if broken:
            raise OSError
        return real(self, head, folder)

    monkeypatch.setattr(Arriving, "_bring_the_rest", rest)
    helmi.go()
    store = helmi.moves["birch"].store
    assert (helmi.places(), [each.begun for each in store.all_coming()]) == (["birch"], [False])
    helmi.two.off(helmi.larch)
    broken.clear()
    helmi.two.clock.later(3600)
    helmi.birch.round()
    assert (helmi.places(), [each.begun for each in store.all_coming()]) == (["birch"], [True])


@pytest.mark.parametrize("act", ["_put", "take_in", "_bring_the_rest"])
def test_one_that_was_half_way_in_when_it_was_cut_off_can_come_another_time(
    helmi: Removal,  # noqa: F811
    monkeypatch,
    act,
):
    on = type(helmi.birch.sessions.repository) if act == "take_in" else Arriving
    real = getattr(on, act)

    def cut_off(*told, **more):
        real(*told, **more)
        raise PowerOffError

    with monkeypatch.context() as power:
        power.setattr(on, act, cut_off)
        with pytest.raises(PowerOffError):
            helmi.go()
    for side in (helmi.larch, helmi.birch):
        side.start()
    larch, birch = helmi.larch, helmi.birch
    lives_there = helmi.places() == ["birch"]
    helmi.two.off(birch)
    with larch.user.local("web-session"):
        larch.between.cut(larch.connection.id)
        if not lives_there:
            helmi.moves["larch"].going.take_back(helmi.moves["larch"].one_of(helmi.helmi).move)
    helmi.two.on(birch)
    with birch.user.local("web-session"):
        birch.between.cut(birch.connection.id)
    assert helmi.places() == (["birch"] if lives_there else ["larch"])
    helmi.two.connect()
    if not lives_there:
        helmi.go(rounds=3)
    assert helmi.places() == ["birch"]


def test_a_damaged_list_of_workspaces_takes_only_this_tool_from_a_chat(person: Removal, chat):  # noqa: F811
    assert chat.schemas()
    person.larch.between.store.path.write_bytes(b"not a database at all" * 200)
    assert chat.schemas() == []
