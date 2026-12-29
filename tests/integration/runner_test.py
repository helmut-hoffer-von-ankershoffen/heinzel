"""Agent runners through the CLI head: the command runner against a fake agent CLI, and doctor (ADR 0029).

No test runs a real agent: the fake CLI is a Python script in the test's directory.
"""

import sys
from datetime import timedelta
from pathlib import Path

import pytest

from heinzel import AgentResult, AgentRunner, Budget, Config, Kernel, Module, ToolProfile
from heinzel.testing.heads import operate

pytestmark = pytest.mark.integration

FAKE_AGENT = """
import json, pathlib, sys
prompt = pathlib.Path(sys.argv[1]).read_text()
contract = pathlib.Path(sys.argv[2]).read_text()
pathlib.Path(sys.argv[3]).write_text(json.dumps({
    "result": f"Draft for: {prompt} ({contract})",
    "usage": {"input_tokens": 42, "output_tokens": 7},
}))
"""


def digest() -> Module:
    module = Module("digest", "Drafts a digest with an agent.", requires=["agent-runner:read"])

    @module.operation
    def draft(runner: AgentRunner) -> AgentResult:
        """Draft the weekly digest."""
        return runner.run(
            "the week", contract="be brief", tools=ToolProfile(), timeout=timedelta(seconds=10), budget=Budget()
        )

    return module


def hz(kernel: Kernel, operation: str, **arguments: object) -> tuple[int, object]:
    result = operate("cli", kernel, operation, **arguments)
    return result.status, result.detail if result.payload is None else result.payload


def command_config(tmp_path: Path, **runner: object) -> Config:
    script = tmp_path / "fake_agent.py"
    script.write_text(FAKE_AGENT, encoding="utf-8")
    command = [sys.executable, str(script), "{prompt_file}", "{contract_file}", "{output_file}"]
    settings = {
        "command": command,
        "command_output": "file",
        "command_format": "json",
        "command_enforces_read_only": True,
    } | runner
    return Config(files=(), data={"capabilities": {"agent_runner": "command"}, "system": {"runner": settings}})


def test_the_command_runner_runs_a_configured_agent_cli(make_kernel, tmp_path):
    kernel = make_kernel(builtins=True, digest=digest(), config=command_config(tmp_path))
    code, result = hz(kernel, "digest.draft")
    assert code == 0, result
    assert isinstance(result, dict)
    assert result["runner"] == "command"
    assert result["status"] == "completed"
    assert result["draft"] == "Draft for: the week (be brief)"
    assert result["usage"]["input_tokens"] == 42
    assert result["warnings"] == []


def test_the_matrix_shows_the_runner_and_its_hosts(make_kernel, tmp_path):
    kernel = make_kernel(builtins=True, digest=digest())
    code, info = hz(kernel, "system.info")
    assert code == 0
    assert isinstance(info, dict)
    assert info["sections"]["system.capability"] == {
        "ai.access test → ai-access:read": "claude-code → api.anthropic.com",
        "digest → agent-runner:read": "claude-code → api.anthropic.com",
        "document read → documents:read": "optional: not connected: no adapter bound",
        "heinzel calendar-named → calendar:read": "optional: not connected: no adapter bound",
        "heinzel calendar-beside → calendar:read": "optional: not connected: no adapter bound",
        "heinzel files-find → files:read": "optional: not connected: no adapter bound",
        "heinzel files-named → files:read": "optional: not connected: no adapter bound",
        "heinzel files-content → files:read": "optional: not connected: no adapter bound",
        "mail new → mail:read": "optional: not connected: no adapter bound",
        "mail show → mail:read": "optional: not connected: no adapter bound",
        "mail whom → mail:read": "optional: not connected: no adapter bound",
        "mail post-answer → mail:read,write": "optional: not connected: no adapter bound",
        "mail answer-in-sent → mail:read": "optional: not connected: no adapter bound",
        "document search → documents:read": "optional: not connected: no adapter bound",
        "org agenda → calendar:read": "optional: not connected: no adapter bound",
        "org calendar-contract → calendar:read": "optional: not connected: no adapter bound",
        "org meetings → calendar:read": "optional: not connected: no adapter bound",
        "org calendar → calendar:read": "optional: not connected: no adapter bound",
        "org calendar-selection → calendar:read": "optional: not connected: no adapter bound",
        "org attention-events → calendar:read": "optional: not connected: no adapter bound",
        "org reminder-agenda → calendar:read": "optional: not connected: no adapter bound",
        "org invitation-events → calendar:read": "optional: not connected: no adapter bound",
        "org invitation-event → calendar:read": "optional: not connected: no adapter bound",
        "org attention-send → mail:write": "optional: not connected: no adapter bound",
        "org attention-move → calendar:write": "optional: not connected: no adapter bound",
        "org attention-respond → calendar:write": "optional: not connected: no adapter bound",
        "org calendar-answer → calendar:write": "optional: not connected: no adapter bound",
        "org calendars → calendar:read": "optional: not connected: no adapter bound",
        "org coming → calendar:read": "optional: not connected: no adapter bound",
        "org free → calendar:read": "optional: not connected: no adapter bound",
        "suggest send → tracker:write": "optional: not connected: no tracker is chosen for Suggest a change",
        "suggest list → tracker:read": "optional: not connected: no tracker is chosen for Suggest a change",
        "suggest look → tracker:read": "optional: not connected: no tracker is chosen for Suggest a change",
        "system.runner ask → agent-runner:read": "claude-code → api.anthropic.com",
        "system.runner.chat send → agent-runner:read": "claude-code → api.anthropic.com",
        "tracker list → tracker:read": "optional: not connected: no adapter bound",
        "tracker show → tracker:read": "optional: not connected: no adapter bound",
        "tracker file → tracker:write": "optional: not connected: no adapter bound",
        "tracker note → tracker:read,write": "optional: not connected: no adapter bound",
    }
    kernel = make_kernel(builtins=True, digest=digest(), config=command_config(tmp_path))
    assert hz(kernel, "system.info")[1]["sections"]["system.capability"] == {  # type: ignore[index]
        "ai.access test → ai-access:read": "claude-code → api.anthropic.com",
        "digest → agent-runner:read": "command → unknown (configured)",
        "document read → documents:read": "optional: not connected: no adapter bound",
        "heinzel calendar-named → calendar:read": "optional: not connected: no adapter bound",
        "heinzel calendar-beside → calendar:read": "optional: not connected: no adapter bound",
        "heinzel files-find → files:read": "optional: not connected: no adapter bound",
        "heinzel files-named → files:read": "optional: not connected: no adapter bound",
        "heinzel files-content → files:read": "optional: not connected: no adapter bound",
        "mail new → mail:read": "optional: not connected: no adapter bound",
        "mail show → mail:read": "optional: not connected: no adapter bound",
        "mail whom → mail:read": "optional: not connected: no adapter bound",
        "mail post-answer → mail:read,write": "optional: not connected: no adapter bound",
        "mail answer-in-sent → mail:read": "optional: not connected: no adapter bound",
        "document search → documents:read": "optional: not connected: no adapter bound",
        "org agenda → calendar:read": "optional: not connected: no adapter bound",
        "org calendar-contract → calendar:read": "optional: not connected: no adapter bound",
        "org meetings → calendar:read": "optional: not connected: no adapter bound",
        "org calendar → calendar:read": "optional: not connected: no adapter bound",
        "org calendar-selection → calendar:read": "optional: not connected: no adapter bound",
        "org attention-events → calendar:read": "optional: not connected: no adapter bound",
        "org reminder-agenda → calendar:read": "optional: not connected: no adapter bound",
        "org invitation-events → calendar:read": "optional: not connected: no adapter bound",
        "org invitation-event → calendar:read": "optional: not connected: no adapter bound",
        "org attention-send → mail:write": "optional: not connected: no adapter bound",
        "org attention-move → calendar:write": "optional: not connected: no adapter bound",
        "org attention-respond → calendar:write": "optional: not connected: no adapter bound",
        "org calendar-answer → calendar:write": "optional: not connected: no adapter bound",
        "org calendars → calendar:read": "optional: not connected: no adapter bound",
        "org coming → calendar:read": "optional: not connected: no adapter bound",
        "org free → calendar:read": "optional: not connected: no adapter bound",
        "suggest send → tracker:write": "optional: not connected: no tracker is chosen for Suggest a change",
        "suggest list → tracker:read": "optional: not connected: no tracker is chosen for Suggest a change",
        "suggest look → tracker:read": "optional: not connected: no tracker is chosen for Suggest a change",
        "system.runner ask → agent-runner:read": "command → unknown (configured)",
        "system.runner.chat send → agent-runner:read": "command → unknown (configured)",
        "tracker list → tracker:read": "optional: not connected: no adapter bound",
        "tracker show → tracker:read": "optional: not connected: no adapter bound",
        "tracker file → tracker:write": "optional: not connected: no adapter bound",
        "tracker note → tracker:read,write": "optional: not connected: no adapter bound",
    }


def runner_checks(kernel: Kernel) -> list[dict[str, str]]:
    code, report = hz(kernel, "system.doctor")
    assert code == 0
    assert isinstance(report, dict)
    return report["checks"]["system.runner"]


def test_doctor_says_when_the_command_runner_refuses_to_run(make_kernel, tmp_path):
    untrusted = command_config(tmp_path, command_enforces_read_only=False)
    kernel = make_kernel(builtins=True, digest=digest(), config=untrusted)
    [check] = runner_checks(kernel)
    assert check["status"] == "degraded"
    assert (
        check["detail"] == "it refuses to run: nothing records that the command restricts its agent to read-only tools"
    )
    code, output = hz(kernel, "digest.draft")
    assert code != 0
    assert "refuses to run" in str(output)
    [check] = runner_checks(make_kernel(builtins=True, digest=digest(), config=command_config(tmp_path)))
    assert check["status"] == "up"


def test_doctor_reports_a_missing_command(make_kernel, tmp_path):
    config = Config(files=(), data={"capabilities": {"agent_runner": "command"}})
    [check] = runner_checks(make_kernel(builtins=True, digest=digest(), config=config))
    assert (check["status"], check["detail"]) == ("degraded", "no command is configured")
    missing = Config(
        files=(),
        data={"capabilities": {"agent_runner": "command"}, "system": {"runner": {"command": ["no-such-agent-cli"]}}},
    )
    [check] = runner_checks(make_kernel(builtins=True, digest=digest(), config=missing))
    assert check["detail"] == "no-such-agent-cli not found"


def test_doctor_checks_the_claude_cli_the_core_s_chat_needs(make_kernel, tmp_path):
    """`hz system runner ask` (the web app's chat, ADR 0039) needs a runner, so the core always has one requirement."""
    config = Config(files=(), data={"system": {"runner": {"claude_executable": str(tmp_path / "no-claude")}}})
    [check] = runner_checks(make_kernel(builtins=True, config=config))
    assert check["status"] == "degraded"
    [check] = runner_checks(make_kernel(builtins=True, digest=digest(), config=config))
    assert check["status"] == "degraded"
    assert check["fix"].endswith("or bind the command runner: hz system config set capabilities.agent_runner command")
    assert check["fix"].startswith("Run `hz ai access list` to see other ways to reach an AI")
    fake = tmp_path / "claude"
    fake.write_text("#!/bin/sh\n", encoding="utf-8")
    fake.chmod(0o755)
    config = Config(files=(), data={"system": {"runner": {"claude_executable": str(fake)}}})
    [check, login] = runner_checks(make_kernel(builtins=True, digest=digest(), config=config))
    assert check["status"] == "up"
    assert (login["name"], login["status"]) == ("claude-code login", "up")
    assert login["detail"].startswith("unknown")  # a Claude Code without `auth status`


@pytest.mark.parametrize(
    "case", [("true", 0, "up", ""), ("false", 1, "degraded", "claude auth login")], ids=["logged-in", "logged-out"]
)
def test_doctor_asks_claude_code_whether_it_is_logged_in_without_calling_a_model(make_kernel, tmp_path, case):
    logged_in, exit_code, status, fix = case
    calls = tmp_path / "calls"
    fake = tmp_path / "claude"
    fake.write_text(
        f'#!/bin/sh\necho "$@" >> {calls}\necho \'{{"loggedIn": {logged_in}, "authMethod": "none"}}\'\n'
        f"exit {exit_code}\n",
        encoding="utf-8",
    )
    fake.chmod(0o755)
    config = Config(files=(), data={"system": {"runner": {"claude_executable": str(fake)}}})
    [_, login] = runner_checks(make_kernel(builtins=True, config=config))
    assert (login["status"], login["fix"]) == (status, fix)
    # Asked by the runner's check and by AI access's, and nothing else: nothing that would spend money.
    assert set(calls.read_text(encoding="utf-8").splitlines()) == {"auth status --json"}


def test_doctor_is_quiet_about_runners_from_plugins(make_kernel):
    config = Config(files=(), data={"capabilities": {"agent_runner": "acme"}})
    [check] = runner_checks(make_kernel(builtins=True, digest=digest(), config=config))
    assert (check["status"], check["detail"]) == ("up", "agent-runner is bound to acme")


def test_doctor_reports_codex_when_it_is_the_bound_runner_but_not_installed(make_kernel, tmp_path):
    config = Config(
        files=(),
        data={
            "capabilities": {"agent_runner": "codex"},
            "system": {"runner": {"codex_executable": str(tmp_path / "no-codex")}},
        },
    )
    [check] = runner_checks(make_kernel(builtins=True, digest=digest(), config=config))
    assert (check["name"], check["status"]) == ("codex", "degraded")
    assert "is not on PATH" in check["detail"]
    assert check["fix"].startswith("Install Codex")


def test_ask_refuses_a_blank_prompt_before_any_runner_work(make_kernel, tmp_path):
    kernel = make_kernel(builtins=True, config=command_config(tmp_path))
    result = operate("cli", kernel, "system.runner.ask", prompt="   ")
    assert result.status != 0
    assert "the prompt is empty" in result.detail
