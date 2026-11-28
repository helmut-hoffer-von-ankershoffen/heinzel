"""hz installs its stdio entry into a coding harness at user level by default, and removes only what it wrote (4pih.1).

Every test runs in a fictional home: nothing here reads or writes this machine's own harness configuration.
"""

import json
import sys
import tomllib
from pathlib import Path

import pytest

from heinzel.heads.mcp import _harness_check as harness
from heinzel.heads.mcp import _harness_install as install
from heinzel.heads.mcp._standard_project import StandardClient
from heinzel.kernel import HeinzelError

pytestmark = pytest.mark.unit

ENTRY = {"command": sys.executable, "args": ["-m", "heinzel", "system", "serve", "mcp"]}
CLIENTS = [StandardClient.CLAUDE, StandardClient.CODEX, StandardClient.CURSOR]


@pytest.fixture
def home(tmp_path, monkeypatch):
    home = tmp_path / "fictional-home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.delenv("CODEX_HOME", raising=False)
    monkeypatch.setenv("HZ_CONFIG_HOME", str(tmp_path / "hz-config"))
    return home


def servers(client: StandardClient, path: Path) -> dict:
    if client is StandardClient.CODEX:
        return tomllib.loads(path.read_text())["mcp_servers"]
    return json.loads(path.read_text())["mcpServers"]


@pytest.mark.parametrize("client", CLIENTS)
def test_install_defaults_to_user_level_and_creates_a_private_file(home, client):
    change = install.plan(client)
    assert (change.scope, change.action, change.path) == (harness.Scope.USER, "create", harness.user_path(client))
    result = install.install(client, confirm=change.digest)
    assert (result.path, result.configuration) == (harness.user_path(client), "matching")
    assert result.path.stat().st_mode & 0o777 == 0o600
    assert servers(client, result.path) == {"heinzel": ENTRY}
    assert harness.check(client).configuration == "matching"


@pytest.mark.parametrize("client", CLIENTS)
def test_install_adds_hz_to_a_file_with_other_servers_and_keeps_them_and_a_backup(home, client):
    path = harness.user_path(client)
    path.parent.mkdir(parents=True, exist_ok=True)
    if client is StandardClient.CODEX:
        original = 'model = "o5"\n\n[mcp_servers.other]\ncommand = "other"\nargs = []\n'
    else:
        original = json.dumps({"projects": {"/x": {"a": 1}}, "mcpServers": {"other": {"command": "other"}}}, indent=2)
    path.write_text(original)
    path.chmod(0o644)
    change = install.plan(client)
    assert change.action == "add"
    install.install(client, confirm=change.digest)
    found = servers(client, path)
    assert found["heinzel"] == ENTRY
    assert "other" in found
    assert path.stat().st_mode & 0o777 == 0o644  # the file keeps its mode
    assert (path.parent / f"{path.name}.hz-backup").read_text() == original
    if client is StandardClient.CODEX:
        assert tomllib.loads(path.read_text())["model"] == "o5"
    else:
        assert json.loads(path.read_text())["projects"] == {"/x": {"a": 1}}


def test_install_needs_the_confirmation_of_the_exact_plan(home):
    path = harness.user_path(StandardClient.CLAUDE)
    path.write_text("{}")
    change = install.plan(StandardClient.CLAUDE)
    with pytest.raises(HeinzelError, match="confirm"):
        install.install(StandardClient.CLAUDE, confirm=None)
    path.write_text('{"mcpServers": {}}')  # the harness wrote meanwhile: the plan is stale
    with pytest.raises(HeinzelError, match="changed"):
        install.install(StandardClient.CLAUDE, confirm=change.digest)
    assert path.read_text() == '{"mcpServers": {}}'


def test_an_installed_entry_is_matching_and_installing_again_changes_nothing(home):
    install.install(StandardClient.CURSOR, confirm=install.plan(StandardClient.CURSOR).digest)
    path = harness.user_path(StandardClient.CURSOR)
    before = path.read_bytes(), path.stat().st_mtime_ns
    change = install.plan(StandardClient.CURSOR)
    assert change.action == "none"
    assert install.install(StandardClient.CURSOR, confirm=change.digest).configuration == "matching"
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


@pytest.mark.parametrize("client", CLIENTS)
def test_a_different_heinzel_entry_is_never_overwritten(home, client):
    path = harness.user_path(client)
    path.parent.mkdir(parents=True, exist_ok=True)
    if client is StandardClient.CODEX:
        path.write_text('[mcp_servers.heinzel]\ncommand = "/elsewhere/hz"\nargs = []\n')
    else:
        path.write_text(json.dumps({"mcpServers": {"heinzel": {"command": "/elsewhere/hz"}}}))
    before = path.read_bytes()
    with pytest.raises(HeinzelError, match="already has a different `heinzel`"):
        install.plan(client)
    assert path.read_bytes() == before


def test_an_unparsable_or_linked_file_is_refused_untouched(home, tmp_path):
    path = harness.user_path(StandardClient.CLAUDE)
    path.write_text("{not json")
    with pytest.raises(HeinzelError, match="isn't valid"):
        install.plan(StandardClient.CLAUDE)
    assert path.read_text() == "{not json"
    path.unlink()
    target = tmp_path / "elsewhere.json"
    target.write_text("{}")
    path.symlink_to(target)
    with pytest.raises(HeinzelError, match="link"):
        install.plan(StandardClient.CLAUDE)
    assert target.read_text() == "{}"


@pytest.mark.parametrize("client", CLIENTS)
def test_uninstall_removes_only_the_entry_hz_wrote_and_keeps_everything_else(home, client):
    path = harness.user_path(client)
    path.parent.mkdir(parents=True, exist_ok=True)
    if client is StandardClient.CODEX:
        path.write_text('[mcp_servers.other]\ncommand = "other"\nargs = []\n')
    else:
        path.write_text(json.dumps({"theme": "dark", "mcpServers": {"other": {"command": "other"}}}))
    install.install(client, confirm=install.plan(client).digest)
    result = harness.uninstall(client)
    assert result.configuration == "missing"
    assert set(servers(client, path)) == {"other"}


def test_uninstall_without_hz_s_receipt_leaves_a_shared_file_alone(home):
    path = harness.user_path(StandardClient.CLAUDE)
    path.write_text(json.dumps({"theme": "dark", "mcpServers": {"heinzel": ENTRY}}))
    before = path.read_bytes()
    with pytest.raises(HeinzelError, match="remove the `heinzel` server there yourself"):
        harness.uninstall(StandardClient.CLAUDE)
    assert path.read_bytes() == before


def test_uninstall_leaves_an_entry_someone_changed_after_hz_wrote_it(home):
    install.install(StandardClient.CLAUDE, confirm=install.plan(StandardClient.CLAUDE).digest)
    path = harness.user_path(StandardClient.CLAUDE)
    document = json.loads(path.read_text())
    document["theme"] = "dark"
    document["mcpServers"]["heinzel"]["env"] = {"X": "1"}
    path.write_text(json.dumps(document))
    with pytest.raises(HeinzelError, match="yourself"):
        harness.uninstall(StandardClient.CLAUDE)
    assert json.loads(path.read_text())["mcpServers"]["heinzel"]["env"] == {"X": "1"}


def test_the_receipt_is_private_and_holds_no_file_contents(home, tmp_path):
    install.install(StandardClient.CLAUDE, confirm=install.plan(StandardClient.CLAUDE).digest)
    receipt = tmp_path / "hz-config" / install.RECEIPT
    assert receipt.stat().st_mode & 0o777 == 0o600
    assert "projects" not in receipt.read_text()
    assert str(harness.user_path(StandardClient.CLAUDE)) in json.loads(receipt.read_text())


def test_codex_home_is_honoured(home, tmp_path, monkeypatch):
    elsewhere = tmp_path / "codex-home"
    monkeypatch.setenv("CODEX_HOME", str(elsewhere))
    result = install.install(StandardClient.CODEX, confirm=install.plan(StandardClient.CODEX).digest)
    assert result.path == elsewhere / "config.toml"
    assert oct(elsewhere.stat().st_mode & 0o777) == oct(0o700)


def test_project_scope_creates_only_a_new_file(home, tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    change = install.plan(StandardClient.CLAUDE, harness.Scope.PROJECT, project)
    assert change.action == "create"
    install.install(StandardClient.CLAUDE, harness.Scope.PROJECT, project, confirm=change.digest)
    assert servers(StandardClient.CLAUDE, project / ".mcp.json") == {"heinzel": ENTRY}


def test_the_cli_shows_the_change_then_writes_it_only_with_its_digest(home, make_kernel):
    from heinzel.testing.transports import CliHarness

    cli = CliHarness(make_kernel(builtins=True))
    words = ["system", "serve", "mcp-install", "--client", "claude"]
    shown = cli.invoke(words)
    assert shown.exit_code == 0, shown.output
    change = json.loads(shown.stdout)
    assert {key: change[key] for key in ("client", "scope", "path", "action", "server", "entry")} == {
        "client": "claude",
        "scope": "user",
        "path": str(home / ".claude.json"),
        "action": "create",
        "server": "heinzel",
        "entry": ENTRY,
    }
    assert not (home / ".claude.json").exists()
    wrong = cli.invoke([*words, "--confirm", "sha256:0"])
    assert wrong.exit_code == 1
    assert not (home / ".claude.json").exists()
    done = cli.invoke([*words, "--confirm", change["confirm"]])
    assert done.exit_code == 0, done.output
    assert json.loads(done.stdout)["configuration"] == "matching"
