"""What is easily left of a Heinzel that is deleted for good: other addresses, half-written files, damaged chats.

The deletion itself is in session_delete_test.py (ADR 0148).
"""

import ast
import contextlib
import json
import os
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

import pytest

import heinzel
from heinzel import CurrentUser, HeinzelError, JobLet, Notice, NoticeKind, Settings
from heinzel.modules.heinzel._heinzel_delete import HeinzelDeletion
from heinzel.modules.system.notify import NotifyService, NotifySettings
from heinzel.modules.system.notify._removal import forget_heinzel
from heinzel.modules.system.runner import RunnerSettings
from heinzel.modules.system.runner.chat import ChatSettings, _removal
from heinzel.modules.system.runner.chat._models import ChatContext
from heinzel.modules.system.runner.chat._removal import ChatRemoval
from heinzel.modules.system.runner.chat._store import ChatStore
from heinzel.services.session._chat_services import PersonalChatRemoval

pytestmark = pytest.mark.unit

AT: Final = datetime(2026, 11, 13, 9, tzinfo=UTC)
GONE: Final = "hz-01JC0000000000000000000001"
KEPT: Final = "hz-01JC0000000000000000000002"
SOURCE: Final = Path(heinzel.__file__).parent


def _filled(node: ast.expr, session: str) -> str | None:
    """The address this expression makes when every name in it that is a session is this one; None when it has none."""
    match node:
        case ast.Constant(value=str(text)):
            return text
        case ast.JoinedStr(values=parts):
            return "".join(filter(None, (_filled(each, session) for each in parts)))
        case ast.BinOp(left=left, right=right):
            return "".join(filter(None, (_filled(left, session), _filled(right, session))))
        case ast.FormattedValue(value=value):
            return _filled(value, session)
        case _:
            return session if "session" in ast.unparse(node) else "something"


def _addresses(session: str) -> dict[str, str]:
    """Each address that is put together where hz gives one to a notice, by its place in the source."""
    found = dict[str, str]()
    for path in sorted((SOURCE / "modules/heinzel").rglob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if (
                isinstance(node, ast.keyword)
                and node.arg == "route"
                and isinstance(node.value, ast.JoinedStr | ast.BinOp)
            ):
                found[f"{path.name}:{node.value.lineno}"] = _filled(node.value, session) or ""
    return found


def _notice(number: int, **values: str) -> Notice:
    fields = {"route": "/", "command": "hz", "key": f"k{number}"} | values
    return Notice.model_validate(
        {
            "id": f"{number:04}",
            "kind": NoticeKind.HEINZEL,
            "title": "T",
            "body": "B",
            "at": AT,
            "due": AT,
            "popup": False,
        }
        | fields
    )


@pytest.fixture
def notify(settings):
    return NotifyService(settings, NotifySettings(), {"working_hours": "09-18", "timezone": "UTC"}, clock=lambda: AT)


def _archive(notify, notices) -> Path:
    archived = notify.store.directory.parent / "notify-recovery" / "20261101T000000000000Z-abcd" / "notices.json"
    archived.parent.mkdir(parents=True)
    archived.write_text(json.dumps([each.model_dump(mode="json") for each in notices]))
    return archived


def test_a_notice_goes_whatever_address_hz_gave_it(notify):
    ours, others = _addresses(GONE), _addresses(KEPT)
    assert {each.replace(GONE, "") for each in ours.values()} >= {"/heinzel?chat=", "/heinzel/"}
    assert not [place for place, each in ours.items() if GONE not in each], "these addresses don't say whose they are"
    mine = [_notice(at, route=each) for at, each in enumerate(ours.values())]
    foreign = [_notice(at + 100, route=each) for at, each in enumerate(others.values())]
    notify.store.change(AT, lambda notices: notices.extend([*mine, *foreign]))
    archived = _archive(notify, [*mine, *foreign])

    assert forget_heinzel(notify.store, AT, GONE) == 2 * len(mine)

    for path in (notify.store.path, archived):
        text = path.read_text()
        assert GONE not in text
        assert text.count('"route"') == len(foreign)


@pytest.mark.parametrize("field", ["command", "key"])
def test_a_notice_goes_that_names_it_only_beside_its_address(notify, field):
    notify.store.change(AT, lambda notices: notices.append(_notice(1, **{field: f"x:{GONE}"})))

    assert forget_heinzel(notify.store, AT, GONE) == 1


def test_a_list_hz_was_writing_when_it_ended_goes(notify):
    notify.store.change(AT, lambda notices: notices.append(_notice(1)))
    archived = _archive(notify, [])
    halves = [each.with_name(".notices.json.4242.deadbeef") for each in (notify.store.path, archived)]
    for each in halves:
        each.write_text(f'[{{"route": "/heinzel?chat={GONE}')

    forget_heinzel(notify.store, AT, GONE)

    assert not any(each.exists() for each in halves)
    assert notify.store.path.exists()


@pytest.fixture
def store(tmp_path):
    current = CurrentUser(tmp_path / "state" / "identity")
    with current.local("cli"):
        yield ChatStore(Settings(state_dir=tmp_path / "runner"), ChatSettings(), RunnerSettings(), current)


def _chat(store: ChatStore, name: str, content: str | None) -> Path:
    folder = store.root / name
    folder.mkdir(mode=0o700, parents=True)
    if content is not None:
        (folder / "session.json").write_text(content)
    (folder / "history.json").write_text("the blue door")
    return folder


def _bytes(folder: Path) -> dict[str, bytes]:
    return {each.name: each.read_bytes() for each in folder.iterdir()}


SET_ASIDE: Final = ".0123456789abcdef.damaged-20261101"
IN_USE: Final = "0123456789abcdef"
HIS_WORDS: Final = f'"messages": [{{"text": "ask {GONE} about it, \\"personal_session_id\\": \\"{GONE}\\"'


@pytest.mark.parametrize("name", [SET_ASIDE, IN_USE])
@pytest.mark.parametrize(
    "content",
    [
        f'{{"title": "x", "personal_session_id": "{GONE}", "messages": [',
        f'{{"personal_session_id": "{GONE}"}}',
        f'{{"context": {{"kind": "text", "ref": "{GONE}"}}, "personal_session_id": null, "messages": [',
    ],
    ids=["ends later", "whole, but no chat", "an old one"],
)
def test_a_damaged_chat_that_says_it_is_its_goes(store, name, content):
    folder = _chat(store, name, content)

    assert ChatRemoval(store).remove_personal(GONE) == 1
    assert not folder.exists()
    assert not any((store.root.parent / "chat-removed").glob("*"))


@pytest.mark.parametrize("name", [SET_ASIDE, IN_USE])
@pytest.mark.parametrize(
    "content",
    [
        f'{{"personal_session_id": "{KEPT}", {HIS_WORDS}',
        f'{{"personal_session_id": "{KEPT}"}}',
        f'{{"context": {{"ref": "{KEPT}"}}, "personal_session_id": null, {HIS_WORDS}',
    ],
    ids=["ends later and speaks of it", "whole, but no chat", "an old one"],
)
def test_a_damaged_chat_of_another_stays_byte_for_byte_and_is_not_offered(store, name, content):
    folder = _chat(store, name, content)
    before, removal = _bytes(folder), ChatRemoval(store)

    assert removal.remove_personal(GONE) == 0
    assert removal.damaged() == []
    with pytest.raises(HeinzelError, match="Nothing was deleted"):
        removal.remove_damaged(name)
    assert _bytes(folder) == before


@pytest.mark.parametrize("name", [SET_ASIDE, IN_USE])
@pytest.mark.parametrize(
    "content",
    [
        "not json",
        "",
        '{"id": "aaaa", "title": "x',
        f'{{"title": "{GONE}',
        f'{{"title": {{"personal_session_id": "{GONE}"}}, "messages": [',
        f'{{"title": "\\"personal_session_id\\": \\"{GONE}\\"", "messages": [',
        f'{{"personal_session_id": "{GONE}", "personal_session_id": "{KEPT}", "messages": [',
        f'{{"personal_session_id": "{GONE[:-1]}\ufffd", "messages": [',
        '{"personal_session_id": null, "messages": [',
    ],
)
def test_a_damaged_chat_nobody_can_tell_stays_until_the_press_and_keeps_nothing_else(store, name, content):
    folder = _chat(store, name, content)
    before, removal = _bytes(folder), ChatRemoval(store)
    bound = store.create(ChatContext(kind="text", ref=GONE))

    assert removal.remove_personal(GONE) == 1
    assert not (store.root / bound.id).exists()
    [damaged] = removal.damaged()
    assert (damaged.name, damaged.folder) == (name, str(folder))
    assert _bytes(folder) == before

    removal.remove_damaged(name)
    assert not folder.exists()
    assert removal.damaged() == []


def test_a_press_takes_only_the_damaged_chat_it_named(store):
    named, other = _chat(store, SET_ASIDE, ""), _chat(store, "fedcba9876543210", "")
    good = store.create(None)

    for wrong in ("../chat", ".", good.id, "0000000000000000"):
        with pytest.raises(HeinzelError, match="Nothing was deleted"):
            ChatRemoval(store).remove_damaged(wrong)
    ChatRemoval(store).remove_damaged(named.name)

    assert not named.exists()
    assert other.is_dir()
    assert (store.root / good.id).is_dir()


def test_of_two_heinzels_with_damaged_chats_one_deletion_takes_exactly_its_own(store):
    mine = _chat(store, "aaaaaaaaaaaaaaaa", f'{{"personal_session_id": "{GONE}", "messages": [')
    others = [
        _chat(store, "bbbbbbbbbbbbbbbb", f'{{"personal_session_id": "{KEPT}", "messages": ['),
        _chat(store, "cccccccccccccccc", '{"id": "cc'),
    ]
    before = [_bytes(each) for each in others]

    assert ChatRemoval(store).remove_personal(GONE) == 1

    assert not mine.exists()
    assert [_bytes(each) for each in others] == before
    assert [each.name for each in ChatRemoval(store).damaged()] == ["cccccccccccccccc"]


@pytest.mark.parametrize("press", [False, True], ids=["the deletion", "the press"])
def test_a_chat_repaired_just_before_it_goes_is_judged_anew(store, monkeypatch, press):
    content = "" if press else f'{{"personal_session_id": "{GONE}", "messages": ['
    folder, held = _chat(store, IN_USE, content), store.held

    @contextlib.contextmanager
    def repaired_meanwhile(path):
        (path / "session.json").write_text(f'{{"personal_session_id": "{KEPT}"}}')
        with held(path) as holding:
            yield holding

    monkeypatch.setattr(store, "held", repaired_meanwhile)
    if press:
        with pytest.raises(HeinzelError, match="can be read by now"):
            ChatRemoval(store).remove_damaged(IN_USE)
    else:
        assert ChatRemoval(store).remove_personal(GONE) == 0
    assert folder.is_dir()


def test_a_chat_set_aside_without_its_record_is_one_nobody_can_tell(store):
    _chat(store, SET_ASIDE, None)
    assert [each.name for each in ChatRemoval(store).damaged()] == [SET_ASIDE]


def test_a_chat_hz_was_making_when_it_ended_goes_with_its_heinzel(store):
    mine, new = _chat(store, IN_USE, None), _chat(store, "fedcba9876543210", None)
    (mine / ".session.json.00.tmp").write_text(f'{{"personal_session_id": "{GONE}"')

    assert ChatRemoval(store).remove_personal(GONE) == 1
    assert not mine.exists()
    assert new.is_dir()  # perhaps it is being made right now
    assert ChatRemoval(store).damaged() == []


@pytest.mark.parametrize("left", [".session.json.00.tmp", "history.json"])
def test_a_chat_without_a_record_is_named_once_it_is_not_being_made(store, left):
    folder = store.root / IN_USE
    folder.mkdir(mode=0o700, parents=True)
    (folder / left).write_text('{"title": "the blue door')
    assert ChatRemoval(store).damaged() == []

    os.utime(folder / left, (0, 0))

    assert [each.name for each in ChatRemoval(store).damaged()] == [IN_USE]
    (folder / left).write_text("")
    os.utime(folder / left, (0, 0))
    assert ChatRemoval(store).damaged() == []  # nothing is in it


@pytest.mark.parametrize(
    ("other", "goes"),
    [
        (f'{{"personal_session_id": "{GONE}", "personal_session_id": "{KEPT}", ', False),
        (f'{{"personal_session_id": "{KEPT}", ', False),
        ('{"title": "x', True),
    ],
    ids=["contradicts itself", "names another", "says nothing"],
)
def test_of_two_half_written_records_only_one_that_says_nothing_is_left_out(store, other, goes):
    folder = _chat(store, IN_USE, None)
    (folder / ".session.json.00.tmp").write_text(f'{{"personal_session_id": "{GONE}", ')
    (folder / ".session.json.11.tmp").write_text(other)

    assert ChatRemoval(store).remove_personal(GONE) == int(goes)

    assert folder.exists() is not goes
    assert [each.name for each in ChatRemoval(store).damaged()] == ([] if goes else [IN_USE])


def test_a_removal_of_chats_that_leaves_nothing_need_not_say_how_it_sweeps():
    PersonalChatRemoval().sweep()


def test_a_chat_that_goes_while_hz_looks_does_not_fail_the_look(store, monkeypatch):
    _chat(store, IN_USE, "")
    kept = _chat(store, SET_ASIDE, "")
    changed = _removal._changed

    def gone(folder):
        if folder.name == IN_USE:
            shutil.rmtree(folder)
        return changed(folder)

    monkeypatch.setattr(_removal, "_changed", gone)

    assert [each.name for each in ChatRemoval(store).damaged()] == [kept.name]


def test_a_press_that_hz_did_not_end_is_ended_by_the_job(make_kernel, monkeypatch):
    kernel = make_kernel(builtins=True)
    with kernel.resolve(CurrentUser).local("cli"):
        store = kernel.resolve(ChatStore)
        _chat(store, IN_USE, "")
        trash, sweep = store.root.parent / "chat-removed", _removal._sweep
        with monkeypatch.context() as broken:
            broken.setattr(_removal, "_sweep", lambda folder: _end() if folder.is_dir() else None)
            with pytest.raises(OSError, match="power cut"):
                ChatRemoval(store).remove_damaged(IN_USE)
        assert [each.name for each in trash.iterdir()] == [IN_USE]
        assert _removal._sweep is sweep
        [job] = [let for _, let in kernel.lets(JobLet) if let.name == "deletions-finish"]

        job.func(kernel.resolve(HeinzelDeletion))

        assert not any(trash.iterdir())


def _end() -> None:
    msg = "power cut"
    raise OSError(msg)
