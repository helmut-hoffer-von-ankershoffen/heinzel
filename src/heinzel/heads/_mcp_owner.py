"""Ask the one owner of the managed MCP server to start, check or stop it (ADR 0175).

The native controller (`desktop/managed`, ADR 0087) owns the server: it chooses the CLI, makes a fresh plugin-free
profile and read token per generation and stops only its own child. This client only names an operation on its
private socket, `mcp-owner/control.sock` in hz's configuration folder, and shows the typed receipt it answers. It
never sends an executable, port or token and never receives one. With no owner answering, the answer is
`unavailable`; an answer outside the receipt schema is `unverified`.
"""

import json
import os
import socket
import stat
from collections.abc import Mapping
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from heinzel.kernel import HeinzelError, feature_enabled, user_config_dir

FLAG = "managed_mcp"
FOLDER = "mcp-owner"
SOCKET = "control.sock"
ANSWER_LIMIT = 8192
WAIT = {"start": 90.0, "check": 45.0, "stop": 60.0}
"""Seconds to wait for an answer: requests queue behind each other, and a start includes the token and the check."""

Op = Literal["start", "check", "stop"]


class _Flagged(Protocol):
    @property
    def features(self) -> "frozenset[str] | set[str]": ...


class _Receipt(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class OwnedReady(_Receipt):
    """A ready generation: authenticated MCP initialize from the retained child; other processes not checked."""

    generation: str = Field(max_length=80)
    endpoint: str = Field(pattern=r"^http://127\.0\.0\.1:[1-9][0-9]{0,4}/mcp$")
    state: Literal["ready"]
    readiness: Literal["authenticated-initialized"]
    ownership: Literal["retained-child"]
    descendants: Literal["unverified"]
    tools: int = Field(ge=0, le=1_000_000)


class OwnedStopped(_Receipt):
    """What stop observed of the owned server; whatever its child started stays unverified."""

    generation: str | None = Field(max_length=80)
    state: Literal["stopped", "unverified"]
    ownedServer: Literal["not-created", "closed", "unverified"]  # noqa: N815 - the controller's field name
    descendants: Literal["not-created", "unverified"]
    forced: bool
    termination: Literal["not-created", "graceful", "forced", "unexpected", "unverified"]


class _Answered(_Receipt):
    version: Literal[1]
    op: Op
    receipt: OwnedReady | OwnedStopped


class _Refused(_Receipt):
    version: Literal[1]
    op: Op | None
    refused: Literal["failed", "busy", "not-running", "invalid"]


class OwnedAnswer(BaseModel):
    """What the CLI prints and the web app shows: never a token, path of the profile or a PID."""

    model_config = ConfigDict(frozen=True)
    op: Op
    state: Literal["unavailable", "unverified", "refused", "ready", "stopped"]
    reason: Literal["failed", "busy", "not-running", "invalid", "preview-off"] | None = None
    receipt: OwnedReady | OwnedStopped | None = None
    folder: str | None = None
    """Where hz looked for the app, when it found none there: an app started from the Dock does not see a shell's
    `HZ_CONFIG_HOME` or `XDG_CONFIG_HOME`."""

    def as_json(self) -> dict[str, object]:
        """The answer as plain JSON, without empty fields."""
        return self.model_dump(mode="json", exclude_none=True)


def owner_folder() -> Path | None:
    """Hz's configuration folder, as `user_config_dir` finds it, when the app can find the same one; else None.

    The app resolves it the same way (`desktop/src/mcp-owner.js`, checked against this one): `HZ_CONFIG_HOME`, then
    `XDG_CONFIG_HOME/hz`, then the platform's folder; `~` and `~/...` mean the home folder. A relative value or
    `~user` is refused here, because the app would resolve it differently.
    """
    chosen = os.environ.get("HZ_CONFIG_HOME") or os.environ.get("XDG_CONFIG_HOME") or ""
    if chosen.startswith("~") and chosen != "~" and not chosen.startswith("~/"):
        return None
    folder = user_config_dir()
    return folder if folder.is_absolute() else None


def control_path() -> Path:
    """The owner's socket in hz's configuration folder.

    Raises:
        HeinzelError: If that folder is given as a relative path or `~user`.
    """
    folder = owner_folder()
    if folder is None:
        msg = "hz's configuration folder is not an absolute path; set HZ_CONFIG_HOME to one to reach the app's server."
        raise HeinzelError(msg)
    return folder / FOLDER / SOCKET


def _private(path: Path, *, kind: int, loose: int) -> bool:
    """Whether `path` is there as this user's own `kind`, not a link, with no `loose` mode bits.

    Raises:
        HeinzelError: If it is there but a link, someone else's, the wrong kind or readable by others.
    """
    try:
        entry = path.lstat()
    except FileNotFoundError:
        return False
    if stat.S_IFMT(entry.st_mode) != kind or entry.st_uid != os.getuid() or entry.st_mode & loose:
        msg = f"{path} is not private to you; hz does not talk to it. Remove it and start the Heinzel app again."
        raise HeinzelError(msg)
    return True


def _exchange(path: Path, op: Op) -> bytes | None:
    """Send the one request line and read the answer; None when nothing answers there."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(WAIT[op])
        try:
            client.connect(str(path))
        except (ConnectionRefusedError, FileNotFoundError):
            return None
        client.sendall(json.dumps({"version": 1, "op": op}).encode() + b"\n")
        answer = b""
        while len(answer) <= ANSWER_LIMIT:
            chunk = client.recv(ANSWER_LIMIT + 1 - len(answer))
            if not chunk:
                break
            answer += chunk
        return answer


def _parsed(op: Op, raw: bytes) -> _Answered | _Refused | None:
    """The answer as the controller's schema allows it for `op`, else None."""
    try:
        data: object = json.loads(raw) if len(raw) <= ANSWER_LIMIT and raw.endswith(b"\n") else None
        if not isinstance(data, Mapping):
            return None
        parsed = _Answered.model_validate(data) if "receipt" in data else _Refused.model_validate(data)
    except ValueError:  # pydantic's ValidationError is a ValueError, as is a JSON decoding error
        return None
    if isinstance(parsed, _Refused):
        return parsed if parsed.op in {op, None} else None
    ready = isinstance(parsed.receipt, OwnedReady)
    return parsed if parsed.op == op and ready == (op != "stop") else None


def _read(op: Op, raw: bytes) -> OwnedAnswer:
    parsed = _parsed(op, raw)
    if parsed is None:
        return OwnedAnswer(op=op, state="unverified")
    if isinstance(parsed, _Refused):
        return OwnedAnswer(op=op, state="refused", reason=parsed.refused)
    return OwnedAnswer(op=op, state=parsed.receipt.state, receipt=parsed.receipt)


def ask(op: Op, settings: _Flagged) -> OwnedAnswer:
    """Ask the owner for `op`; Start only while the `managed_mcp` preview is on, Check and Stop always.

    Raises:
        HeinzelError: If the owner's folder or socket is not private to this user, or the owner stops answering.
    """
    if op == "start" and not feature_enabled(settings, FLAG):
        return OwnedAnswer(op=op, state="refused", reason="preview-off")
    path = control_path()
    unavailable = OwnedAnswer(op=op, state="unavailable", folder=str(path.parent.parent))
    if not _private(path.parent, kind=stat.S_IFDIR, loose=0o077):
        return unavailable
    if not _private(path, kind=stat.S_IFSOCK, loose=0o177):
        return unavailable
    try:
        raw = _exchange(path, op)
    except TimeoutError:
        msg = "The Heinzel app did not answer in time; the server's state is unknown. Check again."
        raise HeinzelError(msg) from None
    except OSError as exc:
        msg = f"Can't reach the Heinzel app's MCP owner: {exc.strerror or 'connection failed'}."
        raise HeinzelError(msg) from None
    return unavailable if raw is None else _read(op, raw)
