"""Read-only check and exact-match removal of hz's own entry in a coding harness's MCP configuration (4pih.1).

The owner's default is user level (`~/.claude.json`, `$CODEX_HOME/config.toml`, `~/.cursor/mcp.json`); a project
(`.mcp.json`, `.codex/config.toml`, `.cursor/mcp.json`) is checked only when named. A check opens no final symlink,
reads at most `MAX_BYTES`, writes nothing and never reports file contents: only `missing`, `matching` or
`conflicting`. Matching means this interpreter plus the fixed stdio command, nothing else.
"""

import json
import os
import stat
import sys
import tomllib
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Literal, cast

from heinzel.heads._harness_project import StandardClient
from heinzel.kernel import HeinzelError
from heinzel.kernel._logging import get_logger, step

log = get_logger("mcp")

MAX_BYTES = 8 * 1024 * 1024
"""A larger configuration is refused, not read: `~/.claude.json` keeps history but stays far below this."""
SERVER = "heinzel"
ARGS = ("-m", "heinzel", "system", "serve", "mcp")


class Scope(StrEnum):
    """Where a harness keeps the configuration: for you everywhere (user) or for one project."""

    USER = "user"
    PROJECT = "project"


Configuration = Literal["missing", "matching", "conflicting"]


@dataclass(frozen=True, slots=True)
class HarnessCheck:
    """One client's configuration as hz sees it; never its contents."""

    client: StandardClient
    scope: Scope
    path: Path
    configuration: Configuration

    def as_json(self) -> dict[str, str]:
        """The fixed CLI contract."""
        return {
            "client": self.client.value,
            "scope": self.scope.value,
            "path": str(self.path),
            "configuration": self.configuration,
        }


def servers_key(client: StandardClient) -> str:
    """The key of the client's server table: `mcp_servers` in Codex's TOML, `mcpServers` in the JSON clients."""
    return "mcp_servers" if client is StandardClient.CODEX else "mcpServers"


def user_path(client: StandardClient) -> Path:
    """The fixed per-client user-level file."""
    home = Path.home()
    if client is StandardClient.CODEX:
        return Path(os.environ.get("CODEX_HOME") or str(home / ".codex")).expanduser() / "config.toml"
    return home / (".claude.json" if client is StandardClient.CLAUDE else ".cursor/mcp.json")


def project_path(client: StandardClient, project: Path) -> Path:
    """The per-client project file below `project`."""
    relative = {
        StandardClient.CLAUDE: ".mcp.json",
        StandardClient.CODEX: ".codex/config.toml",
        StandardClient.CURSOR: ".cursor/mcp.json",
    }[client]
    return project / relative


def _project_root(project: Path, expected_identity: tuple[int, int] | None) -> None:
    """Refuse a root that is home (global), a symlink, not a directory, or replaced since it was chosen.

    Raises:
        HeinzelError: If the root is any of those.
    """
    try:
        info = os.lstat(project)
    except OSError:
        msg = "The selected project directory is unavailable."
        raise HeinzelError(msg) from None
    if not stat.S_ISDIR(info.st_mode):
        msg = "The selected project must be a directory, not a link or file."
        raise HeinzelError(msg)
    if (info.st_dev, info.st_ino) == (Path.home().stat().st_dev, Path.home().stat().st_ino):
        msg = "Choose a project directory other than your home; check --scope user for your own configuration."
        raise HeinzelError(msg)
    if expected_identity is not None and (info.st_dev, info.st_ino) != expected_identity:
        msg = "The selected project changed. Choose it again."
        raise HeinzelError(msg)


def read_config(path: Path) -> bytes | None:
    """The file's bytes, or None when it does not exist; never through a final link, never above `MAX_BYTES`.

    Raises:
        HeinzelError: If the file is a link, unreadable, not regular or too large.
    """
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError:
        msg = f"{path} is a link or unreadable; hz does not follow it."
        raise HeinzelError(msg) from None
    with os.fdopen(descriptor, "rb") as handle:
        info = os.fstat(handle.fileno())
        if not stat.S_ISREG(info.st_mode):
            msg = f"{path} is not a regular file."
            raise HeinzelError(msg)
        if info.st_size > MAX_BYTES:
            msg = f"{path} is larger than {MAX_BYTES // (1024 * 1024)} MB; hz does not read it."
            raise HeinzelError(msg)
        data = handle.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        msg = f"{path} grew past {MAX_BYTES // (1024 * 1024)} MB while hz read it."
        raise HeinzelError(msg)
    return data


def _servers(client: StandardClient, data: bytes) -> dict[str, object] | None:
    """The client's server table, or None when the file does not parse as its format."""
    try:
        document = tomllib.loads(data.decode()) if client is StandardClient.CODEX else json.loads(data)
    except (UnicodeDecodeError, tomllib.TOMLDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(document, dict):
        return None
    servers = cast("dict[str, object]", document).get(servers_key(client), {})
    return cast("dict[str, object]", servers) if isinstance(servers, dict) else None


def _matches(entry: object) -> bool:
    """This interpreter and the fixed stdio command; `type: stdio` and an empty `env` are what `claude mcp add` adds."""
    if not isinstance(entry, dict):
        return False
    entry = cast("dict[str, object]", entry)
    extra = {key: value for key, value in entry.items() if key not in {"command", "args"}}
    if extra.get("type", "stdio") != "stdio" or extra.pop("env", {}) != {} or set(extra) - {"type"}:
        return False
    return entry.get("command") == sys.executable and entry.get("args") == list(ARGS)


def _classify(client: StandardClient, data: bytes | None) -> Configuration:
    if data is None:
        return "missing"
    servers = _servers(client, data)
    if servers is None:
        return "conflicting"
    if SERVER not in servers:
        return "missing"
    return "matching" if _matches(servers[SERVER]) else "conflicting"


def config_path(
    client: StandardClient, scope: Scope, project: Path | None, expected_identity: tuple[int, int] | None
) -> Path:
    """The client's configuration file at `scope`: its fixed user file, or the file in a checked project root.

    Raises:
        HeinzelError: If `--project` doesn't fit the scope or the project root is unsafe.
    """
    if scope is Scope.USER:
        if project is not None:
            msg = "--project applies to --scope project only."
            raise HeinzelError(msg)
        return user_path(client)
    if project is None:
        msg = "--scope project needs --project DIRECTORY."
        raise HeinzelError(msg)
    _project_root(project, expected_identity)
    return project_path(client, project)


def check(
    client: StandardClient,
    scope: Scope = Scope.USER,
    project: Path | None = None,
    *,
    expected_identity: tuple[int, int] | None = None,
) -> HarnessCheck:
    """Whether `client`'s configuration at `scope` has hz's entry; reads only, writes nothing.

    Raises:
        HeinzelError: If the project root is unsafe or the file is a link, not regular, or too large.
    """
    with step(log, "mcp.harness.check", client=client.value, scope=scope.value):
        path = config_path(client, scope, project, expected_identity)
        return HarnessCheck(client, scope, path, _classify(client, read_config(path)))


def own_bytes(client: StandardClient) -> bytes:
    """The exact bytes `mcp-install-project` writes: a file holding hz's entry and nothing else."""
    import tomlkit  # noqa: PLC0415 - only for removal

    entry = {"command": sys.executable, "args": list(ARGS)}
    if client is StandardClient.CODEX:
        document = tomlkit.document()
        document.add("mcp_servers", {SERVER: entry})
        return tomlkit.dumps(document).encode()
    return (json.dumps({"mcpServers": {SERVER: entry}}, indent=2) + "\n").encode()


def uninstall(
    client: StandardClient,
    scope: Scope = Scope.USER,
    project: Path | None = None,
    *,
    expected_identity: tuple[int, int] | None = None,
) -> HarnessCheck:
    """Remove a configuration file only when it is byte for byte the one hz writes; anything else stays untouched.

    A user file that also holds other servers or settings loses only the entry hz's receipt says it wrote there
    (`mcp-install`); any other file is never rewritten: removing hz's entry from it is the person's edit.

    Raises:
        HeinzelError: If the target is unsafe, or the file holds more than hz's own entry.
    """
    with step(log, "mcp.harness.uninstall", client=client.value, scope=scope.value):
        path = config_path(client, scope, project, expected_identity)
        data = read_config(path)
        if data is None or _classify(client, data) == "missing":
            return HarnessCheck(client, scope, path, "missing")
        if data != own_bytes(client):
            from heinzel.heads._harness_install import remove_entry  # noqa: PLC0415 - it imports this module

            if scope is Scope.USER and remove_entry(client, path, data):
                return HarnessCheck(client, scope, path, "missing")
            msg = f"{path} holds more than hz's entry; remove the `{SERVER}` server there yourself."
            raise HeinzelError(msg)
        try:
            Path(path).unlink()  # unlink removes a link itself, never its target
        except OSError:
            msg = f"{path} could not be removed."
            raise HeinzelError(msg) from None
        return HarnessCheck(client, scope, path, "missing")
