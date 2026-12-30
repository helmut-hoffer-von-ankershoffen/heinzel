"""A Heinzel deleted for good in a whole hz: its notes, alerts, widgets, commands and sub-Heinzels go (ADR 0148)."""

import os
import threading
from datetime import UTC, datetime, timedelta

import pytest

from heinzel import CurrentUser, HeinzelError, UsageEntry, UsageLog
from heinzel.modules.heinzel import _chat_parts, _heinzel_delete, _helper_record, _note_index, _note_profile
from heinzel.modules.heinzel._alert_board import AlertBoard
from heinzel.modules.heinzel._alert_models import Alert
from heinzel.modules.heinzel._artifact_journal import ArtifactJournal
from heinzel.modules.heinzel._artifact_memory import Memory, recall, remember
from heinzel.modules.heinzel._between import Between
from heinzel.modules.heinzel._chat_parts import PARTS
from heinzel.modules.heinzel._heinzel_delete import HeinzelDeletion
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_models import HeinzelJob, JobWhen
from heinzel.modules.heinzel._job_tools import JobTools
from heinzel.modules.heinzel._message_journal import MessageJournal
from heinzel.modules.heinzel._message_models import Address
from heinzel.modules.heinzel._message_wakes import MessageWakes
from heinzel.modules.heinzel._native_memory import CardMemory, Cell, keep_memory
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_erase import DIARY
from heinzel.modules.heinzel._note_models import NoteBy, Whose
from heinzel.modules.heinzel._note_profile import Profiles
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import HeinzelAppearance
from heinzel.testing import scaled
from tests.unit.modules.heinzel_between_support import Two, two  # noqa: F401

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

SECRET = "marzipan"


class Whole:
    """One hz with two Heinzels: Ada, who goes, and Bo, who stays. Both have something of everything."""

    def __init__(self, kernel) -> None:
        self.kernel, self.state = kernel, kernel.settings.state_dir
        self.crud, self.deletion = kernel.resolve(SessionCrud), kernel.resolve(HeinzelDeletion)
        self.book = NoteBook(kernel)
        self.ada, self.bo = (self.filled(name) for name in ("Ada", "Bo"))

    def filled(self, name: str) -> str:
        session = self.crud.new_chat(f"create-{name}", name, initial_message=f"Hello, no {SECRET}").session_id
        Profiles(self.kernel).refresh(session)
        by = Whose(NoteBy(heinzel=session, name=name))
        self.book.make(by, f"Diary of {name}, December 2026", f"We ate {SECRET}.", kind=DIARY)
        self.book.make(by, f"Recipe of {name}", "Flour and eggs.")
        printed = self.state / "heinzel-commands" / session / "printed-0"
        printed.mkdir(parents=True)
        (printed / "c-1.txt").write_text(SECRET)
        helpers = self.state / "helpers"
        helpers.mkdir(exist_ok=True)
        (helpers / f"{session}.h-1.lock").touch()  # its process was lost
        alert = Alert(
            session_id=session,
            name=name,
            appearance=HeinzelAppearance(),
            key="topic:cake",
            title=SECRET,
            opens="chat",
            at=datetime.now(UTC),
        )
        with self.board.changed(datetime.now(UTC)) as board:
            up, _ = board.place(alert, datetime.now(UTC), at_night=False)
            board.settle(up.alert_id, datetime.now(UTC), "")
        said = {"do": "make", "shows": "value", "title": f"Cake of {name}", "value": 3}
        JobTools(self.crud, session, self.kernel).dispatch("widget", said)
        remember(self.state, self.widget(session), Memory(spoken={"cake": SECRET}))
        return session

    @property
    def board(self) -> AlertBoard:
        return AlertBoard(self.state, self.crud.repository.principal_id)

    def widget(self, session: str) -> str:
        [kept] = ArtifactJournal(self.crud).kept(session)
        return kept.artifact.artifact_id

    def left(self) -> dict[str, set[str]]:
        """Whose things are there, of each kind."""
        with self.book.looking() as look:
            titles = {page.title for page in look.pages()} | {hit.note.title for hit in look.search(limit=100)[1]}
        return {
            "notes": titles,
            "commands": {each.name for each in (self.state / "heinzel-commands").iterdir() if each.is_dir()},
            "helpers": {each.name.split(".")[0] for each in (self.state / "helpers").glob("*.lock")},
            "alerts": {each.alert.session_id for each in self.board.read().alerts},
        }


@pytest.fixture
def whole(make_kernel):
    kernel = make_kernel(builtins=True)
    with kernel.resolve(CurrentUser).local("web-session"):
        yield Whole(kernel)


def used(whole: Whole, session: str | None, name: str, **more: object) -> None:
    """One request of a Heinzel, as an answer writes it down."""
    said = {"at": datetime.now(UTC), "cause": "chat", "input_tokens": 100, "cost_usd": 0.5, "turn": "turn-1"}
    entry = UsageEntry.model_validate(said | {"session": session, "heinzel": name} | more)
    whole.kernel.resolve(UsageLog).record(entry)


def names_it(whole: Whole, *words: str) -> set[str]:
    """Every file and folder below hz's own that has one of the `words` in it or in its name."""
    root = whole.state.parent
    return {
        str(each.relative_to(root))
        for each in root.rglob("*")
        for word in words
        if word in each.name or (each.is_file() and word.encode() in each.read_bytes())
    }


def test_its_name_leaves_the_index_with_the_list_of_what_changed(whole, monkeypatch):
    """The index keeps how that list begins, where the newest notes stand: here it begins with all of them."""
    monkeypatch.setattr(_note_index, "_BEGINS", 10_000)
    name = "Quillfeather"
    session = whole.crud.new_chat("create-quill", name, initial_message="Hello").session_id
    whole.book.make(Whose(NoteBy(heinzel=session, name=name)), f"Diary of {name}, December 2026", "Jam.", kind=DIARY)
    index = whole.book.own / "index.sqlite"
    whole.left()  # a look
    assert name.encode() in index.read_bytes()
    assert whole.deletion.delete(session).deleted_at
    assert name.encode() not in index.read_bytes()


def test_its_name_is_nowhere_in_the_folder_of_hz_any_more(whole):
    name, job = "Quillfeather", "Marmalade at dawn"
    session = whole.crud.new_chat("create-quill", name, initial_message=f"Hello, I am {name}").session_id
    Profiles(whole.kernel).refresh(session)
    whole.book.make(Whose(NoteBy(heinzel=session, name=name)), f"Diary of {name}, December 2026", "Jam.", kind=DIARY)
    said = HeinzelJob(job_id="jam", title=job, task="Cook.", when=JobWhen(times=["08:00"]))
    JobJournal(whole.crud).save(session, said)
    used(whole, session, name)
    used(whole, session, name, turn="turn-2", job="jam", job_title=job, cause="scheduled")
    assert "hz_state_dir/ai/usage.jsonl" in names_it(whole, name) & names_it(whole, job) & names_it(whole, session)

    assert whole.deletion.delete(session).deleted_at

    assert names_it(whole, name, job) == set()
    used(whole, session, name, job="jam", job_title=job)  # an answer that ends only now
    assert names_it(whole, name, job) == set()
    # Its number alone stays: in the line that a Heinzel was deleted, in the name of an empty lock, and for a day in
    # what tells the other windows that it is gone.
    kept = {each.split("/", 3)[-1] for each in names_it(whole, session)}
    news = "heinzel-news.json"
    assert kept == {"catalog/creations/session.jsonl", "catalog/index.sqlite", f"notes/nights/{session}.lock", news}


def bos_alone(whole: Whole) -> dict[str, set[str]]:
    return {
        "notes": {"Bo", "Diary of Bo, December 2026", "Recipe of Bo", "Recipe of Ada"},
        "commands": {whole.bo},
        "helpers": {whole.bo},
        "alerts": {whole.bo},
    }


def test_all_of_one_goes_and_all_of_the_other_stays(whole):
    widget, others = whole.widget(whole.ada), whole.widget(whole.bo)
    (whole.board.path.parent / f".{whole.board.path.name}-ab12.tmp").write_text(SECRET)  # hz ended while it wrote
    values = whole.state / "heinzel" / "pages"
    (values / f".{widget}.json-ab12").write_text(SECRET)

    for heinzel, page in ((whole.ada, widget), (whole.bo, others)):
        keep_memory(whole.state, heinzel, page, CardMemory(cells={"glasses": Cell(value=5)}))
    assert {each.name for each in Profiles(whole.kernel).all(kept=True)} == {"Ada", "Bo"}
    assert _note_profile._PAGES_READ

    result = whole.deletion.delete(whole.ada)

    assert result.deleted_at
    assert [each.name for each in (whole.state / "heinzel" / "cards").iterdir()] == [whole.bo]
    assert _note_profile._PAGES_READ == {}
    assert (result.waits_for, result.stays_on, result.copies_unknown) == ([], [], False)
    assert whole.left() == bos_alone(whole)
    assert [each.name for each in values.iterdir()] == [f"{others}.json"]
    assert recall(whole.state, others).spoken == {"cake": SECRET}
    assert not list(whole.board.path.parent.glob(".*"))
    assert [each.session_id for each in whole.crud.listing().sessions] == [whole.bo]


@pytest.mark.parametrize("part", [each.what for each in PARTS])
def test_hz_that_ends_in_the_middle_goes_on_by_itself(whole, monkeypatch, part):
    class PowerCutError(BaseException):
        """Nothing in hz catches it, as nothing catches the end of a process."""

    def cut(*_):
        raise PowerCutError

    with monkeypatch.context() as patched:
        broken = tuple(each._replace(forget=cut) if each.what == part else each for each in PARTS)
        patched.setattr(_chat_parts, "PARTS", broken)
        with pytest.raises(PowerCutError):
            whole.deletion.delete(whole.ada)
    assert whole.crud.repository.deletion_state(whole.ada) == "deleting"
    assert [each.session_id for each in whole.crud.listing().sessions] == [whole.bo]

    whole.deletion.finish_pending()

    assert whole.crud.repository.deletion_state(whole.ada) == "deleted"
    assert whole.left() == bos_alone(whole)
    assert whole.deletion.delete(whole.ada).deleted_at  # asked again: the same answer, and nothing more goes
    assert whole.left() == bos_alone(whole)


def test_one_that_is_held_keeps_everything_and_says_why(whole, monkeypatch):
    before, why = whole.left(), "It is moving to another workspace. Let it stay here first"
    monkeypatch.setattr(_chat_parts, "HOLDS", (lambda *_: "", lambda _, chat: why if chat == whole.ada else ""))
    with pytest.raises(HeinzelError, match="Nothing was deleted: It is moving"):
        whole.deletion.delete_or_go_on(whole.ada)
    assert whole.crud.repository.deletion_state(whole.ada) == "live"
    assert whole.left() == before
    assert whole.deletion.delete(whole.bo).deleted_at


def at_work(whole: Whole, begun: threading.Event, let_go: threading.Event, *, hears: bool) -> threading.Thread:
    """A sub-Heinzel that works on after its Heinzel's answer, and ends when it is asked to."""

    def stop_asked() -> bool:
        events = whole.crud.repository.control_read(whole.ada).events
        return any(each.kind == _helper_record.STOP and each.data["id"] == "h-2" for each in events)

    def work() -> None:
        with (
            whole.kernel.resolve(CurrentUser).local("web-session"),
            _helper_record.place(whole.state, whole.ada, "h-2"),
        ):
            begun.set()
            while not let_go.wait(scaled(0.02)):
                if hears and stop_asked():
                    return

    thread = threading.Thread(target=work)
    thread.start()
    assert begun.wait(scaled(10))
    return thread


def test_a_sub_heinzel_at_work_is_stopped_first(whole):
    let_go = threading.Event()
    thread = at_work(whole, threading.Event(), let_go, hears=True)
    try:
        assert whole.deletion.delete(whole.ada).deleted_at
    finally:
        let_go.set()
        thread.join()
    assert whole.left() == bos_alone(whole)


def test_a_sub_heinzel_that_does_not_end_keeps_everything(whole, monkeypatch):
    monkeypatch.setattr(_heinzel_delete, "STOPPING", 0.2)
    let_go = threading.Event()
    thread = at_work(whole, threading.Event(), let_go, hears=False)
    try:
        with pytest.raises(HeinzelError, match="Nothing was deleted: a sub-Heinzel"):
            whole.deletion.delete(whole.ada)
        assert whole.crud.repository.deletion_state(whole.ada) == "live"
    finally:
        let_go.set()
        thread.join()


def test_a_mac_that_is_asleep_is_named_and_loses_its_copy_when_it_wakes(two: Two, monkeypatch):  # noqa: F811
    here, there = two.larch, two.birch
    session = here.heinzel("Ada")
    with here.user.local("cli"):
        Profiles(here.kernel).refresh(session)
        mine = NoteBook(here.kernel).make(Whose(NoteBy()), "Peas", "In May.").note
    two.connect()
    copies = there.root / here.name
    assert sorted(each.name for each in copies.rglob("*.md")) == ["Ada.md", "Peas.md"]
    resolve = here.kernel.resolve
    monkeypatch.setattr(here.kernel, "resolve", lambda what: here.between if what is Between else resolve(what))
    two.off(there)
    with here.user.local("web-session"):
        deletion = resolve(HeinzelDeletion)
        assert deletion.delete(session).waits_for == ["birch"]
        two.rounds()
        assert deletion.delete(session).waits_for == ["birch"]
        two.on(there)
        two.clock.later(700)
        two.rounds()
        assert deletion.delete(session).waits_for == []
        with NoteBook(here.kernel).looking() as look:
            assert look.by_id(mine) is not None
    assert [each.name for each in copies.rglob("*.md")] == ["Peas.md"]
    assert not list((there.root / ".trash").rglob("Ada*"))


def test_what_still_waited_for_it_wakes_nobody_and_its_writer_hears_why(whole, caplog):
    messages = MessageJournal(whole.crud)
    messages.write(Address(heinzel=whole.bo, name="Bo"), [Address(heinzel=whole.ada, name="Ada")], "Still there?")
    whole.deletion.delete(whole.ada)
    whole.kernel.resolve(MessageWakes)._wake(whole.ada, lambda: False, 0.0)
    held = messages.facts().holds(whole.ada, datetime.now(UTC))
    assert held is not None
    assert held.why == "It was deleted for good"
    assert not [each for each in caplog.records if "heinzel.message" in each.getMessage()]


def test_one_that_had_no_page_names_no_other_mac(whole, monkeypatch):
    monkeypatch.setattr(Between, "cut_with_copies", lambda _: ["an old one"])
    bare = whole.crud.new_chat("create-bare", "Cy").session_id
    assert whole.deletion.delete(bare).stays_on == []
    assert whole.deletion.delete(whole.ada).stays_on == ["an old one"]
    assert _chat_parts.ELSEWHERE[0](whole.deletion, datetime.now(UTC) + timedelta(hours=1)).stays == []


def test_wiping_rereads_a_log_even_when_two_versions_have_the_same_size_and_time(whole):
    folder = whole.book.folder
    log = folder.root / folder.own / "log.md"
    log.write_text("# Log\n\nQuillfeather\n")
    whole.book.index.wipe()
    index = whole.book.own / "index.sqlite"
    assert b"Quillfeather" in index.read_bytes()
    stamp = log.stat().st_mtime_ns
    log.write_text("# Log\n\nTwelve stars\n")
    os.utime(log, ns=(stamp, stamp))
    whole.book.index.wipe()
    assert b"Quillfeather" not in index.read_bytes()
    assert b"Twelve stars" in index.read_bytes()
