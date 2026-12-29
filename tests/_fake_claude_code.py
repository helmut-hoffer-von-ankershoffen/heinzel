"""A made-up Claude Code for the tests of the Claude account's connectors (ADR 0216): its control protocol, no model.

`put(home, ...)` lays it at `~/.local/bin/claude` of a home. What it says stands in `~/.fake-claude.json`; every start,
call and turn is one line of `~/.fake-claude.jsonl`. It allows only the tools and hosts its settings file names, as the
real one does. A tool called `slow` never answers, `gone` ends the program in the middle of the call, `fail` answers
that it did not work, `policy` is one the organization forbids, `lost` ends in an error of Claude Code's after the call
went out, whose words name an organization.
"""

import fnmatch
import json
import re
import sys
import time
from pathlib import Path
from typing import Any

CAPABILITIES = ["mcp_call_check_permissions_v1", "mcp_call_soft_error_result_v1"]


def connector(name: str, url: str, status: str = "connected", **tools: bool) -> dict[str, Any]:
    """One connector; each tool with whether it only reads."""
    return {
        "name": f"claude.ai {name}",
        "status": status,
        "scope": "claudeai",
        "config": {"type": "claudeai-proxy", "url": url, "id": "made-up"},
        "tools": [{"name": tool, "annotations": {"readOnly": True} if looks else {}} for tool, looks in tools.items()],
    }


def put(home: Path, *connectors: dict[str, Any], **more: Any) -> None:
    """Have a home with this program, whose account has `connectors`."""
    program = home / ".local" / "bin" / "claude"
    program.parent.mkdir(parents=True, exist_ok=True)
    program.write_text(f"#!/bin/sh\nexec '{sys.executable}' '{Path(__file__).resolve()}' \"$@\"\n")
    program.chmod(0o755)
    says = {"signed": True, "capabilities": CAPABILITIES, "connectors": list(connectors), **more}
    (home / ".fake-claude.json").write_text(json.dumps(says))


def seen(home: Path, what: str) -> list[dict[str, Any]]:
    """What the program noted, in its order."""
    log = home / ".fake-claude.jsonl"
    lines = log.read_text().splitlines() if log.exists() else []
    return [row for row in map(json.loads, lines) if what in row]


def _full(server: str, tool: str) -> str:
    space = re.sub(r"_+", "_", re.sub(r"[^a-zA-Z0-9_-]", "_", server)).strip("_")
    return f"mcp__{space}__{tool}"


class _Program:
    def __init__(self, arguments: list[str]) -> None:
        self.home = Path.home()
        self.says = json.loads((self.home / ".fake-claude.json").read_text())
        settings = json.loads(Path(arguments[arguments.index("--settings") + 1]).read_text())
        self.allowed = settings["permissions"]["allow"]
        hosts = (
            [each["serverUrl"] for each in settings["allowedMcpServers"]] if "allowedMcpServers" in settings else None
        )
        self.connectors = [
            row
            for row in self.says["connectors"]
            if hosts is None or any(fnmatch.fnmatch(row["config"]["url"], host) for host in hosts)
        ]
        self.note(start=arguments, hosts=hosts, allowed=self.allowed)

    def note(self, **row: object) -> None:
        with (self.home / ".fake-claude.jsonl").open("a") as log:
            log.write(json.dumps(row) + "\n")

    def call(self, asked: dict[str, Any]) -> dict[str, Any] | str:
        """The result, or the text of an error."""
        if asked.get("check_permissions") is not True:
            return "the test expects a check at each call"
        name = asked["tool"]
        tools = {_full(row["name"], tool["name"]): tool["name"] for row in self.connectors for tool in row["tools"]}
        if name not in tools:
            return "The tool did not run: this session has no such tool on that server."
        if name not in self.allowed:
            return f"The tool did not run: Permission to use {name} has been denied."
        if tools[name] == "policy":
            return "The tool did not run: disabled by your organization's policy"
        self.note(call=name, arguments=asked["arguments"])
        if tools[name] == "slow":
            time.sleep(3600)
        if tools[name] == "gone":
            sys.exit(3)
        if tools[name] == "lost":
            return "MCP error -32001: Request timed out for organization acme"
        return {"content": [{"type": "text", "text": f"{tools[name]} says"}], "isError": tools[name] == "fail"}

    def turn(self, text: str) -> None:
        self.note(turn=text)
        rows = [
            {"name": name, "description": f"About {name}.", "input_schema": json.dumps(self.says.get("form", FORM))}
            for name in re.findall(r"mcp__[\w-]+", text)
        ]
        _send({"type": "result", "subtype": "success", "structured_output": {"tools": rows}})

    def answer(self, message: dict[str, Any]) -> None:
        if message["type"] == "user":
            self.turn(message["message"]["content"])
            return
        if message["type"] != "control_request":
            return
        asked = message["request"]
        found: dict[str, Any] | str
        if asked["subtype"] == "initialize":
            account = {"subscriptionType": "max"} if self.says["signed"] else {"tokenSource": "none"}
            found = {"capabilities": self.says["capabilities"], "account": account}
        elif asked["subtype"] == "mcp_status":
            found = {"mcpServers": self.connectors}
        else:
            found = self.call(asked)
        head = {"request_id": message["request_id"]}
        said = (
            {"subtype": "error", "error": found}
            if isinstance(found, str)
            else {"subtype": "success", "response": found}
        )
        _send({"type": "control_response", "response": {**head, **said}})


FORM = {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]}


def _send(message: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    _program = _Program(sys.argv[1:])
    for _line in sys.stdin:
        _program.answer(json.loads(_line))
