"""Direct stdio MCP schedule activation and resume: an exact-intent challenge typed on the controlling terminal.

Without that terminal the call fails closed; MCP stdin and protocol output are never used for it, and MCP cannot
supply an approval proof. The approval lock, its timeout and input limit, and every helper resolve through the
`heinzel.heads.mcp` facade at call time, so historical patches of `mcp._confirm_schedule_on_tty`,
`mcp._SCHEDULE_APPROVAL_TIMEOUT_SECONDS` and the other names keep their effect.
"""

from __future__ import annotations

import json
import os
import secrets
import select
import stat
import sys
import time
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from types import ModuleType

    from pydantic import JsonValue

    from heinzel.heads._exposure import Exposed
    from heinzel.kernel._head_view import HeadKernel
else:
    # Runtime names keep the annotations resolvable, as they were on the facade.
    from heinzel.heads import _exposure
    from heinzel.kernel import _kernel

    Exposed = _exposure.Exposed

    HeadKernel = getattr(_kernel, "HeadKernel", _kernel.Kernel)


def _head() -> ModuleType:
    """The MCP facade, whose current bindings are the historical patch seams."""
    return sys.modules[__package__ or "heinzel.heads.mcp"]


def is_schedule_approval(item: Exposed, arguments: dict[str, Any]) -> bool:
    """Whether this call activates or resumes a Heinzel schedule, which needs the person's terminal approval."""
    return (
        item.record.qualname == "heinzel"
        and item.operation.name == "schedule-control"
        and arguments.get("action") in {"activate", "resume"}
    )


def authorize_mcp_schedule(
    kernel: HeadKernel, item: Exposed, arguments: dict[str, Any], *, local: bool
) -> dict[str, Any]:
    """Issue an internal proof only after an exact MCP request is approved on its controlling terminal.

    Raises:
        HeinzelError: If this is not a local, human-confirmed schedule action.
    """
    mcp = _head()
    if not local:
        msg = "Schedule approval requires a trusted local stdio MCP connection"
        raise mcp.HeinzelError(msg)
    if arguments.get("approval_proof") is not None:
        msg = "MCP cannot accept approval proofs; confirm this exact action on the controlling terminal"
        raise mcp.HeinzelError(msg)
    approval_arguments: dict[str, JsonValue] = {
        name: mcp.to_jsonable_python(arguments[name], fallback=str)
        for name in (
            "session_id",
            "request_id",
            "expected_revision",
            "action",
            "expected_contract_version",
            "expected_preview_hash",
        )
        if name in arguments
    }
    issuer = kernel.resolve(mcp.ApprovalIssuer)
    # A tool response can be lost after the owner journal commits. Resolve that exact request before prompting
    # again; the operation will return the recorded disposition without requiring or consuming another proof.
    if issuer.applied(item.record.qualname, item.operation.name, approval_arguments):
        return arguments
    current_schedule = issuer.review(item.record.qualname, item.operation.name, approval_arguments)
    mcp._confirm_schedule_on_tty({"requested_control": approval_arguments, "current_schedule": current_schedule})  # noqa: SLF001 - historical hook
    proof = issuer.issue(
        item.record.qualname,
        item.operation.name,
        approval_arguments,
        "human-mcp-terminal-confirmation",
    )
    return arguments | {"approval_proof": proof}


def confirm_schedule_on_tty(arguments: dict[str, Any]) -> None:
    """Require an explicit local-terminal challenge; never fall back to MCP stdin or protocol output.

    Raises:
        HeinzelError: If no controlling terminal exists, the challenge is declined or its 60-second window expires.
    """
    mcp = _head()
    timeout: float = mcp._SCHEDULE_APPROVAL_TIMEOUT_SECONDS  # noqa: SLF001 - historical hook
    lock = mcp._SCHEDULE_APPROVAL_LOCK  # noqa: SLF001 - historical hook
    deadline = time.monotonic() + timeout
    if not lock.acquire(timeout=timeout):
        msg = "MCP schedule approval was not confirmed before its deadline"
        raise mcp.HeinzelError(msg)
    descriptor = -1
    try:
        challenge = f"approve schedule {secrets.token_hex(3)}"
        # ASCII JSON escapes C1, bidi and other non-ASCII code points so profile text cannot reorder or control
        # the terminal. The owner can still inspect the exact code points shown in the escaped representation.
        review = json.dumps(arguments, ensure_ascii=True, sort_keys=True, indent=2)
        descriptor = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY | os.O_CLOEXEC)
        mcp._require_controlling_tty(descriptor)  # noqa: SLF001 - historical hook
        # Output can also block on a full or flow-controlled terminal queue. Make the descriptor nonblocking before
        # writing, then wait for writability and write bounded chunks against the same absolute deadline as reading.
        os.set_blocking(descriptor, False)
        prompt = (
            "Human approval requested for this exact schedule action:\n"
            f"{review}\nPress Ctrl-D or enter any other text to cancel.\n\nType exactly: {challenge}\n> "
        )
        confirmed: bool = mcp._write_tty_text(descriptor, prompt, deadline) and mcp._read_tty_challenge(  # noqa: SLF001 - historical hooks
            descriptor, challenge, deadline
        )
    except (OSError, UnicodeError):
        msg = "MCP schedule approval needs a controlling terminal; use the paired web review instead"
        raise mcp.HeinzelError(msg) from None
    finally:
        try:
            if descriptor >= 0:
                os.close(descriptor)
        finally:
            lock.release()
    if not confirmed:
        msg = "MCP schedule approval was not confirmed"
        raise mcp.HeinzelError(msg)


def write_tty_text(descriptor: int, text: str, deadline: float) -> bool:
    """Write terminal text incrementally, returning false once the shared deadline expires.

    Raises:
        OSError: If writing the controlling terminal fails.
    """
    encoded = text.encode("ascii")
    offset = 0
    while offset < len(encoded):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        _, writable, _ = select.select([], [descriptor], [], remaining)
        if not writable:
            return False
        try:
            written = os.write(descriptor, encoded[offset:])
        except BlockingIOError:
            continue
        if written <= 0:
            return False
        offset += written
    return True


def read_tty_challenge(descriptor: int, challenge: str, deadline: float) -> bool:
    """Read one bounded line from the terminal and compare it with the challenge in constant time."""
    limit: int = _head()._SCHEDULE_APPROVAL_INPUT_LIMIT  # noqa: SLF001 - historical hook
    expected = challenge.encode("ascii")
    answer = bytearray()
    while len(answer) <= limit:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return False
        ready, _, _ = select.select([descriptor], [], [], remaining)
        if not ready:
            return False
        try:
            chunk = os.read(descriptor, limit + 1 - len(answer))
        except BlockingIOError:
            continue
        if not chunk:
            return False
        terminators = [position for position in (chunk.find(b"\n"), chunk.find(b"\r")) if position >= 0]
        if terminators:
            position = min(terminators)
            answer.extend(chunk[:position])
            return not chunk[position + 1 :] and secrets.compare_digest(bytes(answer), expected)
        answer.extend(chunk)
    return False


def require_controlling_tty(descriptor: int) -> None:
    """Verify the descriptor is a real controlling terminal.

    Raises:
        OSError: If the descriptor is not a character terminal.
    """
    info = os.fstat(descriptor)
    if not stat.S_ISCHR(info.st_mode) or not os.isatty(descriptor):
        msg = "no controlling terminal"
        raise OSError(msg)


# Pickles and older wheels resolve the challenge through its published name on the package path.
confirm_schedule_on_tty.__module__ = "heinzel.heads.mcp"
confirm_schedule_on_tty.__name__ = confirm_schedule_on_tty.__qualname__ = "_confirm_schedule_on_tty"
