"""hz installs its stdio entry into a coding harness: user level by default, project files only when new (ADR 0171).

`plan` says exactly what an install would change and gives the change a digest; `install` writes only with that digest,
so the person confirms one exact file state. At user level hz adds its `heinzel` server to the client's file and keeps
everything else: it backs the file up first (`<name>.hz-backup`), writes a temporary file beside it and replaces the
original in one step, and refuses when the file changed since the plan or holds another `heinzel` server. A receipt
in hz's configuration folder records which entry hz wrote where, so removal takes exactly that entry and nothing else.
Project files are only ever created (`install_project`), never rewritten.
"""

import contextlib
import hashlib
import json
import os
import secrets
import stat
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, cast

import tomlkit
from tomlkit.exceptions import ParseError

from heinzel.heads._harness_check import (
    ARGS,
    SERVER,
    HarnessCheck,
    Scope,
    check,
    config_path,
    own_bytes,
    read_config,
    servers_key,
)
from heinzel.heads._harness_project import StandardClient, install_project
from heinzel.kernel import HeinzelError, user_config_dir
from heinzel.kernel._logging import get_logger, step
from heinzel.services.core._durable_state import load

log = get_logger("mcp")

RECEIPT = "harness-installs.json"
BACKUP = ".hz-backup"
Action = Literal["create", "add", "none"]


def entry() -> dict[str, Any]:
    """Hz's stdio server entry: this interpreter and the fixed command, no environment, no token."""
    return {"command": sys.executable, "args": list(ARGS)}


def _digest(value: object) -> str:
    return "sha256:" + hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class HarnessChange:
    """What an install would do to one file: create it, add hz's entry, or nothing; and the digest that confirms it."""

    client: StandardClient
    scope: Scope
    path: Path
    action: Action
    digest: str

    def as_json(self) -> dict[str, object]:
        """The fixed contract: the file, the change and the exact entry, never the file's other contents."""
        return {
            "client": self.client.value,
            "scope": self.scope.value,
            "path": str(self.path),
            "action": self.action,
            "server": SERVER,
            "entry": entry(),
            "confirm": self.digest,
        }


def _parse(client: StandardClient, path: Path, data: bytes) -> Any:  # noqa: ANN401 - a JSON or TOML document
    try:
        return tomlkit.parse(data.decode()) if client is StandardClient.CODEX else json.loads(data)
    except (UnicodeDecodeError, ValueError, tomllib.TOMLDecodeError, ParseError):
        kind = "TOML" if client is StandardClient.CODEX else "JSON"
        msg = f"{path} isn't valid {kind}; hz doesn't rewrite it."
        raise HeinzelError(msg) from None


def plan(client: StandardClient, scope: Scope = Scope.USER, project: Path | None = None) -> HarnessChange:
    """What `install` would change; reads only.

    Raises:
        HeinzelError: If the target is unsafe or unreadable, isn't valid, holds another `heinzel` server, or is an
            existing project file.
    """
    path = config_path(client, scope, project, None)
    data = read_config(path)
    found = check(client, scope, project).configuration
    if found == "conflicting":
        if data is not None and scope is Scope.USER:
            _parse(client, path, data)
        msg = f"{path} already has a different `{SERVER}` server; hz leaves it. Remove it there to install hz's."
        raise HeinzelError(msg)
    if found == "matching":
        action: Action = "none"
    elif data is None:
        action = "create"
    elif scope is Scope.PROJECT:
        msg = f"{path} exists; hz only creates project files. Add the `{SERVER}` server there yourself."
        raise HeinzelError(msg)
    else:
        _parse(client, path, data)
        action = "add"
    state = hashlib.sha256(data).hexdigest() if data is not None else None
    digest = _digest([client.value, scope.value, str(path), action, state])
    return HarnessChange(client, scope, path, action, digest)


def install(
    client: StandardClient,
    scope: Scope = Scope.USER,
    project: Path | None = None,
    *,
    confirm: str | None,
) -> HarnessCheck:
    """Make the change `plan` described, only when `confirm` is its digest and the file is still as planned.

    Raises:
        HeinzelError: If there is no confirmation, the file changed since the plan, or the write fails.
    """
    with step(log, "mcp.harness.install", client=client.value, scope=scope.value):
        change = plan(client, scope, project)
        if confirm is None:
            msg = f"Confirm the change to {change.path} first: run again with --confirm {change.digest}."
            raise HeinzelError(msg)
        if confirm != change.digest:
            msg = f"{change.path} changed since the change was shown; look at it again."
            raise HeinzelError(msg)
        if change.action == "create" and scope is Scope.PROJECT:
            assert project is not None  # noqa: S101 - `plan` refused a project scope without one
            install_project(client, project)
        elif change.action == "create":
            _create(change.path, own_bytes(client))
        elif change.action == "add":
            _rewrite(client, change.path, add=True)
        if change.action != "none" and scope is Scope.USER:
            _record(change.path, client)
        return check(client, scope, project)


def _create(path: Path, data: bytes) -> None:
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
    except OSError:
        msg = f"{path} could not be created; it appeared meanwhile or its folder is unavailable."
        raise HeinzelError(msg) from None


def _rewrite(client: StandardClient, path: Path, *, add: bool) -> None:
    """Add or remove hz's entry, keeping the rest: backup first, then one atomic replace of an unchanged file.

    Raises:
        HeinzelError: If the file changed while hz wrote, or the write fails.
    """
    data = read_config(path)
    if data is None:
        msg = f"{path} is gone."
        raise HeinzelError(msg)
    before = os.lstat(path)
    document = _parse(client, path, data)
    if client is StandardClient.CODEX:
        servers = document.get("mcp_servers")
        if add:
            if servers is None:
                servers = tomlkit.table(is_super_table=True)
                document["mcp_servers"] = servers
            table = tomlkit.table()
            for key, value in entry().items():
                table[key] = value
            servers[SERVER] = table
        else:
            del servers[SERVER]
        text = tomlkit.dumps(document)
    else:
        servers = document.setdefault(servers_key(client), {})
        if add:
            servers[SERVER] = entry()
        else:
            del servers[SERVER]
        text = json.dumps(document, indent=2, ensure_ascii=False) + "\n"
    _write_beside(path, path.with_name(path.name + BACKUP), data, 0o600)
    _write_beside(path, path, text.encode(), stat.S_IMODE(before.st_mode), unchanged=before)


def _write_beside(path: Path, target: Path, data: bytes, mode: int, unchanged: os.stat_result | None = None) -> None:
    temporary = path.with_name(f".{path.name}.hz-{secrets.token_hex(6)}")
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fchmod(handle.fileno(), mode)
            os.fsync(handle.fileno())
        if unchanged is not None:
            now = os.lstat(path)
            if (now.st_ino, now.st_size, now.st_mtime_ns) != (
                unchanged.st_ino,
                unchanged.st_size,
                unchanged.st_mtime_ns,
            ):
                msg = f"{path} changed while hz wrote it; nothing was changed. Try again."
                raise HeinzelError(msg)
        temporary.replace(target)
    except OSError:
        msg = f"{target} could not be written."
        raise HeinzelError(msg) from None
    finally:
        with contextlib.suppress(FileNotFoundError):
            temporary.unlink()


def _parse_receipts(text: str) -> dict[str, dict[str, str]]:
    data: object = json.loads(text)
    if not isinstance(data, dict):
        msg = "not a table"
        raise ValueError(msg)  # noqa: TRY004 - read as damage by `load`
    return cast("dict[str, dict[str, str]]", data)


def _receipts(*, for_change: bool = True) -> dict[str, dict[str, str]]:
    """The receipts of what hz wrote into shared files.

    Before a change that is written back, a file that can't be read refuses the change (`StateUnreadableError`).
    """
    path = user_config_dir() / RECEIPT
    if for_change:
        return load(path, "The record of what hz installed", _parse_receipts, dict)
    try:
        return _parse_receipts(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_receipts(receipts: dict[str, dict[str, str]]) -> None:
    folder = user_config_dir()
    try:
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError:
        msg = f"{folder} could not be created to record the install."
        raise HeinzelError(msg) from None
    _write_beside(folder / RECEIPT, folder / RECEIPT, json.dumps(receipts, sort_keys=True).encode(), 0o600)


def _record(path: Path, client: StandardClient) -> None:
    receipts = _receipts()
    receipts[str(path)] = {"client": client.value, "entry": _digest(entry())}
    _save_receipts(receipts)


def remove_entry(client: StandardClient, path: Path, data: bytes) -> bool:
    """Remove hz's entry from a shared user file when hz's receipt says it wrote exactly that entry there.

    Returns:
        True when the entry was removed; False when hz has no receipt for it or it changed since (left as it is).

    Raises:
        HeinzelError: If the file changed while hz wrote, or the write fails.
    """
    receipt = _receipts(for_change=False).get(str(path))
    if receipt is None or receipt.get("client") != client.value:
        return False
    document = _parse(client, path, data)
    servers: Any = document.get(servers_key(client)) if hasattr(document, "get") else None
    current: Any = servers.get(SERVER) if hasattr(servers, "get") else None
    plain: object = current.unwrap() if hasattr(current, "unwrap") else current
    if plain is None or _digest(plain) != receipt.get("entry"):
        return False
    _rewrite(client, path, add=False)
    receipts = _receipts()
    receipts.pop(str(path), None)
    _save_receipts(receipts)
    return True
