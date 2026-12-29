"""A Heinzel's level on its profile, its two operations, and a turn's model chosen by it (ADR 0158)."""

import asyncio
import threading
from dataclasses import dataclass

import pytest

from heinzel import CurrentUser, HeinzelError, ModelOffer, UsageEntry
from heinzel.kernel import OperationLet, ProcessOutcome
from heinzel.modules.heinzel._level_operations import level_view
from heinzel.modules.heinzel._levels import HeinzelIntelligence, LevelChange, changed
from heinzel.modules.heinzel._user_chat import UserChatService
from heinzel.modules.system.runner._snapshot import RunnerSnapshotService
from heinzel.testing import scaled
from tests.unit.modules.user_chat_plugin_test import Models, Plugin, Settings
from tests.unit.modules.user_chat_test import setup_chat

pytestmark = pytest.mark.unit


@dataclass
class HousePlugin(Plugin):
    """A plugin with three models, the default first; it marks Low and High, not Medium."""

    def models(self) -> list[ModelOffer]:
        return [
            ModelOffer(id="house-default", thinking="adaptive"),
            ModelOffer(id="house-small", thinking="adaptive", level="low"),
            ModelOffer(id="house-big", thinking="budget", efforts=["low", "medium", "high"], level="high"),
        ]


def signed_in(_command, **_options) -> ProcessOutcome:
    """Claude Code, as far as a look at the level asks it: somebody is signed in."""
    return ProcessOutcome(returncode=0, stdout='{"loggedIn": true}', stderr="")


def chat_service(crud, current, settings: Settings, plugin: Plugin | None = None, execute=signed_in):
    return UserChatService(
        crud,
        current,
        RunnerSnapshotService(),
        load=lambda: settings,  # type: ignore[arg-type, return-value]
        models=Models(plugin or HousePlugin()),
        usage=list[UsageEntry]().append,
        execute=execute,
    )


def set_level(crud, session, request, **fields):
    _current, revision = crud.intelligence(session)
    return crud.profile(session, request, revision, level=LevelChange(**fields))


def stored_profile(crud, session) -> dict:
    events = crud.repository.control_read(session).events
    event = next(e for e in reversed(events) if e.kind == "profile.updated")
    return crud.read_body(session, event)


def test_a_new_heinzel_stores_no_intelligence_and_reads_auto(tmp_path):
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        _current, crud, session = setup_chat(current)
        body = stored_profile(crud, session)
        intelligence, revision = crud.intelligence(session)
    assert "intelligence" not in body
    assert (intelligence, revision) == (HeinzelIntelligence(), 1)


def test_the_level_is_sticky_and_survives_a_name_change(tmp_path):
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        _current, crud, session = setup_chat(current)
        set_level(crud, session, "lvl-1", level="high", provider="acme", model="house-big")
        crud.profile(session, "name-1", 2, name="Helper")
        intelligence, revision = crud.intelligence(session)
        body = stored_profile(crud, session)
    assert intelligence == HeinzelIntelligence(level="high", provider="acme", model="house-big")
    assert revision == 3
    assert body["intelligence"] == {"level": "high", "provider": "acme", "model": "house-big"}
    assert body["name"] == "Helper"


def test_setting_the_level_is_idempotent_and_checks_the_revision(tmp_path):
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        _current, crud, session = setup_chat(current)
        wanted = LevelChange(level="low")
        crud.profile(session, "lvl-1", 1, level=wanted)
        crud.profile(session, "lvl-1", 1, level=wanted)
        assert crud.intelligence(session) == (HeinzelIntelligence(level="low"), 2)
        crud.profile(session, "lvl-2", 2, level=LevelChange(provider="acme"))
        crud.profile(session, "lvl-1", 1, level=wanted)  # an exact retry replays after a later change
        assert crud.intelligence(session) == (HeinzelIntelligence(level="low", provider="acme"), 3)
        with pytest.raises(HeinzelError, match="already identifies a different profile update"):
            crud.profile(session, "lvl-1", 1, level=LevelChange(level="high"))
        with pytest.raises(HeinzelError, match="reload before setting its level"):
            crud.profile(session, "lvl-3", 1, level=LevelChange(level="high"))
        with pytest.raises(HeinzelError, match="give a level"):
            crud.profile(session, "lvl-4", 3, level=LevelChange())
        with pytest.raises(HeinzelError, match="reload before saving your appearance"):
            crud.profile(session, "name-2", 1, name="Stale")


def test_changed_sets_clears_and_refuses():
    current = HeinzelIntelligence(level="high", provider="acme", model="house-big")
    assert changed(current, None, "", "") == HeinzelIntelligence(level="high")
    assert changed(current, "low", None, None) == current.model_copy(update={"level": "low"})
    with pytest.raises(HeinzelError, match="Couldn't set this Heinzel's level: give a level"):
        changed(current, None, None, None)
    with pytest.raises(HeinzelError, match="Couldn't set this Heinzel's level: the provider or model"):
        changed(current, None, "Not A Name", None)


@pytest.mark.parametrize(
    ("level", "model", "effort", "ran", "source"),
    [
        ("low", "house-small", "low", "low", "declared"),
        ("high", "house-big", "high", "high", "declared"),
        ("medium", "house-small", "low", "low", "nearest"),
        ("auto", "house-small", "low", "low", "nearest"),
    ],
)
def test_a_turn_runs_on_the_model_the_provider_marks_and_records_it(tmp_path, level, model, effort, ran, source):  # noqa: PLR0913, PLR0917 - one row of the table
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        if level != "auto":
            set_level(crud, session, "lvl-1", level=level)
        chat = chat_service(crud, current, Settings(model="house-default", effort="medium"))
        replied = asyncio.run(chat.answer(session, "hello"))
    binding = replied.message.backend_binding
    assert (binding.backend, binding.model, binding.effort) == ("acme", model, effort)
    assert binding.level is not None
    assert (binding.level.asked, binding.level.ran, binding.level.source) == (level, ran, source)


def test_a_plugin_that_marks_no_level_runs_its_pinned_default_and_records_the_level(tmp_path):
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        set_level(crud, session, "lvl-1", level="high")
        chat = chat_service(crud, current, Settings(model="slow", effort="medium"), Plugin())
        replied = asyncio.run(chat.answer(session, "hello"))
    binding = replied.message.backend_binding
    assert (binding.model, binding.effort) == ("slow", "medium")
    assert binding.level is not None
    assert (binding.level.asked, binding.level.source) == ("high", "provider-default")


def test_the_heinzels_provider_overrides_the_configured_access(tmp_path):
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        set_level(crud, session, "lvl-1", provider="acme", level="high")
        chat = chat_service(crud, current, Settings(access="claude-code"))
        plugin = chat.plugin_selected(session)
        set_level(crud, session, "lvl-2", provider="elsewhere")
        with pytest.raises(HeinzelError, match="brings the AI elsewhere is not installed"):
            chat.plugin_selected(session)
    assert plugin is not None
    assert plugin.level is not None
    assert (plugin.source.name, plugin.offer.id, plugin.level.ran) == ("acme", "house-big", "high")


def test_a_heinzel_works_on_claude_code_beside_another_configured_ai(tmp_path):
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        chat = chat_service(crud, current, Settings())
        with pytest.raises(HeinzelError, match="brings the AI acme is not installed"):  # as Core alone sees it
            chat.selected(session)
        set_level(crud, session, "lvl-1", provider="claude-code", level="low")
        assert chat.plugin_selected(session) is None
        assert chat.access_problem(session) is None
        assert chat.selected(session)[1].claude_executable == "claude"
        level = chat.claude_level(session)
        assert level is not None
        assert level.record.ran == "low"
        assert chat.access_problem() is None, "the others keep the configured one"
        # The configured Claude Code still needs hz's agent runner to be Claude Code too; the Heinzel's own doesn't.
        config = Settings(access="codex")
        assert chat_service(crud, current, config).access_problem(session) is None
        assert chat_service(crud, current, config).access_problem() == (
            "Heinzels can't work through Codex yet. Choose another AI in Settings, AI."
        )


@dataclass
class SignedOut(HousePlugin):
    """A plugin that says how it is signed in."""

    signed_in: object = False
    asked: int = 0

    def sign_in(self) -> object:
        self.asked += 1
        return {"signed_in": self.signed_in, "says": "Acme has no key yet. Add one in Settings, AI."}


@pytest.mark.parametrize(("signed_in", "says"), [(False, "Acme has no key yet"), (True, None), (None, None), (7, None)])
def test_a_heinzel_says_before_its_turn_that_nobody_signed_in(tmp_path, monkeypatch, signed_in, says):
    monkeypatch.setattr("heinzel.services.ai._sign_in._asked", {})
    current, plugin = CurrentUser(tmp_path / "identity"), SignedOut(signed_in=signed_in)
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        chat = chat_service(crud, current, Settings(), plugin)
        problem = chat.access_problem(session)
        assert problem is None if says is None else says in str(problem)
        view = level_view(chat, crud, session)
        assert (view.problem, view.runs_as is None) == (problem, says is not None)
    assert plugin.asked == 1, "every look at the page asks; the plugin is asked once in a while"


@pytest.mark.parametrize(
    ("status", "code", "waits"),
    [
        ('{"loggedIn": false}', 1, True),
        ('{"loggedIn": true, "authMethod": "claude.ai", "apiProvider": "firstParty"}', 0, False),
        ("no such command", 1, False),  # not known is no reason to hold the chat
        (None, 0, False),  # it didn't answer in time
    ],
)
def test_a_chat_on_claude_code_says_beforehand_that_nobody_signed_in(tmp_path, status, code, waits):
    asked = []

    def execute(command, **_options):
        asked.append(command[1:])
        if status is None:
            raise TimeoutError
        return ProcessOutcome(returncode=code, stdout=status, stderr="")

    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        chat = chat_service(crud, current, Settings(access="claude-code"), execute=execute)
        chat.which = lambda name: f"/opt/{name}"
        view = level_view(chat, crud, session)
    assert asked == [["auth", "status", "--json"]]
    assert (view.runs_as is None) == waits
    assert ("`claude auth login`" in view.problem) if waits else (view.problem is None)


def test_the_sign_in_is_asked_once_in_a_while_and_seen_after_it(monkeypatch):
    from heinzel.modules.heinzel import _claude_sign_in as sign_in

    now, answers, asked = [100.0], [True, False], []
    monkeypatch.setattr(sign_in, "_asked", {})
    monkeypatch.setattr(sign_in.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(sign_in, "subscription_signed_out", lambda *_: asked.append(1) or answers[len(asked) - 1])
    assert [sign_in.signed_out_of_claude("claude", sign_in.run_bounded) for _ in range(3)] == [True] * 3
    now[0] += 11
    assert not sign_in.signed_out_of_claude("claude", sign_in.run_bounded)
    assert len(asked) == 2


def test_a_slow_claude_code_holds_up_no_chat(monkeypatch):
    from heinzel.modules.heinzel import _claude_sign_in as sign_in

    now, asked, says, known = [100.0], [], threading.Event(), {}

    def slow(*_):
        asked.append(1)
        assert says.wait(scaled(30))
        return True

    def chats_open() -> list[bool]:
        return [sign_in.signed_out_of_claude("claude", sign_in.run_bounded) for _ in range(3)]

    monkeypatch.setattr(sign_in, "_asked", known)
    monkeypatch.setattr(sign_in, "WAITS", 0.01)
    monkeypatch.setattr(sign_in, "FIRST", 0.01)
    monkeypatch.setattr(sign_in.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(sign_in, "subscription_signed_out", slow)
    assert chats_open() == [False] * 3, "nothing is known yet"
    under_way = sign_in._asking["claude"]
    says.set()
    assert under_way.wait(scaled(30))
    assert chats_open() == [True] * 3
    now[0] += 11
    says.clear()
    assert chats_open() == [True] * 3, "the last answer counts while it asks"
    under_way = sign_in._asking["claude"]
    says.set()
    assert under_way.wait(scaled(30))
    assert len(asked) == 2


def test_the_first_answer_is_waited_for_though_it_is_slow(monkeypatch):
    from heinzel.modules.heinzel import _claude_sign_in as sign_in

    says = threading.Event()
    monkeypatch.setattr(sign_in, "_asked", {})
    monkeypatch.setattr(sign_in, "WAITS", 0.01)
    monkeypatch.setattr(sign_in, "FIRST", scaled(30))
    monkeypatch.setattr(sign_in, "subscription_signed_out", lambda *_: says.wait(scaled(30)))
    later = threading.Timer(0.2, says.set)
    later.start()
    assert sign_in.signed_out_of_claude("claude", sign_in.run_bounded), "no page would ask again"
    later.join()


def test_a_level_change_during_a_turn_is_seen_without_calling_the_plugin(tmp_path):
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        chat = chat_service(crud, current, Settings())
        plugin = chat.plugin_selected(session)
        assert plugin is not None
        assert chat._plugin_held(session) == plugin.held()
        set_level(crud, session, "lvl-1", level="low")
        assert chat._plugin_held(session) != plugin.held()
    assert chat._plugin_held() == chat.plugin_selected().held()  # no Heinzel: as Settings say


def test_claude_code_runs_its_levels_alias_and_refuses_an_exact_model(tmp_path):
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        chat = chat_service(crud, current, Settings(access="claude-code"))
        choice = chat.claude_level(session)
        set_level(crud, session, "lvl-1", model="claude-x")
        with pytest.raises(HeinzelError, match="lists no models"):
            chat.claude_level(session)
    assert choice is not None
    assert (choice.model, choice.effort) == ("sonnet", None)
    assert (choice.record.asked, choice.record.ran, choice.record.rule, choice.record.source) == (
        "auto",
        "medium",
        "auto-fixed-medium",
        "declared",
    )


def test_the_level_view_previews_the_turn_and_says_why_it_cant_run(tmp_path):
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        plugin_chat = chat_service(crud, current, Settings())
        claude_chat = chat_service(crud, current, Settings(access="claude-code"))
        shown, recorded = level_view(plugin_chat, crud, session), level_view(claude_chat, crud, session)
        set_level(crud, session, "lvl-1", model="missing")
        refused, claude = level_view(plugin_chat, crud, session), level_view(claude_chat, crud, session)
    assert shown.runs_as is not None
    assert (shown.runs_as.provider, shown.runs_as.model, shown.runs_as.effort) == ("acme", "house-small", "low")
    assert (shown.level, shown.profile_revision, shown.problem) == ("auto", 1, None)
    assert recorded.runs_as is not None
    assert (recorded.runs_as.provider, recorded.runs_as.model, recorded.runs_as.level.source) == (
        None,
        "sonnet",
        "declared",
    )
    assert refused.runs_as is None
    assert refused.problem is not None
    assert "Couldn't run this Heinzel on the exact model missing" in refused.problem
    assert claude.problem is not None
    assert "lists no models" in claude.problem


def test_the_operations_are_private_and_never_on_mcp(make_kernel):
    kernel = make_kernel(builtins=True)
    found = {
        operation.name: operation
        for record, operation in kernel.lets(OperationLet)
        if record.qualname == "heinzel" and operation.name in {"level", "set-level"}
    }
    assert set(found) == {"level", "set-level"}
    for operation in found.values():
        assert operation.private
        assert operation.heads == frozenset({"cli", "web", "api-private"})
    assert found["level"].read_only
    assert not found["set-level"].read_only


def test_the_operations_read_and_set_the_level(tmp_path, make_kernel):
    kernel = make_kernel(builtins=True)
    operations = {
        operation.name: operation.func
        for record, operation in kernel.lets(OperationLet)
        if record.qualname == "heinzel" and operation.name in {"level", "set-level"}
    }
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        current, crud, session = setup_chat(current)
        chat = chat_service(crud, current, Settings())
        before = operations["level"](chat, crud, kernel, session)
        after = operations["set-level"](chat, crud, kernel, session, "lvl-1", 1, level="high", provider="acme")
        again = operations["set-level"](chat, crud, kernel, session, "lvl-1", 1, level="high", provider="acme")
    assert (before.level, before.profile_revision) == ("auto", 1)
    assert (after.level, after.provider, after.profile_revision) == ("high", "acme", 2)
    assert after.runs_as is not None
    assert (after.runs_as.model, after.runs_as.effort) == ("house-big", "high")
    assert again == after
