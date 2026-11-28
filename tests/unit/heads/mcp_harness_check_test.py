"""The harness check reads only and says missing, matching or conflicting; removal takes only hz's own file (4pih.1)."""

import json
import sys
from pathlib import Path

import pytest

from heinzel.heads.mcp import _harness_check as harness
from heinzel.heads.mcp._standard_project import StandardClient, install_project
from heinzel.kernel import HeinzelError
from heinzel.testing.transports import CliHarness

pytestmark = pytest.mark.unit

ENTRY = {"command": sys.executable, "args": ["-m", "heinzel", "system", "serve", "mcp"]}
CLIENTS = [StandardClient.CLAUDE, StandardClient.CODEX, StandardClient.CURSOR]


@pytest.fixture
def home(tmp_path, monkeypatch):
    home = tmp_path / "fictional-home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    return home


@pytest.fixture
def project(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    return project


def proof(path: Path) -> tuple[bytes, int, int, int]:
    info = path.stat()
    return path.read_bytes(), info.st_mtime_ns, info.st_ino, info.st_mode


def test_user_scope_is_the_default_and_reads_the_fixed_per_client_file(home):
    assert harness.check(StandardClient.CLAUDE).path == home / ".claude.json"
    assert harness.check(StandardClient.CODEX).path == home / ".codex" / "config.toml"
    assert harness.check(StandardClient.CURSOR).path == home / ".cursor" / "mcp.json"
    assert {harness.check(client).configuration for client in CLIENTS} == {"missing"}
    assert list(home.iterdir()) == []


@pytest.mark.parametrize("client", CLIENTS)
def test_what_mcp_install_project_wrote_matches_without_changing_it(home, project, client):
    path = install_project(client, project)
    before = proof(path)
    result = harness.check(client, harness.Scope.PROJECT, project)
    assert (result.path, result.configuration) == (path, "matching")
    assert proof(path) == before


def test_claude_user_entry_with_type_and_empty_env_matches(home):
    (home / ".claude.json").write_text(
        json.dumps({"projects": {"x": {}}, "mcpServers": {"heinzel": {"type": "stdio", **ENTRY, "env": {}}}})
    )
    assert harness.check(StandardClient.CLAUDE).configuration == "matching"


@pytest.mark.parametrize(
    "entry",
    [
        {**ENTRY, "command": "/usr/bin/python3-elsewhere"},
        {**ENTRY, "args": ["-m", "heinzel", "system", "serve", "mcp", "--expose"]},
        {**ENTRY, "env": {"HZ_TOKEN": "x"}},
        {"type": "http", "url": "http://127.0.0.1:8737/mcp"},
        "not a table",
    ],
)
def test_another_heinzel_entry_conflicts_and_stays_unchanged(home, entry):
    path = home / ".claude.json"
    path.write_text(json.dumps({"mcpServers": {"heinzel": entry}}))
    before = proof(path)
    assert harness.check(StandardClient.CLAUDE).configuration == "conflicting"
    assert proof(path) == before


def test_other_servers_only_are_missing_and_unparseable_files_conflict(home):
    path = home / ".cursor" / "mcp.json"
    path.parent.mkdir()
    path.write_text('{"mcpServers": {"other": {"command": "x"}}}')
    assert harness.check(StandardClient.CURSOR).configuration == "missing"
    path.write_text("{not json")
    assert harness.check(StandardClient.CURSOR).configuration == "conflicting"


def test_codex_home_is_respected(home, tmp_path, monkeypatch):
    codex = tmp_path / "codex-home"
    codex.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(codex))
    (codex / "config.toml").write_text(f'[mcp_servers.heinzel]\ncommand = "{sys.executable}"\n' + 'args = ["x"]\n')
    result = harness.check(StandardClient.CODEX)
    assert (result.path, result.configuration) == (codex / "config.toml", "conflicting")


def test_a_final_symlink_is_never_followed(home, tmp_path):
    target = tmp_path / "elsewhere.json"
    target.write_text(json.dumps({"mcpServers": {"heinzel": ENTRY}}))
    (home / ".claude.json").symlink_to(target)
    with pytest.raises(HeinzelError, match="does not follow"):
        harness.check(StandardClient.CLAUDE)


def test_an_oversized_file_is_not_read(home, monkeypatch):
    monkeypatch.setattr(harness, "MAX_BYTES", 16)
    (home / ".claude.json").write_text(json.dumps({"mcpServers": {"heinzel": ENTRY}}))
    with pytest.raises(HeinzelError, match="does not read it"):
        harness.check(StandardClient.CLAUDE)


def test_unsafe_project_roots_are_refused(home, project, tmp_path):
    with pytest.raises(HeinzelError, match="other than your home"):
        harness.check(StandardClient.CLAUDE, harness.Scope.PROJECT, home)
    link = tmp_path / "link"
    link.symlink_to(project)
    with pytest.raises(HeinzelError, match="not a link"):
        harness.check(StandardClient.CLAUDE, harness.Scope.PROJECT, link)
    with pytest.raises(HeinzelError, match="changed"):
        harness.check(StandardClient.CLAUDE, harness.Scope.PROJECT, project, expected_identity=(0, 0))
    with pytest.raises(HeinzelError, match="needs --project"):
        harness.check(StandardClient.CLAUDE, harness.Scope.PROJECT)
    with pytest.raises(HeinzelError, match="--scope project only"):
        harness.check(StandardClient.CLAUDE, harness.Scope.USER, project)


@pytest.mark.parametrize("client", CLIENTS)
def test_uninstall_removes_exactly_what_hz_wrote(home, project, client):
    path = install_project(client, project)
    result = harness.uninstall(client, harness.Scope.PROJECT, project)
    assert (result.path, result.configuration) == (path, "missing")
    assert not path.exists()
    assert harness.uninstall(client, harness.Scope.PROJECT, project).configuration == "missing"


def test_uninstall_never_rewrites_a_shared_file(home):
    path = home / ".claude.json"
    path.write_text(json.dumps({"projects": {}, "mcpServers": {"heinzel": ENTRY}}))
    before = proof(path)
    with pytest.raises(HeinzelError, match="remove the `heinzel` server there yourself"):
        harness.uninstall(StandardClient.CLAUDE)
    assert proof(path) == before


def test_cli_contract(make_kernel, home, project):
    cli = CliHarness(make_kernel(builtins=True))
    install_project(StandardClient.CURSOR, project)
    words = ["system", "serve", "mcp-check-project", "--client", "cursor"]
    user = cli.invoke(words)
    assert user.exit_code == 0, user.output
    assert json.loads(user.stdout) == {
        "client": "cursor",
        "scope": "user",
        "path": str(home / ".cursor" / "mcp.json"),
        "configuration": "missing",
    }
    checked = cli.invoke([*words, "--scope", "project", "--project", str(project)])
    assert json.loads(checked.stdout)["configuration"] == "matching"
    removed = cli.invoke(
        [
            "system",
            "serve",
            "mcp-uninstall-project",
            "--client",
            "cursor",
            "--scope",
            "project",
            "--project",
            str(project),
        ]
    )
    assert json.loads(removed.stdout)["configuration"] == "missing"
    refused = cli.invoke([*words, "--scope", "project", "--project", str(home)])
    assert refused.exit_code == 1
    assert "Can't check" in refused.output
    assert list(home.iterdir()) == []
