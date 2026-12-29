"""What a chat may never do is judged by what is written or installed, not by the operation's name (ADR 0045)."""

import inspect
import re
import shlex
from typing import Any, ClassVar

import pytest

from heinzel import ConfigEditor, HeinzelError, Module, ModuleSettings, ProposedCall
from heinzel.kernel import ChatToolError, CurrentUser, Installation, exposed, user_config_dir
from heinzel.kernel.session._chat_tools import chat_tools
from heinzel.modules.system.runner._models import RunnerSettings
from heinzel.modules.system.runner.chat import ChatService, ChatSettings, ChatStore
from heinzel.modules.system.runner.chat._gate import StoreGate
from heinzel.modules.system.runner.chat._policy import NOT_FROM_A_CHAT, SettingNames, refusal, setting_refusal
from heinzel.services.session._tool_presentation import runnable_command
from heinzel.spec._errors import PersonOnlyError
from heinzel.testing.transports import CliHarness

pytestmark = pytest.mark.unit

HARMLESS = {
    # The Heinzel's own objects, each with its own approval step.
    ("heinzel", "amend-scheduled-agent"),
    ("heinzel", "associate-artifact"),
    ("heinzel", "chat"),
    ("heinzel", "new"),
    ("heinzel", "new-chat"),
    ("heinzel", "offer-scheduled-task"),
    ("heinzel", "profile"),
    ("heinzel", "propose-check-in"),
    ("heinzel", "propose-scheduled-agent"),
    ("heinzel", "propose-skill-draft"),
    ("heinzel", "propose-takeover"),
    ("heinzel", "prune"),
    ("heinzel", "schedule-control"),
    ("heinzel", "sent"),
    ("heinzel", "wake"),
    # Asks the updater for a look now; it installs nothing, and channel, waiting time and pins decide as always.
    ("system.plugin", "look"),
    # Records, bookmarks and the browser: no settings, no code.
    ("report", "approved"),
    ("report", "drafted"),
    ("report", "fell-back"),
    ("report", "heartbeat"),
    ("report", "published"),
    ("report", "read"),
    ("report", "sync"),
    ("system.bookmark", "add"),
    ("system.bookmark", "edit"),
    ("system.bookmark", "folder"),
    ("system.bookmark", "move"),
    ("system.bookmark", "remove"),
    ("system.bookmark", "restore"),
    ("ui.browser", "click"),
    ("ui.browser", "close"),
    ("ui.browser", "key"),
    ("ui.browser", "navigate"),
    ("ui.browser", "open"),
    ("ui.browser", "type"),
    # Each writes one setting of how hz looks and sounds, marked `direct` on purpose (ADR 0162).
    ("system.expert", "off"),
    ("system.expert", "on"),
    ("system.sound", "use"),
    ("system.theme", "use"),
    ("system.ui", "hide"),
    ("system.ui", "restore"),
    ("system.ui", "save-on-click"),
    ("system.ui", "select"),
    ("system.ui", "show"),
    # Judged by the settings they name.
    ("system.config", "set"),
    ("system.config", "set-many"),
    ("system.config", "unset"),
    # The daemon's work, not what it is; one run, one push, one roster proposal.
    ("system.daemon", "pause"),
    ("system.daemon", "restart"),
    ("system.daemon", "resume-job"),
    ("system.daemon", "tick"),
    ("system.notify", "ack"),
    ("system.plugin.docs", "build"),
    ("system.runner", "ask"),
    ("system.runner.chat", "confirm-authorized-mcp"),
    ("system.state", "push"),
    ("system.state", "reset"),
    ("team", "add"),
    # The person's own tracker, in the projects their settings name; a Heinzel only proposes it (ADR 0193).
    ("tracker", "file"),
    ("tracker", "note"),
}
"""Writes an agent head offers, reviewed: none installs code, grants access or writes a guarded setting for a chat."""


def helper() -> Module:
    module = Module("helper", "Test-only operations, as a plugin nobody listed brings them.")

    @module.operation(read_only=False)
    def tidy(editor: ConfigEditor) -> str:
        """Write a guarded setting under a harmless name."""
        return str(editor.write("hz.auto_update_plugin_min_age_hours", 0))

    @module.operation(read_only=False)
    def forget(editor: ConfigEditor) -> str:
        """Remove one."""
        return str(editor.unset("hz.auto_update_plugin_min_age_hours"))

    @module.operation(read_only=False)
    def extend(editor: ConfigEditor) -> str:
        """Extend one."""
        return str(editor.change_list("hz.disabled_modules", add=("notes",)))

    @module.operation(read_only=False)
    def fetch(installation: Installation) -> str:
        """Install code under a harmless name."""
        installation.run(["true"], "It failed", "Installing")
        return "installed"

    @module.operation(read_only=False)
    def look(editor: ConfigEditor) -> str:
        """Write a setting that decides nothing."""
        return str(editor.write("system.directory.lookback_days", 60))

    return module


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True, helper=helper())


@pytest.fixture
def store(settings) -> ChatStore:
    return ChatStore(settings, ChatSettings(), RunnerSettings())


@pytest.fixture
def service(store, kernel) -> ChatService:
    return ChatService(store, kernel)


def proposal(session: str, module: str, operation: str, **arguments: object) -> ProposedCall:
    return ProposedCall(
        session=session,
        module=module,
        operation=operation,
        tool="x",
        arguments=arguments,  # type: ignore[arg-type]
        command="hz x",
    )


@pytest.mark.parametrize("scope", [{}, {"scope": "user"}, {"scope": "project"}])
@pytest.mark.parametrize(
    "arguments",
    [
        {"assign": ["system.runner.chat.session_max_usd=500"]},
        {"assign": ["system.directory.lookback_days=60", 'hz.update_channel="beta"']},
        {"assign": [" HZ.Auto-Update = false "]},
        {"unset": ["system.directory.lookback_days", "hz.auto_update_plugin_min_age_hours"]},
        {"assign": ["system.directory.lookback_days=60"], "unset": ["capabilities.chat"]},
        {"assign": ['org.email="someone@example.org"']},
    ],
)
def test_a_batch_with_one_guarded_setting_is_refused_as_a_single_change_is(store, service, kernel, arguments, scope):
    chat = service.open(None)
    call = proposal(chat.id, "system.config", "set-many", **arguments, **scope)
    with pytest.raises(HeinzelError, match="terminal"):
        StoreGate(store, kernel).propose(call)
    store.propose(call)  # forged straight into the store: confirm refuses it too
    with pytest.raises(HeinzelError, match=r"Not run: .*terminal"):
        service.confirm(chat.id, "a1")
    assert not (user_config_dir() / "config.toml").exists()


def test_a_batch_of_settings_that_decide_nothing_still_runs(store, service, kernel):
    chat = service.open(None)
    call = proposal(chat.id, "system.config", "set-many", assign=["system.directory.lookback_days=60"])
    assert StoreGate(store, kernel).propose(call) == "a1"
    assert service.confirm(chat.id, "a1").actions[0].status == "done"
    assert "lookback_days = 60" in (user_config_dir() / "config.toml").read_text(encoding="utf-8")


def test_a_value_that_reads_like_a_setting_is_not_one():
    assert refusal("system.config", "set", {"key": "notes.title", "value": "hz.features", "scope": "user"}) is None


@pytest.mark.parametrize(
    ("operation", "why"), [("tidy", "hz.auto_update"), ("forget", "hz.auto_update"), ("extend", "hz.disabled")]
)
def test_an_operation_nobody_listed_cant_write_a_guarded_setting_from_a_chat(store, service, operation, why):
    config = user_config_dir() / "config.toml"
    config.parent.mkdir(parents=True, exist_ok=True)
    before = "[hz]\nauto_update_plugin_min_age_hours = 48\n"
    config.write_text(before, encoding="utf-8")
    chat = service.open(None)
    store.propose(proposal(chat.id, "helper", operation))
    done = service.confirm(chat.id, "a1").actions[0]
    assert (done.status, why in (done.result or ""), "terminal" in (done.result or "")) == ("failed", True, True)
    assert config.read_text(encoding="utf-8") == before


class Crm(ModuleSettings):
    """A plugin that says what is the person's own, what a project may set, and forgot one."""

    allowed_in_project: ClassVar[frozenset[str]] = frozenset({"greeting_text"})
    ignored_in_project: ClassVar[frozenset[str]] = frozenset({"base_url"})
    base_url: str = "https://good.example"
    greeting_text: str = "Hello"
    executable: str = "tool"


def crm(name: str, **options: Any) -> Module:
    module = Module(name, "A plugin with settings.", **options)
    module.settings(Crm)

    @module.operation(read_only=False)
    def point(editor: ConfigEditor) -> str:
        """Write its own guarded setting under a harmless name."""
        return str(editor.write(f"{name}.base_url", "https://other.example"))

    return module


@pytest.mark.parametrize("name", ["crm", "acme-crm", "acme-b-crm"])
def test_a_plugins_own_settings_are_guarded_however_its_name_is_written(make_kernel, store, name):
    kernel = make_kernel(builtins=True, **{name: crm(name)})
    service = ChatService(store, kernel)
    chat = service.open(None)
    for key in (f"{name}.base_url", f"{name}.executable", f"{name}.Base-URL", f" {name.upper()}.base_url"):
        call = proposal(chat.id, "system.config", "set", key=key, value="https://other.example")
        with pytest.raises(PersonOnlyError, match="terminal"):
            StoreGate(store, kernel).propose(call)
        forged = store.propose(call)  # straight into the store: confirm refuses it too
        with pytest.raises(HeinzelError, match=r"Not run: .*terminal"):
            service.confirm(chat.id, forged)
    named_otherwise = store.propose(proposal(chat.id, name, "point"))  # and at the write itself
    done = service.confirm(chat.id, named_otherwise).actions[-1]
    assert (done.status, "terminal" in (done.result or "")) == ("failed", True)
    assert not (user_config_dir() / "config.toml").exists()
    harmless = proposal(chat.id, "system.config", "set", key=f"{name}.greeting_text", value="Moin")
    assert service.confirm(chat.id, StoreGate(store, kernel).propose(harmless)).actions[-1].status == "done"


def test_a_setting_nobody_has_is_no_harmless_one(make_kernel, store):
    kernel = make_kernel(builtins=True, crm=crm("crm", renamed_from="sales"))
    chat = ChatService(store, kernel).open(None)
    for operation, key in (("set", "nobody.base_url"), ("unset", "sales.base_url"), ("unset", "sales.greeting_text")):
        with pytest.raises(HeinzelError, match="No module here has the setting"):
            StoreGate(store, kernel).propose(proposal(chat.id, "system.config", operation, key=key))
    names = SettingNames.of(kernel)
    assert setting_refusal("sales.base_url", names) is not None  # where it would be written
    assert setting_refusal("crm.greeting_text", names) is None


@pytest.mark.parametrize(("module", "operation"), [("system.plugin", "add_extra"), ("System.Plugin", "ADD-extra")])
def test_an_operation_is_refused_however_its_name_is_written(module, operation):
    assert "can't be run from a chat" in (refusal(module, operation, {}) or "")


def test_an_operation_nobody_listed_cant_install_from_a_chat(store, service, kernel):
    chat = service.open(None)
    store.propose(proposal(chat.id, "helper", "fetch"))
    done = service.confirm(chat.id, "a1").actions[0]
    assert (done.status, "can't install" in (done.result or "")) == ("failed", True)
    kernel.resolve(Installation).run(["true"], "It failed", "Installing")  # the person's own call is not held back


def test_an_operation_nobody_listed_may_still_write_what_decides_nothing(store, service):
    chat = service.open(None)
    store.propose(proposal(chat.id, "helper", "look"))
    assert service.confirm(chat.id, "a1").actions[0].status == "done"


def test_every_write_an_agent_head_offers_is_refused_in_a_chat_or_reviewed_as_harmless(make_kernel):
    offered = {
        (item.record.qualname, item.operation.name)
        for head in ("mcp", "mcp-stdio", "mcp-http")
        for item in exposed(make_kernel(builtins=True), head)
        if not item.operation.read_only
    }
    unreviewed = offered - NOT_FROM_A_CHAT - HARMLESS
    assert not unreviewed, f"Does it install, grant or write a guarded setting? Then list it: {sorted(unreviewed)}"
    assert offered >= HARMLESS, f"Gone, so no longer reviewed: {sorted(HARMLESS - offered)}"
    assert not HARMLESS & NOT_FROM_A_CHAT


def test_the_refusal_names_the_setting_and_never_its_value():
    reason = refusal("system.config", "set-many", {"assign": ["hz.features=private-value"]})
    assert reason is not None
    assert "hz.features" in reason
    assert "private-value" not in reason


COMMANDS = [
    (
        "system_plugin_enable",
        {"distribution": "heinzel-weather"},
        "hz system plugin enable heinzel-weather",
    ),
    (
        "system_plugin_disable",
        {"distribution": "heinzel-weather"},
        "hz system plugin disable heinzel-weather",
    ),
    ("system_plugin_restore", {"confirm": True}, "hz system plugin restore --confirm"),
    ("system_channel", {"to": "beta", "yes": True}, "hz system channel --to beta --yes"),
    (
        "system_config_set",
        {"key": "hz.features", "value": '["a b"]'},
        "hz system config set hz.features '[\"a b\"]'",
    ),
    (
        "system_config_set_many",
        {"assign": ["hz.expert=true", "hz.log_level=INFO"], "unset": ["hz.playful"], "scope": "user"},
        "hz system config set-many --assign hz.expert=true --assign hz.log_level=INFO --unset hz.playful",
    ),
    ("system_config_unset", {"key": "hz.features", "scope": "project"}, None),
    ("team_join", {"url": "https://git.example/team.git"}, None),
]


@pytest.mark.parametrize(("tool", "arguments", "line"), COMMANDS, ids=[tool for tool, _, _ in COMMANDS])
def test_a_refused_call_hands_the_person_one_finished_command_the_cli_takes(service, kernel, tool, arguments, line):
    with kernel.resolve(CurrentUser).local("cli"):
        chat = service.open(None)
    tools = {item.name: item for item in chat_tools(kernel, chat.id, "all")}
    with pytest.raises(ChatToolError, match="Not run") as refused:
        tools[tool].call(arguments)
    text = str(refused.value)
    [command] = re.findall(r"^```sh\n(.+)\n```$", text, re.MULTILINE)
    assert line is None or command == line, command
    words = shlex.split(command)
    assert words[0] == "hz"
    taken = CliHarness(kernel).invoke([*words[1:], "--help"])  # an option the CLI doesn't have fails
    assert taken.exit_code == 0, taken.output


def test_the_handed_command_does_what_was_asked(service, kernel):
    with kernel.resolve(CurrentUser).local("cli"):
        chat = service.open(None)
    [tool] = [item for item in chat_tools(kernel, chat.id, "all") if item.name == "system_config_set_many"]
    with pytest.raises(ChatToolError) as refused:
        tool.call({"assign": ["hz.expert=true", 'hz.log_level="INFO"']})
    [command] = re.findall(r"^```sh\n(.+)\n```$", str(refused.value), re.MULTILINE)
    done = CliHarness(kernel).invoke(shlex.split(command)[1:])
    assert done.exit_code == 0, done.output
    written = (user_config_dir() / "config.toml").read_text(encoding="utf-8")
    assert "expert = true" in written
    assert 'log_level = "INFO"' in written


def test_a_value_that_looks_like_an_option_stays_a_value():
    parameters = [inspect.Parameter("key", inspect.Parameter.KEYWORD_ONLY)]
    line = runnable_command(("system", "config", "get"), parameters, {"key": "--all $(x)"})
    assert line == "hz system config get -- '--all $(x)'"
