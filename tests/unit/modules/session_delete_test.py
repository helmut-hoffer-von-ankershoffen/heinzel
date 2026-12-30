"""Deleting a Heinzel for good: what goes, what stays, refusals and resume (ADR 0148)."""

import contextvars
import sqlite3
import threading
import time
from datetime import UTC, datetime

import pytest

from heinzel import CallIdentity, CurrentUser, HeinzelError, SessionStore, Settings, Status
from heinzel.kernel._lets import OperationLet
from heinzel.modules.heinzel import _chat_parts, _heinzel_delete
from heinzel.modules.heinzel._chat_parts import Copies, Part
from heinzel.modules.heinzel._cross_history import CrossHistoryRequest, search_owner_history
from heinzel.modules.heinzel._heinzel_delete import HeinzelDeletion
from heinzel.modules.heinzel._history_fts import _CACHES, indexed_search  # pyright: ignore[reportPrivateUsage]
from heinzel.modules.heinzel._history_search import HistorySearchRequest
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import MessageRequest, SessionCosts
from heinzel.modules.heinzel._session_repository import SESSION_NAMESPACES, PersonalSessionRepository
from heinzel.modules.heinzel._thing_journal import ThingJournal, tidy_all
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_stop import StopWatch
from heinzel.modules.system.notify._removal import forget_heinzel
from heinzel.modules.system.runner._models import RunnerSettings
from heinzel.modules.system.runner.chat._models import ChatContext, ChatMessage, ChatSettings
from heinzel.modules.system.runner.chat._removal import ChatRemoval
from heinzel.modules.system.runner.chat._store import ChatStore
from heinzel.services.core._notifications import HeinzelNoticeRemoval
from heinzel.services.session._chat_services import DamagedChat, PersonalChatRemoval
from heinzel.testing import scaled

pytestmark = pytest.mark.unit

AT = datetime(2026, 11, 13, tzinfo=UTC)


class _PowerCutError(OSError):
    def __init__(self) -> None:
        super().__init__("power cut")


class _Notices(HeinzelNoticeRemoval):
    def __init__(self) -> None:
        self.forgotten: list[str] = []

    def forget_heinzel(self, session_id: str) -> int:
        self.forgotten.append(session_id)
        return 0


class _StoreNotices(HeinzelNoticeRemoval):
    def __init__(self, store) -> None:
        self.store = store

    def forget_heinzel(self, session_id: str) -> int:
        return forget_heinzel(self.store, AT, session_id)


class _Chats(PersonalChatRemoval):
    def __init__(self) -> None:
        self.removed: list[str] = []
        self.broken: list[str] = []
        self.swept = 0

    def remove_personal(self, session_id: str) -> int:
        self.removed.append(session_id)
        return 1

    def damaged(self) -> list[DamagedChat]:
        return [DamagedChat(each, AT, f"/chats/{each}") for each in self.broken]

    def remove_damaged(self, name: str) -> None:
        self.broken.remove(name)

    def sweep(self) -> None:
        self.swept += 1


@pytest.fixture
def current(tmp_path):
    current = CurrentUser(tmp_path / "state" / "identity")
    with current.local("cli"):
        yield current


@pytest.fixture
def crud(current):
    return SessionCrud(
        PersonalSessionRepository(current, clock=lambda: AT),
        lambda: SessionCosts(session_max_usd=2, message_max_usd=0.2),
        clock=lambda: AT,
    )


@pytest.fixture
def chats():
    return _Chats()


@pytest.fixture
def notices():
    return _Notices()


@pytest.fixture
def deletion(crud, chats, notices):
    return HeinzelDeletion(crud, chats, notices)


def _owner_root(crud: SessionCrud):
    repository = crud.repository
    assert isinstance(repository, PersonalSessionRepository)
    return repository.current.directory.parent / "heinzel-sessions" / repository.principal_id


def _retired(crud: SessionCrud, request: str, name: str) -> str:
    created = crud.new_chat(request, name, initial_message=f"Hello {name}")
    crud.accept(created.session_id, MessageRequest(request_id=f"m-{request}", text="Remember the blue door"))
    crud.retire(created.session_id, f"retire-{request}")
    # A folder left by a release that still had channel delivery: deletion removes it too.
    with SessionStore(_owner_root(crud) / "channel-processing").writer(created.session_id):
        pass
    return created.session_id


def test_delete_removes_every_per_heinzel_store_and_keeps_only_a_tombstone(crud, deletion, chats):
    kept = crud.new_chat("create-keep", "Keep").session_id
    gone = _retired(crud, "create-ada", "Ada")
    root = _owner_root(crud)
    assert all((root / namespace / gone).is_dir() for namespace in SESSION_NAMESPACES)

    result = deletion.delete(gone)

    assert result.session_id == gone
    assert result.deleted_at == AT
    for namespace in SESSION_NAMESPACES:
        assert not (root / namespace / gone).exists()
        assert not any(path.name.endswith(gone) for path in (root / namespace).iterdir())
        assert all(head.session != gone for head in SessionStore(root / namespace).heads())
    assert chats.removed == [gone]
    assert [item.session_id for item in crud.listing().sessions] == [kept]
    with pytest.raises(HeinzelError, match="No such personal Heinzel"):
        crud.snapshot(gone)
    catalog = SessionStore(root / "catalog").read("creations").events
    mine = [event for event in catalog if event.data.get("session_id") == gone]
    assert [event.kind for event in mine] == ["creation.reserved", "creation.deleting", "creation.deleted"]
    assert mine[-1].data == {"session_id": gone}
    assert b"blue door" not in b"".join(path.read_bytes() for path in root.rglob("*") if path.is_file())
    repository = crud.repository
    repository.verify_reserved_session_stores(repository.reserved_session_ids())


def test_one_that_is_not_retired_goes_as_well(crud, deletion):
    session = crud.new_chat("create-di", "Di").session_id
    assert deletion.delete(session).deleted_at == AT
    assert crud.listing().sessions == []


def _begun(crud: SessionCrud, session: str) -> str:
    """The turn of a message that is being answered."""
    turn = interactive_turn_id("m-1")
    with crud.repository.control_writer(session) as writer:
        writer.append("interactive.started", key=turn, turn=turn, data={"message_id": "m-1"})
    return turn


def test_an_answer_that_goes_on_is_stopped_first(crud, deletion):
    session = crud.new_chat("create-ed", "Ed").session_id
    turn = _begun(crud, session)
    watch, seen, holds = StopWatch(crud.repository, session, turn), list[str](), threading.Event()

    def answer() -> None:
        with crud.repository.main_writer(session):
            holds.set()
            until = time.monotonic() + scaled(10)
            while not watch.wanted() and time.monotonic() < until:
                time.sleep(scaled(0.01))
            seen.append(crud.repository.deletion_state(session))

    running = threading.Thread(target=contextvars.copy_context().run, args=(answer,))
    running.start()
    assert holds.wait(scaled(5))
    assert deletion.delete(session).deleted_at == AT
    running.join(scaled(5))
    assert seen == ["live"]  # it could still end properly: nothing was gone yet


def test_one_that_does_not_end_keeps_everything(crud, deletion, monkeypatch):
    monkeypatch.setattr(_heinzel_delete, "STOPPING", 0.2)
    session = crud.new_chat("create-ef", "Ef").session_id
    with crud.repository.main_writer(session), pytest.raises(HeinzelError, match="Nothing was deleted"):
        deletion.delete(session)
    assert crud.repository.deletion_state(session) == "live"
    assert crud.snapshot(session).name == "Ef"


def test_a_part_that_stays_keeps_the_record_but_not_the_other_parts(crud, deletion, monkeypatch):
    session, asked = crud.new_chat("create-eg", "Eg").session_id, list[str]()

    def busy(_it: object, _chat: str) -> None:
        asked.append("busy")
        if asked.count("busy") == 1:
            msg = "busy right now"
            raise HeinzelError(msg)

    parts = (Part("the first", busy), Part("the second", lambda _it, _chat: asked.append("second")))
    monkeypatch.setattr(_chat_parts, "PARTS", parts)
    with pytest.raises(HeinzelError, match="busy right now"):
        deletion.delete(session)
    assert asked == ["busy", "second"]
    assert crud.repository.deletion_state(session) == "deleting"
    assert (_owner_root(crud) / "control" / session).is_dir()
    assert deletion.delete(session).deleted_at == AT


@pytest.mark.parametrize("state", ["living", "retired", "restored", "busy", "deleted"])
def test_no_part_is_touched_unless_the_heinzel_is_being_deleted(crud, deletion, monkeypatch, state):
    """A part takes away what it is asked for and checks nothing itself: its page and its diary hang on this."""
    monkeypatch.setattr(_heinzel_delete, "STOPPING", 0.2)
    asked = list[str]()
    monkeypatch.setattr(_chat_parts, "PARTS", (Part("its page", lambda _it, chat: asked.append(chat)),))
    session = crud.new_chat("create-ep", "Ep").session_id
    if state in {"retired", "restored"}:
        crud.retire(session, "retire-1")
    if state == "restored":
        crud.retire(session, "restore-1", retired=False)
    if state == "deleted":
        deletion.delete(session)
        assert asked == [session]
        asked.clear()
        deletion.delete(session)
    elif state == "busy":
        with crud.repository.main_writer(session), pytest.raises(HeinzelError, match="Nothing was deleted"):
            deletion.delete(session)
    else:
        with pytest.raises(HeinzelError, match="not being deleted"):
            deletion.finish(session)
    deletion.finish_pending()
    assert asked == []


def test_from_the_mark_on_the_record_is_refused(crud, deletion):
    """The notes, the commands and the dream rely on it: each looks once more under its own lock before it writes."""
    session = crud.new_chat("create-eq", "Eq").session_id
    repository = crud.repository
    repository.mark_deleting(session)  # nothing has gone yet
    assert (_owner_root(crud) / "control" / session).is_dir()
    with pytest.raises(HeinzelError, match="No such personal Heinzel"):
        repository.control_read(session)
    for writer in (repository.control_writer, repository.main_writer):
        with pytest.raises(HeinzelError, match="No such personal Heinzel"), writer(session):
            pytest.fail("nobody may write any more")


def test_what_is_left_after_it_began_is_no_refusal(crud, deletion, monkeypatch):
    session = crud.new_chat("create-em", "Em").session_id

    def stays(_it: object, _chat: str) -> None:
        msg = "A command of it can't be ended"
        raise HeinzelError(msg)

    monkeypatch.setattr(_chat_parts, "PARTS", (Part("its commands", stays),))
    said = deletion.delete_or_go_on(session)
    assert (said.deleted_at, said.unfinished) == (None, "A command of it can't be ended")
    assert crud.listing().sessions == []
    monkeypatch.undo()
    deletion.finish_pending()
    assert crud.repository.deletion_state(session) == "deleted"


def test_one_that_did_not_begin_is_refused(crud, deletion, monkeypatch):
    monkeypatch.setattr(_heinzel_delete, "STOPPING", 0.2)
    session = crud.new_chat("create-en", "En").session_id
    with crud.repository.main_writer(session), pytest.raises(HeinzelError, match="Nothing was deleted"):
        deletion.delete_or_go_on(session)
    assert crud.repository.deletion_state(session) == "live"


def test_other_computers_that_still_have_a_copy_are_named(current, deletion, monkeypatch):
    crud = deletion.crud = SessionCrud(
        PersonalSessionRepository(current), lambda: SessionCosts(session_max_usd=2, message_max_usd=0.2)
    )  # a clock that goes on
    session, went = crud.new_chat("create-eh", "Eh").session_id, list[datetime]()

    def ask(_it: object, since: datetime) -> Copies:
        assert since <= went[0]  # what a part took away before the end counts as well
        return Copies(waits=["Garden Mac"], stays=["Old Mac"])

    parts = (Part("its page", lambda _it, _chat: went.append(datetime.now(UTC))),)
    monkeypatch.setattr(_chat_parts, "PARTS", parts)
    monkeypatch.setattr(_chat_parts, "ELSEWHERE", (ask, ask))
    said = deletion.delete(session)
    assert (said.waits_for, said.stays_on) == (["Garden Mac"], ["Old Mac"])
    assert deletion.delete(session) == said


def test_it_does_not_pass_over_that_it_cannot_tell_who_has_a_copy(crud, deletion, monkeypatch):
    def torn(_it: object, _since: datetime) -> Copies:
        msg = "The list can't be read now"
        raise HeinzelError(msg)

    monkeypatch.setattr(_chat_parts, "ELSEWHERE", (torn, lambda _it, _since: Copies(["Garden Mac"], [])))
    said = deletion.delete(crud.new_chat("create-el", "El").session_id)
    assert (said.deleted_at, said.waits_for, said.copies_unknown) == (AT, ["Garden Mac"], True)


def test_the_question_can_name_what_goes(current, deletion):
    # The clock of today, not the one of the other tests: a file that was not sent waits for one day.
    crud = deletion.crud = SessionCrud(
        PersonalSessionRepository(current), lambda: SessionCosts(session_max_usd=2, message_max_usd=0.2)
    )
    session = crud.new_chat("create-ei", "Ei").session_id
    ThingJournal(crud, session).take(b"Roses by the wall", "plan.txt", "chat")
    said = deletion.preview(session)
    assert (said.name, said.jobs, said.files) == ("Ei", [], 1)


def test_a_file_that_arrives_while_its_chat_goes_is_tidied_away(crud, deletion):
    session = crud.new_chat("create-ej", "Ej").session_id
    folder = ThingJournal(crud, session).above() / session
    deletion.delete(session)
    folder.mkdir(parents=True)
    (folder / "late.txt").write_text("late", encoding="utf-8")
    tidy_all(crud)
    assert not folder.exists()


def test_the_files_of_a_living_chat_are_not_forgotten(crud):
    session = crud.new_chat("create-ek", "Ek").session_id
    with pytest.raises(HeinzelError, match="being deleted"):
        ThingJournal(crud, session).forget()


def test_only_the_app_has_it_and_only_for_its_person(make_kernel):
    from heinzel.heads import mcp
    from heinzel.heads._exposure import exposed

    kernel = make_kernel(builtins=True)
    final = {"heinzel_delete_for_good", "heinzel_delete_unclear_chat"}
    for head in (mcp.HEAD, "mcp-stdio", "mcp-http", "mcp-check-in", "cli", "api-private"):
        assert not final & {item.name for item in exposed(kernel, head)}, head
    assert final <= {item.name for item in exposed(kernel, "web")}


class _NotAskedError(Exception):
    """The deletion was reached."""


class _Reached:
    """Stands for the deletion: whoever gets to it has passed every question before."""

    def __getattr__(self, name: str):
        raise _NotAskedError(name)


FINAL = (
    ("delete-for-good", "cannot_be_undone", {}),
    ("delete-unclear-chat", "may_be_of_another", {"chat": "0123456789abcdef"}),
)


def _final(kernel, name: str) -> OperationLet:
    [let] = [let for record, let in kernel.lets(OperationLet) if (record.qualname, let.name) == ("heinzel", name)]
    return let


@pytest.mark.parametrize(("name", "yes", "more"), FINAL)
def test_no_agent_deletes_and_nobody_without_the_yes(make_kernel, name, yes, more):
    kernel = make_kernel(builtins=True)
    let, user = _final(kernel, name), kernel.resolve(CurrentUser)
    assert let.agents == "never"
    asked = {"session_id": "hz-01JC0000000000000000000000", **more}
    everything = frozenset({"private:read", "private:write"})

    def call(way: str, *, said: bool) -> None:
        with user.using(CallIdentity(user.owner(), way, "someone", "hz", everything)):
            let.func(user, _Reached(), **asked, **{yes: said})

    for way in ("mcp-stdio", "mcp-http", "daemon", "heinzel", "local-agent", "token"):
        with pytest.raises(HeinzelError, match="Only you delete"):
            call(way, said=True)
    with pytest.raises(HeinzelError, match="Say that you know"):
        call("web-session", said=False)
    with pytest.raises(_NotAskedError):  # the way that is open, so that the others are closed for their own reason
        call("web-session", said=True)


def test_a_damaged_chat_nobody_can_tell_is_named_and_goes_only_by_a_press(crud, deletion, chats):
    chats.broken = ["0123456789abcdef", "fedcba9876543210"]
    session = crud.new_chat("create-un", "Un").session_id
    with pytest.raises(HeinzelError, match="Only after"):
        deletion.delete_unclear(session, "0123456789abcdef")

    gone = deletion.delete(session)

    assert gone.deleted_at is not None
    assert not gone.unfinished
    assert [each.name for each in gone.unclear_chats] == chats.broken == ["0123456789abcdef", "fedcba9876543210"]
    assert [each.name for each in deletion.delete_unclear(session, "0123456789abcdef")] == ["fedcba9876543210"]
    [check] = deletion.health()  # it is named later as well, and is no fault that calls the person
    assert check.status is Status.UP
    assert "/chats/fedcba9876543210" in check.detail


def test_delete_again_returns_the_same_tombstone(crud, deletion):
    gone = _retired(crud, "create-bo", "Bo")
    first = deletion.delete(gone)
    assert deletion.delete(gone) == first


def test_delete_refuses_an_unknown_heinzel(deletion):
    with pytest.raises(HeinzelError, match="No such personal Heinzel"):
        deletion.delete("hz-01JC0000000000000000000000")


@pytest.mark.real_disk_syncs
@pytest.mark.parametrize("fail_at", range(len(SESSION_NAMESPACES) + 1))
def test_a_crash_in_the_middle_is_finished_by_the_next_list(crud, deletion, monkeypatch, fail_at):
    session = _retired(crud, "create-fy", "Fy")
    repository = crud.repository
    original = repository.remove_session_store
    calls: list[str] = []

    def crashing(namespace: str, session_id: str) -> None:
        if len(calls) == fail_at:
            raise _PowerCutError
        calls.append(namespace)
        original(namespace, session_id)

    monkeypatch.setattr(repository, "remove_session_store", crashing)
    if fail_at == len(SESSION_NAMESPACES):
        monkeypatch.setattr(repository, "mark_deleted", lambda _session: (_ for _ in ()).throw(OSError("power cut")))
    with pytest.raises(OSError, match="power cut"):
        deletion.delete(session)
    assert repository.deletion_state(session) == "deleting"
    assert repository.pending_deletions() == (session,)
    assert crud.listing().sessions == []
    repository.verify_reserved_session_stores(repository.reserved_session_ids())

    monkeypatch.undo()
    assert deletion.listing().sessions == []

    assert repository.deletion_state(session) == "deleted"
    assert repository.pending_deletions() == ()
    root = _owner_root(crud)
    assert not any((root / namespace / session).exists() for namespace in SESSION_NAMESPACES)


def test_a_failing_resume_is_logged_and_retried(crud, deletion, monkeypatch, caplog):
    session = _retired(crud, "create-gu", "Gu")
    repository = crud.repository
    monkeypatch.setattr(repository, "mark_deleted", lambda _session: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError, match="disk full"):
        deletion.delete(session)
    deletion.finish_pending(now=0.0)
    assert "heinzel.delete.resume_failed" in caplog.text
    assert "Gu" not in caplog.text.replace(session, "")  # the session id at most, never its name
    monkeypatch.undo()
    deletion.finish_pending(now=59.0)  # backing off: a list polled again soon does not retry yet
    assert repository.deletion_state(session) == "deleting"
    deletion.finish_pending(now=60.0)
    assert repository.deletion_state(session) == "deleted"


class _NoRoom(sqlite3.Connection):
    """An index on a disk that is full: it can be read, but not written anew."""

    def execute(self, sql, *more):
        if sql == "VACUUM":
            msg = "database or disk is full"
            raise sqlite3.OperationalError(msg)
        return super().execute(sql, *more)


def test_a_full_disk_leaves_it_unfinished_and_never_hides_the_others(crud, deletion, monkeypatch):
    kept = crud.new_chat("create-keep", "Keep").session_id
    session, real = _retired(crud, "create-fu", "Fu"), sqlite3.connect
    with monkeypatch.context() as patched:
        patched.setattr("heinzel.services.session._index_kept.take", lambda *_: None)  # each opens one of its own
        patched.setattr(sqlite3, "connect", lambda *args, **more: real(*args, **more, factory=_NoRoom))
        said = deletion.delete_or_go_on(session)
        assert said.deleted_at is None
        assert "free space" in said.unfinished
        for _ in range(2):
            assert [each.session_id for each in deletion.listing().sessions] == [kept]
        due, delay = _heinzel_delete._RETRY[session]
        assert (due > 0, delay) == (True, 60.0)  # one try, and the second look waits
        assert crud.repository.deletion_state(session) == "deleting"

    deletion.finish_pending(now=due)

    assert crud.repository.deletion_state(session) == "deleted"
    assert b"blue door" not in b"".join(path.read_bytes() for path in _owner_root(crud).rglob("*") if path.is_file())


@pytest.mark.parametrize("fault", [sqlite3.OperationalError("disk I/O error"), RuntimeError("a mistake of hz")])
def test_no_fault_of_one_deletion_reaches_the_list(crud, deletion, monkeypatch, fault):
    kept = crud.new_chat("create-keep", "Keep").session_id
    session = _retired(crud, "create-ga", "Ga")
    crud.repository.mark_deleting(session)

    def breaks(_it: object, _chat: str) -> None:
        raise fault

    with monkeypatch.context() as patched:
        patched.setattr(_chat_parts, "PARTS", (Part("its page", breaks),))
        assert [each.session_id for each in deletion.listing().sessions] == [kept]
        assert _heinzel_delete._RETRY[session][1] == 60.0
    assert deletion.finish(session).deleted_at == AT


def test_an_index_that_fails_in_a_part_keeps_no_other_part_and_is_no_raw_fault(crud, deletion, monkeypatch):
    session, went = crud.new_chat("create-gb", "Gb").session_id, list[str]()

    def breaks(_it: object, _chat: str) -> None:
        msg = "disk I/O error"
        raise sqlite3.OperationalError(msg)

    monkeypatch.setattr(_chat_parts, "PARTS", (Part("one", breaks), Part("two", lambda _it, chat: went.append(chat))))
    said = deletion.delete_or_go_on(session)
    assert (said.deleted_at, said.unfinished) == (None, "The disk refused to remove a part of it.")
    assert went == [session]


def test_finish_refuses_a_heinzel_that_is_not_being_deleted(crud, deletion):
    session = crud.new_chat("create-hy", "Hy").session_id
    with pytest.raises(HeinzelError, match="not being deleted"):
        deletion.finish(session)
    with pytest.raises(HeinzelError, match="marked for deletion"):
        crud.repository.remove_session_store("main", session)
    with pytest.raises(HeinzelError, match="marked for deletion"):
        crud.repository.mark_deleted(session)
    crud.retire(session, "retire-1")
    with pytest.raises(HeinzelError, match="marked for deletion"):
        crud.repository.remove_session_store("catalog", session)


def test_a_writer_that_waited_past_the_deletion_removes_what_it_recreated(crud, deletion, monkeypatch):
    session = _retired(crud, "create-io", "Io")
    deletion.delete(session)
    repository = crud.repository
    assert isinstance(repository, PersonalSessionRepository)
    # The ownership check passed just before the deletion; the writer then won the lock afterwards.
    monkeypatch.setattr(repository, "_owned", lambda _session: None)
    with pytest.raises(HeinzelError, match="No such personal Heinzel"), repository.control_writer(session):
        pytest.fail("a deleted Heinzel must not be written")
    assert not (_owner_root(crud) / "control" / session).exists()


def test_replaying_the_creation_of_a_deleted_heinzel_is_refused(crud, deletion):
    session = _retired(crud, "create-jo", "Jo")
    deletion.delete(session)
    with pytest.raises(HeinzelError, match="was deleted"):
        crud.new_chat("create-jo", "Jo", initial_message="Hello Jo")


def test_owner_wide_ledgers_keep_their_records(crud, deletion):
    kept = crud.new_chat("create-ka", "Ka").session_id
    session = _retired(crud, "create-ku", "Ku")
    with crud.repository.budget_writer(session) as writer:
        writer.append("model.ledger-initialized", key="initialized", data={"owner": "me"})
    deletion.delete(session)
    assert [event.kind for event in crud.repository.budget_read(kept).events] == ["model.ledger-initialized"]


def test_search_skips_a_deleted_heinzel_and_forgets_its_index(crud, deletion):
    kept = crud.new_chat("create-la", "La", initial_message="Remember the blue door").session_id
    session = _retired(crud, "create-lu", "Lu")
    indexed_search(crud, HistorySearchRequest(session_id=session, query="blue door"))
    assert any(key[2] == session for key in _CACHES)

    deletion.delete(session)

    assert not any(key[2] == session for key in _CACHES)
    seen: list[str | None] = []
    cursor = None
    for _ in range(20):
        page = search_owner_history(crud, CrossHistoryRequest(query="blue door", cursor=cursor))
        seen.append(page.session_id)
        assert page.status != "blocked"
        if page.next_cursor is None:
            break
        cursor = page.next_cursor
    assert kept in seen
    assert session not in seen


def test_the_runner_removes_the_owner_chats_bound_to_the_heinzel(tmp_path, current, crud):
    session = crud.new_chat("create-mo", "Mo").session_id
    other = crud.new_chat("create-mu", "Mu").session_id
    store = ChatStore(Settings(state_dir=tmp_path / "runner"), ChatSettings(), RunnerSettings(), current)
    bound = store.create(ChatContext(kind="text", ref=session), personal_session_id=session)
    legacy = store.create(ChatContext(kind="text", ref=session))
    kept = store.create(ChatContext(kind="text", ref=other), personal_session_id=other)
    plain = store.create(None)

    assert ChatRemoval(store).remove_personal(session) == 2

    remaining = {path.name for path in store.root.iterdir() if path.is_dir()}
    assert remaining == {kept.id, plain.id}
    assert bound.id not in remaining
    assert legacy.id not in remaining
    assert ChatRemoval(store).remove_personal(session) == 0


def test_the_runner_refuses_while_a_bound_chat_is_busy(tmp_path, current, crud):
    session = crud.new_chat("create-no", "No").session_id
    store = ChatStore(Settings(state_dir=tmp_path / "runner"), ChatSettings(), RunnerSettings(), current)
    bound = store.create(ChatContext(kind="text", ref=session), personal_session_id=session)
    with store.locked(bound.id), pytest.raises(HeinzelError, match="busy"):
        ChatRemoval(
            ChatStore(Settings(state_dir=tmp_path / "runner"), ChatSettings(), RunnerSettings(), current)
        ).remove_personal(session)
    assert store.directory(bound.id).is_dir()


@pytest.mark.parametrize("missing", ["system.runner", "system.notify"])
def test_a_turned_off_module_refuses_up_front_and_keeps_a_started_deletion_waiting(crud, chats, notices, missing):
    session = _retired(crud, "create-mi", "Mi")
    partial = HeinzelDeletion(
        crud, None if missing == "system.runner" else chats, None if missing == "system.notify" else notices
    )
    with pytest.raises(HeinzelError, match=f"Turn on {missing}"):
        partial.delete(session)
    assert crud.repository.deletion_state(session) == "live"

    crud.repository.mark_deleting(session)
    with pytest.raises(HeinzelError, match=f"Turn on {missing} to finish"):
        partial.finish(session)
    assert crud.repository.deletion_state(session) == "deleting"  # no tombstone over content left behind
    assert HeinzelDeletion(crud, chats, notices).finish(session).session_id == session


def test_notify_removes_the_heinzel_from_recovery_archives_and_rebinds_the_receipt(settings):
    import hashlib
    import json

    from heinzel.modules.system.notify import NotifyService, NotifySettings

    notify = NotifyService(settings, NotifySettings(), {"working_hours": "09-18", "timezone": "UTC"}, clock=lambda: AT)
    gone, kept = "hz-01JC0000000000000000000001", "hz-01JC0000000000000000000002"
    archive = notify.store.directory.parent / "notify-recovery" / "20261101T000000000000Z-abcd"
    archive.mkdir(parents=True)
    notices = [{"route": f"/heinzel?chat={gone}", "title": "secret"}, {"route": f"/heinzel?chat={kept}", "title": "ok"}]
    (archive / "notices.json").write_text(json.dumps(notices))
    (archive / "receipt.json").write_text(
        json.dumps({"originals": [{"name": "notices.json", "sha256": "x", "size": 1}]})
    )
    (archive / "looked.json").write_text("{}")
    (archive.parent / "stray-file").write_text("not an archive")
    other = archive.parent / "20261102T000000000000Z-ef01"
    other.mkdir()
    (other / "notices.json").write_text(json.dumps({"notices": [{"route": f"/heinzel?chat={gone}&x=1"}]}))
    nothing = archive.parent / "20261103T000000000000Z-ef02"
    nothing.mkdir()
    (nothing / "notices.json").write_text(json.dumps({"other": 1}))

    assert forget_heinzel(notify.store, AT, gone) == 2

    text = (archive / "notices.json").read_text()
    assert "secret" not in text
    receipt = json.loads((archive / "receipt.json").read_text())
    assert receipt["originals"][0]["sha256"] == hashlib.sha256(text.encode()).hexdigest()
    assert receipt["redactions"][0]["notices_removed"] == 1
    assert json.loads((other / "notices.json").read_text()) == {"notices": []}
    assert forget_heinzel(notify.store, AT, gone) == 0


def test_delete_refuses_while_a_document_change_has_no_outcome(crud, deletion):
    session = _retired(crud, "create-pi", "Pi")
    target = "a" * 64
    with crud.repository.draft_target_writer(session, target) as writer:
        writer.append("draft.target-intent", key="append-1", data={"session": session})
    with pytest.raises(HeinzelError, match="no known outcome"):
        deletion.delete(session)
    with crud.repository.draft_target_writer(session, target) as writer:
        writer.append("draft.target-settled", key="append-1", data={})
    assert deletion.delete(session).deleted_at == AT


def test_shared_ledgers_refuse_a_writer_that_waited_past_the_deletion(crud, deletion, monkeypatch):
    session = _retired(crud, "create-qa", "Qa")
    deletion.delete(session)
    repository = crud.repository
    monkeypatch.setattr(repository, "_owned", lambda _session: None)
    for opened in (
        lambda: repository.budget_writer(session),
        lambda: repository.subscription_writer(session),
        lambda: repository.draft_target_writer(session, "b" * 64),
    ):
        with pytest.raises(HeinzelError, match="No such personal Heinzel"), opened():
            pytest.fail("no ledger record may land after the deletion")


def test_remove_drops_quarantined_index_copies(crud, deletion):
    session = _retired(crud, "create-ra", "Ra")
    control = _owner_root(crud) / "control"
    stale = control / ".index-0123456789abcdef01234567.sqlite"
    stale.write_bytes(b"old copy")
    deletion.delete(session)
    assert not stale.exists()


def test_notify_forgets_the_notices_of_one_heinzel(settings):
    from heinzel import NoticeKind
    from heinzel.modules.system.notify import NotifyService, NotifySettings

    notify = NotifyService(settings, NotifySettings(), {"working_hours": "09-18", "timezone": "UTC"}, clock=lambda: AT)
    gone, kept = "hz-01JC0000000000000000000001", "hz-01JC0000000000000000000002"
    for index, (session, suffix) in enumerate([(gone, ""), (gone, "&tab=1"), (kept, "")]):
        notify.emit_once(
            NoticeKind.HEINZEL,
            f"Title {index}",
            "Body",
            route=f"/heinzel?chat={session}{suffix}",
            command="hz",
            key=f"k{index}",
        )
    assert forget_heinzel(notify.store, AT, gone) == 2
    assert [notice.route for notice in notify.recent()] == [f"/heinzel?chat={kept}"]
    assert forget_heinzel(notify.store, AT, gone) == 0


def test_canary_no_byte_of_a_deleted_heinzel_remains_anywhere(tmp_path, settings, current, crud):
    import json

    from heinzel import NoticeKind
    from heinzel.modules.system.notify import NotifyService, NotifySettings

    ascii_canary = "CANARY-7f3a9c-Quokka"
    wide_canary = "Kan\u00e4rchen-\u03a97-\u00df"  # also searched JSON-escaped, as an ASCII-only writer stores it
    forms = [ascii_canary.encode(), wide_canary.encode(), json.dumps(wide_canary)[1:-1].encode()]
    name = f"{wide_canary} {ascii_canary}"
    text = f"{ascii_canary} {wide_canary}"
    kept = crud.new_chat("create-keep", "Keeper", initial_message="Nothing to see").session_id
    session = crud.new_chat("create-canary", name, initial_message=f"{text} in the first message").session_id
    crud.accept(session, MessageRequest(request_id="m-canary", text=f"{text} in a later message"))
    with crud.repository.main_writer(session) as writer:  # what a turn writes: a body and an inline checkpoint
        writer.append_body("turn-1", {"text": f"{text} in a turn body"})
        writer.append("turn.note", turn="turn-1", data={"note": f"{text} inline"})
    with crud.repository.control_writer(session) as writer:  # a control line that carries its text inline
        writer.append("note.inline", key="w-1", data={"text": f"{text} inline in control"})
        writer.append(  # what a step was done to, by its name (ADR 0236)
            "interactive.tool",
            key="t-1",
            turn="turn-1",
            data={"tool": "note:write", "status": "completed", "about": f"{text} as a title"},
        )
        writer.append_body("control-1", {"text": f"{text} in a control body"})
    store = ChatStore(Settings(state_dir=tmp_path / "runner"), ChatSettings(), RunnerSettings(), current)
    chat = store.create(ChatContext(kind="text", ref=session), personal_session_id=session)
    with store.locked(chat.id) as held:
        held.messages.append(ChatMessage(role="user", text=f"{text} in the runner chat", at=AT))
        store.save(held)
    notify = NotifyService(settings, NotifySettings(), {"working_hours": "09-18", "timezone": "UTC"}, clock=lambda: AT)
    notify.emit_once(
        NoticeKind.HEINZEL, f"{text} notice", f"{text} body", route=f"/heinzel?chat={session}", command="hz", key="n1"
    )
    archive = notify.store.directory.parent / "notify-recovery" / "20261101T000000000000Z-abcd"
    archive.mkdir(parents=True)
    (archive / "notices.json").write_text(json.dumps([{"route": f"/heinzel?chat={session}", "title": text}]))
    files = ThingJournal(crud, session)
    files.take(f"{text} in a file".encode(), f"{ascii_canary}.txt", "chat")
    crud.listing()  # indexes every store
    indexed_search(crud, HistorySearchRequest(session_id=session, query=ascii_canary))
    crud.retire(session, "retire-canary")
    roots = [tmp_path, settings.state_dir]

    def leaks() -> dict[str, set[bytes]]:
        found: dict[str, set[bytes]] = {}
        for root in roots:
            for path in root.rglob("*"):  # dotfiles, -journal, -wal and -shm files included
                if path.is_file() and not path.is_symlink():
                    content = path.read_bytes()
                    if hits := {form for form in forms if form in content}:
                        found[str(path.relative_to(root))] = hits
        return found

    before = leaks()
    # Positive control: the scan really sees the canary in every kind of store it is meant to cover.
    covered = {
        "main spine": "/session.jsonl",
        "main turn bodies": "/turns/",
        "main index": "main/index.sqlite",
        "control index": "control/index.sqlite",
        "control bodies": "control/hz-",
        "notices": "notify/notices.json",
        "recovery archive": "notify-recovery/",
        "runner chat": "runner/chat/",
        "files": "things/",
    }
    for what, part in covered.items():
        assert any(part in path for path in before), f"the canary was not planted in the {what}"
    assert any(wide_canary.encode() in hits for hits in before.values())

    HeinzelDeletion(crud, ChatRemoval(store), _StoreNotices(notify.store)).delete(session)

    assert leaks() == {}
    assert [item.session_id for item in crud.listing().sessions] == [kept]


def test_a_crash_inside_chat_removal_is_swept_by_the_next_attempt(tmp_path, current, crud, monkeypatch):
    import shutil

    from heinzel.modules.system.runner.chat import _removal as chat_removal

    session = crud.new_chat("create-ru", "Ru").session_id
    store = ChatStore(Settings(state_dir=tmp_path / "runner"), ChatSettings(), RunnerSettings(), current)
    chat = store.create(ChatContext(kind="text", ref=session), personal_session_id=session)
    (store.root / chat.id / "proposals.jsonl").write_text('{"preview": "secret"}\n')
    real = shutil.rmtree

    def crash(*_args, **_kwargs):
        msg = "power cut"
        raise OSError(msg)

    monkeypatch.setattr(chat_removal.shutil, "rmtree", crash)
    with pytest.raises(OSError, match="power cut"):
        ChatRemoval(store).remove_personal(session)
    trash = store.root.parent / "chat-removed"
    # Moved out of the chat root whole, proposals included: no reader finds it, nothing is orphaned.
    assert not (store.root / chat.id).exists()
    assert (trash / chat.id / "proposals.jsonl").is_file()
    assert store.find_personal_chat(session) is None
    monkeypatch.setattr(chat_removal.shutil, "rmtree", real)
    assert ChatRemoval(store).remove_personal(session) == 0
    assert not any(trash.iterdir())


@pytest.mark.real_disk_syncs
@pytest.mark.parametrize("crash_at", ["archive", "receipt"])
def test_a_crash_inside_the_archive_redaction_is_repaired_by_a_retry(settings, monkeypatch, crash_at):
    import hashlib
    import json

    from heinzel.modules.system.notify import NotifyService, NotifySettings
    from heinzel.modules.system.notify import _removal as notify_removal

    notify = NotifyService(settings, NotifySettings(), {"working_hours": "09-18", "timezone": "UTC"}, clock=lambda: AT)
    gone = "hz-01JC0000000000000000000001"
    archive = notify.store.directory.parent / "notify-recovery" / "20261101T000000000000Z-abcd"
    archive.mkdir(parents=True)
    (archive / "notices.json").write_text(json.dumps([{"route": f"/heinzel?chat={gone}", "title": "secret"}]))
    (archive / "receipt.json").write_text(json.dumps({"originals": [{"name": "notices.json", "sha256": "x"}]}))
    real = notify_removal._write_private
    writes: list[str] = []

    def crashing(path, text):
        writes.append(path.name)
        # "archive": die replacing notices.json; "receipt": die binding the receipt after it.
        if (crash_at == "archive" and path.name == "notices.json") or (
            crash_at == "receipt" and path.name == "receipt.json" and "notices.json" in writes
        ):
            msg = "power cut"
            raise OSError(msg)
        real(path, text)

    monkeypatch.setattr(notify_removal, "_write_private", crashing)
    with pytest.raises(OSError, match="power cut"):
        forget_heinzel(notify.store, AT, gone)
    monkeypatch.undo()
    assert json.loads((archive / "receipt.json").read_text()).get("pending_redaction")

    forget_heinzel(notify.store, AT, gone)

    text = (archive / "notices.json").read_text()
    receipt = json.loads((archive / "receipt.json").read_text())
    assert "secret" not in text
    assert "pending_redaction" not in receipt
    assert receipt["originals"][0]["sha256"] == hashlib.sha256(text.encode()).hexdigest()
    assert [entry["notices_removed"] for entry in receipt["redactions"]] == [1]


def test_memory_is_emptied_when_the_record_is_gone_and_can_not_fill_it_again(crud, deletion, monkeypatch):
    session, seen = _retired(crud, "create-me", "Me"), list[bool]()
    folders = [_owner_root(crud) / name / session for name in ("main", "control")]
    assert all(each.is_dir() for each in folders)
    look = Part("its words in memory", lambda _it, _chat: seen.append(any(each.exists() for each in folders)))
    monkeypatch.setattr(_chat_parts, "MEMORY", (look,))

    deletion.delete(session)

    assert seen == [False]


@pytest.mark.parametrize(
    ("raw", "stays"),
    [
        (b'[{"title": "secret", "route": "/heinzel?chat=hz-01JC0000000000000000000001"', False),
        (b'[{"title": "secret", "route": "/heinzel?chat=hz-01JC00', False),
        (b"\xff\xfe", False),
        (b'{"route": "/heinzel?chat=\\u0068z-01JC0000000000000000000001"}', False),
        (b'{"route": "/doctor"}', True),
    ],
    ids=["ends early", "ends in the id", "no text", "id with escapes", "whole, of another"],
)
@pytest.mark.parametrize("where", ["set aside", "archive"])
def test_a_copy_of_the_notices_stays_only_when_it_surely_does_not_name_the_heinzel(settings, raw, stays, where):
    from heinzel.modules.system.notify import NotifyService, NotifySettings

    notify = NotifyService(settings, NotifySettings(), {"working_hours": "09-18", "timezone": "UTC"}, clock=lambda: AT)
    copy = notify.store.path.with_name("notices.json.damaged-20261101")
    if where == "archive":
        copy = notify.store.directory.parent / "notify-recovery" / "20261101T000000000000Z-abcd" / "notices.json"
        raw = raw if raw[:1] != b"{" else b"[" + raw + b"]"
    copy.parent.mkdir(parents=True, exist_ok=True)
    copy.write_bytes(raw)

    forget_heinzel(notify.store, AT, "hz-01JC0000000000000000000001")

    if where == "archive" and b"\\u0068" in raw:  # an archive that can be read loses that notice alone
        assert b"01JC" not in copy.read_bytes()
    else:
        assert copy.exists() is stays


def test_what_it_was_waiting_for_goes_and_that_of_another_stays(crud, chats, notices, make_kernel):
    kernel = make_kernel()
    gone, kept = _retired(crud, "create-la", "La"), _retired(crud, "create-lb", "Lb")
    folder = kernel.settings.state_dir / "own-looks"
    folder.mkdir(parents=True)
    for name in (f"{gone}.json", f"{gone}.new", f"{kept}.json"):  # ".new": hz ended while it wrote
        (folder / name).write_text("{}")

    with kernel.resolve(CurrentUser).local("cli"):
        HeinzelDeletion(crud, chats, notices, kernel).delete(gone)

    assert [each.name for each in folder.iterdir()] == [f"{kept}.json"]


def test_doctor_names_every_unfinished_deletion_and_its_fix(crud, chats, notices, monkeypatch):
    crashed = _retired(crud, "create-db", "Db")
    crud.repository.mark_deleting(crashed)
    finished = _retired(crud, "create-dc", "Dc")
    HeinzelDeletion(crud, chats, notices).delete(finished)

    checks = {check.name: check for check in HeinzelDeletion(crud, chats, notices).health()}

    assert set(checks) == {f"heinzel deletion {crashed}"}
    check = checks[f"heinzel deletion {crashed}"]
    assert check.status == "degraded"
    assert "finishes it by itself" in check.fix
    assert "Db" not in check.detail.replace(crashed, "")  # an id at most, never the name
    module = {item.name: item for item in HeinzelDeletion(crud, None, notices).health()}
    assert "Turn on system.runner" in module[f"heinzel deletion {crashed}"].fix

    def unowned():
        msg = "no authenticated owner"
        raise HeinzelError(msg)

    monkeypatch.setattr(crud.repository, "pending_deletions", unowned)
    assert HeinzelDeletion(crud, chats, notices).health() == []


def test_the_built_in_modules_provide_both_removals(make_kernel):
    kernel = make_kernel(builtins=True)
    assert kernel.provides(PersonalChatRemoval)
    assert kernel.provides(HeinzelNoticeRemoval)
