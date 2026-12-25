"""A company playbook's recommended bindings are set at install, a person's binding always wins, and undo works."""

import json
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from heinzel import Check, ConfigEditor, CurrentUser, HeinzelError, Login, Module, Progress, Status
from heinzel.kernel import CAPABILITIES, CapabilityView, Config, Kernel, ModuleRecord, Origin
from heinzel.modules.system.plugin._setup import STATE_FILE, SetupService
from heinzel.services.core import _health_runs
from heinzel.services.core._looks import Looks
from heinzel.testing import scaled

pytestmark = pytest.mark.unit


class Editor(ConfigEditor):
    """Writes into a dict instead of a file, so a test sees exactly what setup wrote and unset."""

    def __init__(self) -> None:
        self.written: dict[str, object] = {}
        self.unset_keys: list[str] = []
        self.refuse: set[str] = set()

    def write(self, key, value, scope="user"):
        if key in self.refuse:
            msg = f"{key} refused"
            raise HeinzelError(msg)
        self.written[key] = value
        return Path("/config.toml")

    def unset(self, key, scope="user"):
        self.unset_keys.append(key)
        self.written.pop(key, None)
        return Path("/config.toml")


class Steps(Progress):
    def __init__(self) -> None:
        self.events: list[tuple[str, str]] = []
        self.details: list[tuple[str, str, str | None]] = []

    def emitter(self):
        def emit(kind, data):
            if kind == "phase":
                self.events.append((data["id"], data["state"]))
                self.details.append((data["id"], data["state"], data.get("detail")))

        return emit


class Adapter:
    """Registers as an adapter; never called here."""


def connector(name, *capabilities, checks=()):
    module = Module(name, f"The {name} connector.")
    for capability in capabilities:
        methods = {method: lambda *_a, **_k: None for method in CAPABILITIES[capability].methods}
        module.provides(capability, modes={"read"}, name=name)(type(f"{name}_{capability}", (Adapter,), methods))

    @module.health
    def health() -> list[Check]:
        """Its checks."""
        return list(checks) or [Check(name="cli", status=Status.UP, detail="fine")]

    return module


def company(name="acme", defaults=None, *, layer=False, **extra):
    module = Module(name, "A made-up company.")
    if layer:
        module.layer()
    module.playbook(
        "How the company reaches its tools.",
        defaults=defaults
        or {
            "capabilities.tracker": "jira",
            "capabilities.documents": "drive",
            "capabilities.mail": "drive",
            "capabilities.meetings": "zoomy",
        },
        setup=False,
        **extra,
    )
    return module


SIGNED_OUT = Check(
    name="cli",
    status=Status.DEGRADED,
    detail="not signed in",
    fix="jira login",
    login=Login(signed_in=False, command="jira login"),
)


def world(make_kernel, bindings=None, version=None, **modules):
    modules = {
        "acme": company(),
        "jira": connector("jira", "tracker", checks=[SIGNED_OUT]),
        "gh": connector("gh", "tracker", "code-host"),
        "drive": connector("drive", "documents", "mail"),
        **modules,
    }
    config = Config(files=(), data={"capabilities": bindings or {}})
    kernel = make_kernel(config=config, **modules)
    if version is not None:  # the same plugins, updated: every module comes from another version of the plugin
        origin = Origin(distribution="heinzel-test", version=version, builtin=False)
        records = [ModuleRecord(qualname=r.qualname, module=r.module, origin=origin) for r in kernel.modules]
        kernel = Kernel(kernel.settings, records, config=config)
    steps = Steps()
    kernel.bind(Progress, steps)
    editor = Editor()
    service = SetupService(kernel, kernel.resolve(CapabilityView), editor)
    return service, editor, steps


def states(result):
    return {b.capability: (b.state, b.adapter, b.reason) for b in result.bindings}


def test_installed_connectors_are_bound_as_recommended_and_a_missing_one_is_skipped(make_kernel):
    service, editor, _ = world(make_kernel)
    result = service.bind(plugins=["heinzel-test"], operation_id="op-1")
    assert states(result) == {
        "tracker": ("written", "jira", ""),
        "documents": ("written", "drive", ""),
        "mail": ("written", "drive", ""),
        "meetings": ("skipped", "zoomy", "not installed"),
    }
    assert editor.written == {
        "capabilities.tracker": "jira",
        "capabilities.documents": "drive",
        "capabilities.mail": "drive",
    }
    assert result.message == "Set 3 connector bindings; skipped 1."
    assert service.set_by() == dict.fromkeys(editor.written, "acme")


def test_a_binding_the_person_set_always_wins(make_kernel):
    service, editor, _ = world(make_kernel, bindings={"tracker": "gh", "mail": "none"})
    result = service.bind(module="acme")
    assert states(result)["tracker"] == ("kept", "jira", "yours: gh")
    assert states(result)["mail"] == ("kept", "drive", "yours: none")
    assert "capabilities.tracker" not in editor.written
    assert "capabilities.mail" not in editor.written
    assert editor.written == {"capabilities.documents": "drive"}


def test_a_binding_already_set_as_recommended_is_kept_without_writing(make_kernel):
    service, editor, _ = world(make_kernel, bindings={"tracker": "jira"})
    assert states(service.bind(module="acme"))["tracker"] == ("kept", "jira", "already set")
    assert "capabilities.tracker" not in editor.written


def test_the_sole_adapter_is_still_written_so_a_second_one_later_does_not_unbind_it(make_kernel):
    service, editor, _ = world(make_kernel, acme=company(defaults={"capabilities.code_host": "gh"}))
    assert states(service.bind(module="acme"))["code-host"] == ("written", "gh", "")
    assert editor.written == {"capabilities.code_host": "gh"}


def test_two_playbooks_that_disagree_bind_nothing(make_kernel):
    other = company("globex", defaults={"capabilities.tracker": "gh"})
    service, editor, _ = world(make_kernel, globex=other)
    result = service.bind()
    tracker = states(result)["tracker"]
    assert tracker[:2] == ("conflict", None)
    assert "acme recommends jira" in tracker[2]
    assert "globex recommends gh" in tracker[2]
    assert "capabilities.tracker" not in editor.written


def test_a_dry_run_or_a_decline_writes_nothing(make_kernel):
    service, editor, _ = world(make_kernel)
    assert states(service.bind(module="acme", dry_run=True))["tracker"][0] == "written"
    assert service.bind(module="acme", dry_run=True).message.startswith("Would set 3")
    assert {s for s, _, _ in states(service.bind(module="acme", decline=True)).values()} == {"skipped"}
    assert editor.written == {}


def test_once_considers_each_playbook_once_per_version_and_a_decline_counts(make_kernel):
    service, editor, _ = world(make_kernel)
    service.bind(decline=True)
    assert service.bind(once=True).bindings == []
    assert editor.written == {}
    fresh, editor, _ = world(make_kernel)
    (Path(fresh._path)).unlink()
    assert len(fresh.bind(once=True).bindings) == 4
    assert fresh.bind(once=True).bindings == []


def test_a_refused_write_is_skipped_and_the_others_go_on(make_kernel):
    service, editor, _ = world(make_kernel)
    editor.refuse.add("capabilities.tracker")
    result = states(service.bind(module="acme"))
    assert result["tracker"][0] == "skipped"
    assert result["tracker"][2].startswith("not saved")
    assert result["documents"][0] == "written"


def test_undo_removes_what_setup_wrote_and_keeps_what_the_person_changed_since(make_kernel, tmp_path):
    service, _, _ = world(make_kernel)
    service.bind(module="acme", operation_id="op-1")
    recorded = json.loads(service._path.read_text())
    assert recorded["written"]["capabilities.tracker"]["operation_id"] == "op-1"
    # A later process sees the configuration setup wrote, except mail, which the person changed to gh.
    later, later_editor, _ = world(
        make_kernel, bindings={"tracker": "jira", "documents": "drive", "mail": "gh"}, gh=connector("gh", "mail")
    )
    result = later.unbind("acme")
    assert {b.capability: b.state for b in result.bindings} == {
        "tracker": "removed",
        "documents": "removed",
        "mail": "kept",
    }
    assert sorted(later_editor.unset_keys) == ["capabilities.documents", "capabilities.tracker"]
    assert later.set_by() == {}
    assert result.message == "Removed 2 bindings acme set."


def test_each_binding_logs_a_start_and_an_outcome_also_for_a_conflict(make_kernel, caplog):
    other = company("globex", defaults={"capabilities.documents": "gh"})
    service, _, _ = world(make_kernel, globex=other)
    with caplog.at_level(logging.INFO, logger="heinzel.plugin"):
        service.bind()
    events = [r for r in caplog.records if getattr(r, "event", "") == "plugin.bind.binding"]
    ends = {r.capability: r for r in events if r.phase == "end"}
    assert len([r for r in events if r.phase == "start"]) == len(ends) == 4
    assert ends["tracker"].outcome == "ok"
    assert ends["tracker"].state == "written"
    assert ends["tracker"].plugin == "acme"
    assert isinstance(ends["tracker"].duration_ms, int)
    assert ends["documents"].state == "conflict"
    assert ends["documents"].outcome == "skipped"
    run = [r for r in caplog.records if getattr(r, "event", "") == "plugin.bind.run" and r.phase == "end"]
    assert run[0].written == ["tracker", "mail"]
    assert run[0].conflicts == ["documents"]


def test_an_unreadable_state_file_starts_over(make_kernel):
    service, _, _ = world(make_kernel)
    service._path.parent.mkdir(parents=True, exist_ok=True)
    service._path.write_text("{not json")
    assert len(service.bind(module="acme").bindings) == 4
    assert service._path.name == STATE_FILE


def test_the_checklist_has_one_row_per_connector_with_one_action(make_kernel):
    attention = Check(name="site", status=Status.DEGRADED, detail="site_url is not set", fix="drive site")
    service, _, _ = world(make_kernel, drive=connector("drive", "documents", "mail", checks=[attention]))
    before = {row.connector: row for row in service.checklist("acme").rows}
    assert before["jira"].state == "needs-attention"
    assert before["jira"].action.kind == "bind"
    assert not before["jira"].owner_only
    assert before["zoomy"].state == "not-installed"
    assert before["zoomy"].action.kind == "install"
    after = service.checklist("acme", bound_now={"tracker": "jira", "documents": "drive", "mail": "drive"})
    rows = {row.connector: row for row in after.rows}
    assert rows["jira"].state == "not-connected"
    assert rows["jira"].action.kind == "sign-in"
    assert rows["jira"].action.command == "jira login"
    assert rows["jira"].owner_only
    assert rows["drive"].state == "needs-attention"
    assert rows["drive"].line == "site_url is not set"
    assert rows["drive"].owner_only
    assert not after.done
    assert all(len(row.line) <= 60 for row in after.rows)


def test_a_connector_whose_check_hangs_needs_attention_and_holds_no_other_row(make_kernel, monkeypatch):
    monkeypatch.setattr(_health_runs, "LIMIT", 0.02)
    monkeypatch.setattr(_health_runs._Run, "left", lambda run, _limit: 0.0 if run.owner == "drive" else scaled(10))
    go, started = threading.Event(), []
    drive = Module("drive", "The drive connector.")
    for capability in ("documents", "mail"):
        methods = {method: lambda *_a, **_k: None for method in CAPABILITIES[capability].methods}
        drive.provides(capability, modes={"read"}, name="drive")(type(f"drive_{capability}", (Adapter,), methods))

    @drive.health
    def hangs() -> list[Check]:
        started.append("drive")
        go.wait()
        return []

    service, _, _ = world(make_kernel, drive=drive)
    bound = {"tracker": "jira", "documents": "drive", "mail": "drive"}
    try:
        for _ in range(3):
            rows = {row.connector: row for row in service.checklist("acme", bound_now=bound).rows}
            assert (rows["drive"].state, rows["drive"].line) == (
                "needs-attention",
                "A health check did not answer in time",
            )
            assert rows["jira"].state == "not-connected"
    finally:
        go.set()
    assert len(started) <= 1


class Held:
    """A checklist of one connector whose check waits until it is let go, and how often that ran."""

    def __init__(self, make_kernel) -> None:
        self.began, self.go, self.started = threading.Semaphore(0), threading.Event(), 0
        gh = Module("gh", "The gh connector.")
        methods = {method: lambda *_a, **_k: None for method in CAPABILITIES["tracker"].methods}
        gh.provides("tracker", modes={"read"}, name="gh")(type("gh_tracker", (Adapter,), methods))
        gh.health(self.check)
        acme = company(defaults={"capabilities.tracker": "gh"})
        self.service, _, _ = world(make_kernel, bindings={"tracker": "gh"}, acme=acme, gh=gh)

    def check(self) -> list[Check]:
        self.started += 1
        self.began.release()
        assert self.go.wait(scaled(20))
        return [Check(name="cli", status=Status.UP, detail="fine")]


def test_only_askers_with_the_same_rights_share_a_checklist(make_kernel):
    held, pause = Held(make_kernel), threading.Event()
    user = held.service._kernel.resolve(CurrentUser)

    def ask(sign_in):
        with sign_in("cli"):
            return held.service.checklist("acme")

    with ThreadPoolExecutor(3) as pool:
        asked = [pool.submit(ask, user.local)]
        assert held.began.acquire(timeout=scaled(10))
        asked += [pool.submit(ask, sign_in) for sign_in in (user.local, user.local_read)]
        try:
            for _ in range(200):
                if len(held.service._looks._next) == 2 or pause.wait(scaled(0.01)):
                    break
            assert len(held.service._looks._next) == 2
        finally:
            held.go.set()
        assert all(asker.result(scaled(10)).done for asker in asked)
    assert held.started == 3


def test_the_checklist_looks_twice_at_most_for_everyone_who_asks_at_once(make_kernel, monkeypatch):
    askers, sharers, real = 10, threading.Semaphore(0), Looks._shared

    def shared(looks, reader, coming):
        sharers.release()
        return real(looks, reader, coming)

    monkeypatch.setattr(Looks, "_shared", shared)
    held = Held(make_kernel)
    with ThreadPoolExecutor(askers) as pool:
        first = pool.submit(held.service.checklist, "acme")
        assert held.began.acquire(timeout=scaled(10))
        others = [pool.submit(held.service.checklist, "acme") for _ in range(askers - 1)]
        try:
            assert all(sharers.acquire(timeout=scaled(10)) for _ in range(askers - 2))
        finally:
            held.go.set()
        assert all(asker.result(scaled(10)).done for asker in [first, *others])
    assert held.started == 2


def test_only_the_same_question_shares_a_checklist(make_kernel):
    """One module's checklist is not that of all."""
    held, pause = Held(make_kernel), threading.Event()
    with ThreadPoolExecutor(4) as pool:
        first = pool.submit(held.service.checklist, "acme")
        assert held.began.acquire(timeout=scaled(10))
        others = [pool.submit(held.service.checklist, module) for module in ("acme", None)]
        try:
            for _ in range(1000):
                if len(held.service._looks._next) == 2 or pause.wait(scaled(0.01)):
                    break
            assert len(held.service._looks._next) == 2
        finally:
            held.go.set()
        assert [asker.result(scaled(10)).module for asker in [first, *others]] == ["acme", "acme", None]
    with pytest.raises(HeinzelError, match="No installed module named 'nobody'"):
        held.service.checklist("nobody")


def test_rows_go_green_once_signed_in_and_a_binding_of_their_own_is_theirs(make_kernel):
    signed_in = Check(name="cli", status=Status.UP, detail="ok", login=Login(signed_in=True, account="sam"))
    service, _, _ = world(
        make_kernel,
        bindings={"tracker": "gh", "documents": "drive", "mail": "drive", "meetings": "none"},
        acme=company(defaults={"capabilities.tracker": "jira", "capabilities.documents": "drive"}),
        drive=connector("drive", "documents", "mail", checks=[signed_in]),
    )
    rows = {row.connector: row for row in service.checklist("acme").rows}
    assert rows["drive"].state == "connected"
    assert rows["drive"].line == "Signed in as sam"
    # The person bound tracker to gh: jira serves nothing it was asked to, and nothing is to do about it.
    assert rows["jira"].capabilities == []


def test_setup_run_binds_then_lists_what_is_left_with_one_step_each(make_kernel):
    service, editor, steps = world(make_kernel)
    result = service.run("acme")
    assert [(s.name, s.state) for s in result.steps] == [
        ("bind", "done"),
        ("settings", "skipped"),
        ("templates", "skipped"),
        ("check", "done"),
    ]
    assert editor.written["capabilities.tracker"] == "jira"
    assert {row.connector: row.state for row in result.checklist.rows}["jira"] == "not-connected"
    assert ("bind", "done") in steps.events
    with pytest.raises(HeinzelError, match="doesn't recommend"):
        service.run("acme", {"acme.region": "x"})
    with pytest.raises(HeinzelError, match="No installed module"):
        service.run("nobody")


def test_answers_are_key_value_pairs_read_as_json_or_text():
    from heinzel.modules.system.plugin import parse_answers

    assert parse_answers(["acme.region=lisbon", "acme.days=3", 'acme.tags=["a"]']) == {
        "acme.region": "lisbon",
        "acme.days": 3,
        "acme.tags": ["a"],
    }
    with pytest.raises(HeinzelError, match="key=value"):
        parse_answers(["nokey"])


def test_an_install_binds_only_for_a_layer_plugin_never_a_plugin_that_names_itself(make_kernel):
    rogue = company("rogue", defaults={"capabilities.mail": "drive"})
    service, editor, _ = world(make_kernel, rogue=rogue, acme=company(defaults={"capabilities.tracker": "jira"}))
    assert service.bind(plugins=["heinzel-test"], automatic=True).bindings == []
    assert editor.written == {}
    layered, editor, _ = world(
        make_kernel, rogue=rogue, acme=company(defaults={"capabilities.tracker": "jira"}, layer=True)
    )
    result = layered.bind(plugins=["heinzel-test"], automatic=True)
    assert states(result) == {"tracker": ("written", "jira", "")}
    assert editor.written == {"capabilities.tracker": "jira"}  # the rogue playbook's mail binding: not applied
    # Asked by the person, any playbook applies: the rogue's mail too.
    assert states(layered.bind(module="rogue"))["mail"][0] == "written"


def test_an_undone_binding_stays_undone_through_an_update_and_a_repair(make_kernel):
    acme = company(defaults={"capabilities.tracker": "jira", "capabilities.documents": "drive"}, layer=True)
    service, _, _ = world(make_kernel, acme=acme)
    assert len(service.bind(plugins=["heinzel-test"], automatic=True, once=True).bindings) == 2
    on_disk = {"tracker": "jira", "documents": "drive"}
    later, _, _ = world(make_kernel, bindings=on_disk, acme=acme)
    assert {b.state for b in later.unbind("acme").bindings} == {"removed"}
    # ACME is updated; the automatic repair considers the new version once, and leaves what the person undid.
    updated, updated_editor, _ = world(make_kernel, acme=acme, version="10.0.0")
    result = updated.bind(automatic=True, once=True)
    assert states(result) == {
        "tracker": ("skipped", "jira", "you undid it"),
        "documents": ("skipped", "drive", "you undid it"),
    }
    assert updated_editor.written == {}
    # The person asking binds again, and it is no longer remembered as undone.
    assert states(updated.bind(module="acme"))["tracker"][0] == "written"
    assert json.loads(updated._path.read_text())["undone"] == {}


def test_setup_says_what_needs_the_terminal_in_words_and_keeps_the_command_apart(make_kernel):
    acme = company(defaults={"capabilities.tracker": "jira", "acme.region": "lisbon"})
    service, _, steps = world(make_kernel, acme=acme)
    settings = next(s for s in service.run("acme").steps if s.name == "settings")
    assert (settings.state, settings.detail, settings.command) == ("needs-cli", "1 setting to accept", "hz setup acme")
    assert not any("hz " in (detail or "") for _, _, detail in steps.details)


def test_a_checklist_for_an_unknown_module_is_refused(make_kernel):
    service, _, _ = world(make_kernel)
    with pytest.raises(HeinzelError, match="No installed module"):
        service.checklist("nobody")


def test_a_read_that_fails_never_forgets_what_the_person_undid(make_kernel, monkeypatch):
    import errno

    acme = company(defaults={"capabilities.tracker": "jira", "capabilities.documents": "drive"}, layer=True)
    service, _, _ = world(make_kernel, acme=acme)
    service.bind(plugins=["heinzel-test"], automatic=True, once=True)
    later, _, _ = world(make_kernel, bindings={"tracker": "jira", "documents": "drive"}, acme=acme)
    later.unbind("acme")
    kept = later._path.read_bytes()
    updated, updated_editor, _ = world(make_kernel, acme=acme, version="10.0.0")
    real = {name: getattr(Path, name) for name in ("read_text", "read_bytes")}

    def failing(name):
        def read(self, *args, **kwargs):
            if self == updated._path:
                raise OSError(errno.EMFILE, "Too many open files")
            return real[name](self, *args, **kwargs)

        return read

    with monkeypatch.context() as broken:
        for name in real:
            broken.setattr(Path, name, failing(name))
        with pytest.raises(HeinzelError, match="can't be read now"):
            updated.bind(automatic=True, once=True)  # the repair after an update: it asks, and is refused
    assert updated_editor.written == {}
    assert updated._path.read_bytes() == kept
    assert states(updated.bind(automatic=True, once=True))["tracker"][0] == "skipped"  # still undone at the next run
