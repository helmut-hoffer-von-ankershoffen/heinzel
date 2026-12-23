"""A saved list that can't be read is never "empty": the change is refused and the file stays as it is.

One read fails once with "too many open files" (a real limit of a background service); the file on disk is whole.
After the refused change the file must still hold what it held, and the same change must work at the next try. A
file that is read but does not fit is kept beside the new one, once, with its date.
"""

import contextlib
import errno
import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.modules.ai import _usage as usage
from heinzel.modules.heinzel._input_cursor import InputCursors, Row
from heinzel.modules.org._selection import CalendarChoice
from heinzel.modules.system.client._access import DeviceAccess
from heinzel.modules.system.client._mcp_tokens import McpTokens
from heinzel.modules.system.notify._store import Store
from heinzel.modules.system.skill._export import Exporter
from heinzel.modules.system.write import _service as write
from heinzel.services.core._durable_state import StateUnreadableError, load
from heinzel.services.session._self_chat_ledger import SelfChatLedger

pytestmark = pytest.mark.unit

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


@dataclass
class Case:
    path: Path
    count: Callable[[], int]
    change: Callable[[], object]


def _arm(monkeypatch: pytest.MonkeyPatch, path: Path) -> None:
    """The next read of `path` (read_text or read_bytes) fails with EMFILE, once."""
    real = {name: getattr(Path, name) for name in ("read_text", "read_bytes")}
    armed = [path]

    def patched(name: str) -> Callable[..., object]:
        def read(self: Path, *args: object, **kwargs: object) -> object:
            if armed and armed[0] == self:
                armed.clear()
                raise OSError(errno.EMFILE, "Too many open files", str(self))
            return real[name](self, *args, **kwargs)

        return read

    for name in real:
        monkeypatch.setattr(Path, name, patched(name))


def _json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def _ledger(tmp_path: Path) -> Case:
    ledger = SelfChatLedger(tmp_path, "push", ("devices", "removed"))
    with ledger.locked() as state:
        state["devices"].update({"a": "1", "b": "2", "c": "3"})
        state["removed"]["x"] = "1"

    def change() -> None:
        with ledger.locked() as state:
            state["devices"]["d"] = "4"

    return Case(ledger.path, lambda: len(_json(ledger.path)["devices"]) + len(_json(ledger.path)["removed"]), change)


def _tokens(tmp_path: Path) -> Case:
    tokens = McpTokens(tmp_path)
    for actor in ("one", "two", "three"):
        tokens.create(actor, "read")
    return Case(tokens.path, lambda: len(_json(tokens.path)), lambda: tokens.create("four", "read"))


def _calendars(tmp_path: Path) -> Case:
    choice = CalendarChoice(SimpleNamespace(settings=SimpleNamespace(state_dir=tmp_path)))
    choice.choose("google", ["a", "b"])
    choice.choose("exchange", ["c", "d", "e"])
    return Case(
        choice._path,
        lambda: sum(len(v) for v in _json(choice._path)["adapters"].values()),
        lambda: choice.choose("google", ["a"]),
    )


def _plugins(tmp_path: Path) -> Case:
    log = write.WriteLog(SimpleNamespace(settings=SimpleNamespace(state_dir=tmp_path), lets=lambda _k: []))
    operation = SimpleNamespace(name="post", agents="direct", read_only=False, summary="Post")
    log._asking = lambda: [(f"heinzel-{n}", n, operation) for n in ("alpha", "beta", "gamma")]  # type: ignore[method-assign]
    log.plugin_writes = lambda: None  # type: ignore[method-assign, assignment]
    for name in ("alpha", "beta"):
        log.allow(name, revoke=False)
    return Case(log._allowed, lambda: len(_json(log._allowed)), lambda: log.allow("gamma", revoke=False))


def _notices(tmp_path: Path) -> Case:
    from heinzel import Notice, NoticeKind

    store = Store(tmp_path / "notify")

    def note(i: int) -> Notice:
        return Notice(
            id=f"id{i}",
            key=f"k{i}",
            kind=NoticeKind.HEINZEL,
            title=f"t{i}",
            body="",
            route="/",
            command="hz",
            at=NOW,
            due=NOW,
            popup=True,
        )

    store.change(NOW, lambda notices: notices.extend(note(i) for i in range(30)))
    return Case(store.path, lambda: len(_json(store.path)), lambda: store.change(NOW, lambda ns: ns.append(note(99))))


def _cursors(tmp_path: Path) -> Case:
    cursors = InputCursors(tmp_path / "heinzel")
    start = datetime(2026, 12, 1, tzinfo=UTC)
    cursors.look("me:triage", "issues", [Row("A-1", start, "open")], NOW)
    cursors.look("me:triage", "issues", [Row(f"A-{i}", start + timedelta(hours=i), "open") for i in range(1, 6)], NOW)
    return Case(
        cursors._path,
        lambda: len(_json(cursors._path)["me:triage"]["issues"]["pending"]),
        lambda: cursors.look("me:triage", "issues", [Row("A-9", start + timedelta(hours=9), "open")], NOW),
    )


def _skills(tmp_path: Path) -> Case:
    folder = tmp_path / "skills"
    exporter = Exporter([folder], tmp_path)
    exporter._save({str(folder): {"one": "f1", "two": "f2"}})
    return Case(
        exporter._manifest_path,
        lambda: sum(len(v) for v in _json(exporter._manifest_path).values()),
        lambda: exporter.remove({"other"}),
    )


def _cost(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Case:
    monkeypatch.setattr(usage, "LIMIT", 20_000)
    ledger = usage.UsageLedger(SimpleNamespace(state_dir=tmp_path), usage.Config.empty())

    def entry() -> usage.UsageEntry:
        return usage.UsageEntry(at=datetime.now(UTC), access="api", model="m", cause="chat", cost_usd=0.01)

    while not ledger.path.exists() or ledger.path.stat().st_size < usage.LIMIT - 250:
        ledger.record(entry())

    def change() -> None:
        while ledger.path.stat().st_size <= usage.LIMIT:  # up to the first cut, which reads the file
            ledger.record(entry())

    return Case(ledger.path, lambda: len(ledger.path.read_text(encoding="utf-8").splitlines()), change)


CASES = {
    "push devices": _ledger,
    "mcp tokens": _tokens,
    "calendars": _calendars,
    "plugin writes": _plugins,
    "notices": _notices,
    "input cursors": _cursors,
    "skill exports": _skills,
    "ai cost": _cost,
}


def _make(name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Case:
    build = CASES[name]
    return build(tmp_path, monkeypatch) if name == "ai cost" else build(tmp_path)  # type: ignore[call-arg]


@pytest.mark.parametrize("name", CASES)
def test_one_failed_read_leaves_the_list_as_it_was(name: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    case = _make(name, tmp_path, monkeypatch)
    before = case.count()
    _arm(monkeypatch, case.path)
    with contextlib.suppress(HeinzelError, OSError):  # refused with a plain message is the point
        case.change()
    assert case.count() >= before, f"{name}: {before} -> {case.count()}"


def test_a_damaged_file_is_kept_beside_the_new_one_once_with_its_date(tmp_path: Path):
    tokens = McpTokens(tmp_path)
    tokens.create("one", "read")
    half = tokens.path.read_bytes()[:40]
    tokens.path.write_bytes(half)
    tokens.create("two", "read")
    copies = sorted(tmp_path.glob("mcp-tokens.json.damaged-*"))
    assert [c.read_bytes() for c in copies] == [half]
    assert copies[0].name.rsplit("-", 1)[1] == datetime.now(UTC).strftime("%Y%m%d")
    tokens.create("three", "read")  # whole again: nothing more is copied
    assert len(list(tmp_path.glob("mcp-tokens.json.damaged-*"))) == 1
    assert len(_json(tokens.path)) == 2


def test_removing_a_device_never_costs_anybody_elses_tokens(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Its tokens go; the others and an entry of a newer hz stay, also when the list can't be read right then."""
    tokens = McpTokens(tmp_path)
    tokens.create("phone", "read", made_on="device:1")
    tokens.create("mac", "write", made_on="cli")
    newer = {"id": "x", "scope": "admin"}
    tokens.path.write_text(json.dumps([*_json(tokens.path), newer]), encoding="utf-8")
    whole = tokens.path.read_bytes()
    seen = tokens.tokens()
    monkeypatch.setattr(McpTokens, "tokens", lambda _self: seen)  # the look before the change succeeds
    _arm(monkeypatch, tokens.path)
    tokens.revoke_all_of({"1"})
    assert tokens.path.read_bytes() == whole
    tokens.revoke_all_of({"1"})
    assert [row.get("actor") or row for row in _json(tokens.path)] == ["mac", newer]


def test_a_device_that_went_unused_stays_known_while_its_tokens_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """The look said "no tokens there": hz forgot the device, which ended the tokens it promised to keep."""
    tokens = McpTokens(tmp_path)
    tokens.create("phone", "read", made_on="device:1")
    tokens.create("mac", "write", made_on="cli")
    newer = {"id": "x", "scope": "admin"}
    tokens.path.write_text(json.dumps([*_json(tokens.path), newer]), encoding="utf-8")
    whole = tokens.path.read_bytes()
    forgotten: list[set[str]] = []
    devices = SimpleNamespace(unused=lambda: [SimpleNamespace(id="1")], forget=forgotten.append)
    access = DeviceAccess(devices, tokens)  # type: ignore[arg-type]
    _arm(monkeypatch, tokens.path)
    with pytest.raises(StateUnreadableError):
        access.let_unused_go(lambda _due: None)
    assert (tokens.path.read_bytes(), forgotten) == (whole, [])
    _, kept = access.let_unused_go(lambda _due: None)
    assert (kept, forgotten) == (["phone (read)"], [{"1"}])
    assert [row.get("made_on", row) for row in _json(tokens.path)] == [None, "cli", newer]


def test_a_list_nested_too_deeply_is_damaged_like_any_other(tmp_path: Path):
    path = tmp_path / "list.json"
    path.write_text("[" * 100_000, encoding="utf-8")
    assert load(path, "The list", json.loads, list) == []
    assert len(list(tmp_path.glob("list.json.damaged-*"))) == 1


def test_a_ledger_that_does_not_fit_is_kept_not_lost(tmp_path: Path):
    ledger = SelfChatLedger(tmp_path, "push", ("devices",))
    ledger.path.write_text('{"devices": [1, 2', encoding="utf-8")
    with ledger.locked() as state:
        state["devices"]["a"] = "1"
    assert next(tmp_path.glob("push.json.damaged-*")).read_text(encoding="utf-8") == '{"devices": [1, 2'
    assert _json(ledger.path) == {"devices": {"a": "1"}}


def test_a_refused_change_says_so_plainly_and_a_pure_read_still_works(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    ledger = SelfChatLedger(tmp_path, "push", ("devices",))
    with ledger.locked() as state:
        state["devices"]["a"] = "1"
    _arm(monkeypatch, ledger.path)
    with ledger.locked() as state:  # a read sees nothing and writes nothing
        assert state["devices"] == {}
    _arm(monkeypatch, ledger.path)
    refusal = r"can't be read now \(no free file handles\); nothing was changed"
    with pytest.raises(HeinzelError, match=refusal), ledger.locked() as state:
        state["devices"]["b"] = "2"
    assert _json(ledger.path) == {"devices": {"a": "1"}}


def test_a_background_job_does_not_crash_on_a_refusal_and_says_it_once(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
):
    from heinzel import JobInactive
    from heinzel.modules.heinzel._input_wake import unless_refused
    from heinzel.services.core._durable_state import StateUnreadableError, reset_refusals

    reset_refusals()
    cursors = InputCursors(tmp_path)

    def wake() -> object:
        message = "The input cursors can't be read now"
        raise StateUnreadableError(message)

    job = unless_refused(cursors, wake)  # type: ignore[arg-type]
    with caplog.at_level("WARNING"):
        assert isinstance(job(), JobInactive)
        assert isinstance(job(), JobInactive)
    assert len([r for r in caplog.records if r.getMessage() == "state.read.refused"]) == 1


def test_the_daemon_keeps_the_resume_requests_when_it_cannot_read_them(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from heinzel.modules.system.daemon._resident import RESUME_REQUESTS, ResidentService

    service = ResidentService.__new__(ResidentService)
    service.state_dir = tmp_path
    (tmp_path / RESUME_REQUESTS).write_text('["job-a"]\n', encoding="utf-8")
    resumed: list[str] = []
    scheduler = SimpleNamespace(resume=resumed.append)
    _arm(monkeypatch, tmp_path / RESUME_REQUESTS)
    service._consume_resume_requests(scheduler)  # type: ignore[arg-type]
    assert resumed == []
    assert (tmp_path / RESUME_REQUESTS).exists()
    service._consume_resume_requests(scheduler)  # type: ignore[arg-type]
    assert resumed == ["job-a"]
    assert not (tmp_path / RESUME_REQUESTS).exists()
