"""Admission of the Claude Code CLI for subscription chat: identity, the option contract and the closed result.

Shared by the chat bridge and the Claude Code access test, so an access test that passes means chat can run
(ADR 0050). A trust check over a selected executable; no credential is read.

`heinzel.kernel._claude_code` stays the published path and is this very module: every class and function keeps it as
its `__module__`, and a setting made at either path (a test's `monkeypatch`) is seen by both. A published 0.9.52 to
0.9.57 process imports that path fresh after a wheel swap, beneath the errors it already holds. So this module loads
nothing that defines a class such a process holds: it takes `HeinzelError` and `SubscriptionUsageLimitError` from the
resident `heinzel.kernel._errors` when the process has one, and names the process outcome and the levels for type
checkers only.
"""

import hashlib
import json
import os
import re
import stat
import tempfile
import threading
from collections.abc import Callable
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Final, cast

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from heinzel.spec._published import publish_namespace, published_leaves

if TYPE_CHECKING:
    from heinzel.services.core._bounded_process import ProcessOutcome as Outcome
    from heinzel.spec._ai_model_types import Level
    from heinzel.spec._errors import HeinzelError, SubscriptionUsageLimitError
else:
    # The errors a published process holds stay the ones raised here; a fresh process loads them from spec.
    _errors = published_leaves(
        "heinzel.kernel._errors",
        ("HeinzelError", "SubscriptionUsageLimitError"),
        {"errors": "heinzel.spec._errors"},
    )["errors"]
    HeinzelError = _errors.HeinzelError
    SubscriptionUsageLimitError = _errors.SubscriptionUsageLimitError

VERSION = "Claude Code option contract"
"""The pre-probe contract label bound by the host verifier."""
_VERSION_LINE = re.compile(r"(0|[1-9][0-9]{0,3})\.(0|[1-9][0-9]{0,3})\.(0|[1-9][0-9]{0,5}) \(Claude Code\)")
MAX_HELP = 256 * 1024
_PROVEN_LIMIT = 16
_proven: set[tuple[str, str]] = set()
_proven_lock = threading.Lock()
_MAX_EXECUTABLE_BYTES = 512 * 1024 * 1024
_RATE_LIMIT_STATUS = 429
_TOO_LONG = re.compile(r"Prompt is too long|Input is too long for requested model|Request too large")
"""How Claude Code's documented errors for a request over its size begin; matched, never shown."""
_FLAGS = (
    "-p",
    "--input-format",
    "stream-json",
    "--output-format",
    "stream-json",
    "--verbose",
    "--safe-mode",
    "--restricted",
    "--strict-mcp-config",
    "--setting-sources",
    "",
    "--disable-slash-commands",
    "--no-session-persistence",
    "--permission-mode",
    "dontAsk",
    "--tools",
    "",
    "--allowed-tools",
    "",
)


def _allowed_executable_stat(info: os.stat_result) -> bool:
    return stat.S_ISREG(info.st_mode) and 0 <= info.st_size <= _MAX_EXECUTABLE_BYTES


def subscription_environment() -> dict[str, str]:
    """Keep only OS identity and XDG paths needed by the selected CLI, never ambient credentials or proxies."""
    allowed = (
        "HOME",
        "LANG",
        "TMPDIR",
        "USER",
        "LOGNAME",
        "SHELL",
        "XDG_CONFIG_HOME",
        "XDG_DATA_HOME",
        "XDG_CACHE_HOME",
        "XDG_STATE_HOME",
        "XDG_RUNTIME_DIR",
    )
    environment = {key: os.environ[key] for key in allowed if key in os.environ}
    environment["PATH"] = "/usr/bin:/bin"
    environment.update({"CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1"})
    return environment


def executable_digest(path: Path) -> str:
    """Hash a bounded regular executable without blocking on a substituted FIFO or following a new link.

    Raises:
        HeinzelError: If the executable cannot be safely read.
    """
    invalid = "The selected Claude Code executable is unavailable"
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not _allowed_executable_stat(info):
                raise HeinzelError(invalid)  # noqa: TRY301 - one redacted error for all unsafe files
            digest = hashlib.sha256()
            remaining = info.st_size
            while remaining:
                data = stream.read(min(remaining, 1024 * 1024))
                if not data:
                    raise HeinzelError(invalid)  # noqa: TRY301
                digest.update(data)
                remaining -= len(data)
            if stream.read(1):
                raise HeinzelError(invalid)  # noqa: TRY301
            return digest.hexdigest()
    except (OSError, HeinzelError):
        raise HeinzelError(invalid) from None


class _Wire(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: str
    name: str | None = Field(default=None, max_length=128)
    arguments: dict[str, JsonValue] | None = None
    text: str | None = None


_WIRE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "kind": {"type": "string", "enum": ["tool", "text"]},
        # No field may be null: arguments that the CLI cannot read would pass as null, and the answer would be lost. So
        # it asks the model again. And no field is needed that says nothing: for a missing one it asks for it all again.
        "name": {"type": "string", "description": "The listed action that hz carries out, or the output you deliver"},
        "arguments": {"type": "object", "description": "What it takes"},
        "text": {"type": "string", "description": "What the person reads, as it is"},
    },
    "required": ["kind"],
}
COMMAND_FLAGS = (*_FLAGS, "--json-schema", json.dumps(_WIRE_SCHEMA, separators=(",", ":")))
MODEL_FLAG = "--model"
EFFORT_FLAG = "--effort"
CONTRACT_OPTIONS = tuple(
    dict.fromkeys(
        [*(flag for flag in COMMAND_FLAGS if flag.startswith("-")), MODEL_FLAG, EFFORT_FLAG, "--system-prompt"]
    )
)
"""Every option the bridge passes; `claude --help` of the exact executable must list each one."""
LEVEL_MODELS: "dict[Level, str]" = {"low": "haiku", "medium": "sonnet", "high": "opus"}
"""Claude Code's own levels (ADR 0158): the alias it takes for each level's model."""
MODELS: Final = ("fable", *LEVEL_MODELS.values())
"""Every alias a turn may pass: those of the levels, and the one somebody has to choose (ADR 0227). A Heinzel's level
and the choice for its talk are the only ways a turn passes a model; a configured model override is still refused."""
EFFORTS: Final = ("low", "medium", "high", "xhigh", "max")
_ONE_VERSION = re.compile(rf"claude-(?:{'|'.join(MODELS)})-[0-9]{{1,2}}(?:-[0-9]{{1,2}})?(?:-[0-9]{{8}})?")


def takes_model(model: str) -> bool:
    """Whether a turn may pass `model`: an alias, or one version of its family by its full name (ADR 0256)."""
    return model in MODELS or _ONE_VERSION.fullmatch(model) is not None


def command_flags(model: str | None, effort: str | None = None) -> tuple[str, ...]:
    """The bridge's exact flags, with `--model` and `--effort` where the turn has them.

    Raises:
        SubscriptionDeniedError: If `model` is no alias or version of Claude Code's families, or `effort` no word of it.
    """
    if (model is not None and not takes_model(model)) or (effort is not None and effort not in EFFORTS):
        raise SubscriptionDeniedError(Denial.MODEL_OVERRIDE)
    return (
        *COMMAND_FLAGS,
        *((MODEL_FLAG, model) if model is not None else ()),
        *((EFFORT_FLAG, effort) if effort is not None else ()),
    )


class Denial(StrEnum):
    """Why a subscription request was refused: logged and shown in plain words, never the CLI's output."""

    REFUSED = "refused"
    UNAVAILABLE = "unavailable"
    VERSION_UNSUPPORTED = "version-unsupported"
    CONTRACT_UNPROVEN = "contract-unproven"
    EXECUTABLE_CHANGED = "executable-changed"
    ACCESS_CHANGED = "access-changed"
    TIMEOUT = "timeout"
    PROCESS_FAILED = "process-failed"
    OUTPUT_INVALID = "output-invalid"
    CLI_ERROR = "cli-error"
    LOGIN_UNCONFIRMED = "login-unconfirmed"
    TOO_LONG = "too-long"
    MODEL_OVERRIDE = "model-override"


_DENIALS: dict[str, str] = {
    "refused": "The subscription response could not be safely admitted or verified. Send the message again.",
    "unavailable": "The selected Claude Code CLI could not be found or read. Re-check AI access in Settings.",
    "version-unsupported": "Claude Code did not report a recognizable version. Re-check AI access in Settings.",
    "contract-unproven": (
        "{release} does not list every safety option Heinzel requires. "
        "Update Heinzel, then re-check AI access in Settings."
    ),
    "executable-changed": (
        "Claude Code changed while Heinzel was checking it, probably an update. Send the message again."
    ),
    "access-changed": "AI access changed during this message. Send the message again.",
    "timeout": "Claude Code did not answer in time. Send the message again.",
    "process-failed": "Claude Code stopped without an answer. Re-check AI access in Settings.",
    "output-invalid": (
        "Claude Code answered in a form Heinzel cannot verify. Send the message again; if it repeats, re-check AI "
        "access in Settings."
    ),
    "cli-error": (
        "Claude Code reported an error, so this answer is uncertain and was not repeated. Check the conversation, "
        "then send the message again if it is still needed."
    ),
    "too-long": "This is more than Claude Code reads at once. Send a shorter message, or start a new chat.",
    "login-unconfirmed": (
        "Claude Code is not signed in with a Claude subscription. Run `claude auth login`, then re-check AI access "
        "in Settings."
    ),
    "model-override": (
        "Chat through a Claude subscription cannot use a model override. Clear the Claude Code model in AI access, "
        "then send the message again."
    ),
}


class SubscriptionDeniedError(HeinzelError):
    """One refusal with a typed reason and plain words; never the CLI's own output."""

    def __init__(self, reason: Denial, version: str | None = None) -> None:
        self.reason = Denial(reason)
        self.version = version
        words = _DENIALS[reason]
        release = f"Claude Code {version}" if version else "This Claude Code release"
        super().__init__(words.format(release=release))


def supported_version(outcome: "Outcome") -> str:
    """The release `claude --version` reported in the expected format.

    Raises:
        SubscriptionDeniedError: If the output is not exactly one version line.
    """
    if outcome.timed_out:
        raise SubscriptionDeniedError(Denial.TIMEOUT)
    if outcome.returncode != 0 or outcome.truncated:
        raise SubscriptionDeniedError(Denial.PROCESS_FAILED)
    match = _VERSION_LINE.fullmatch(outcome.stdout.strip())
    if match is None:
        raise SubscriptionDeniedError(Denial.VERSION_UNSUPPORTED)
    release = (int(match[1]), int(match[2]), int(match[3]))
    return ".".join(str(part) for part in release)


_DEFINITION = re.compile(r" {0,8}-")
"""A help line that defines options starts with them; a description continues indented much further."""
_OPTION = re.compile(r"(?<![\w-])(--?[A-Za-z][\w-]*)")


def valid_version(version: str) -> bool:
    """Whether `version` is written as `--version` reports it."""
    return _VERSION_LINE.fullmatch(f"{version} (Claude Code)") is not None


def prove_contract(outcome: "Outcome", version: str) -> None:
    """Require the exact executable's own help to list every option the bridge passes.

    Raises:
        SubscriptionDeniedError: If the help could not be read or misses an option.
    """
    if outcome.timed_out:
        raise SubscriptionDeniedError(Denial.TIMEOUT)
    if outcome.returncode != 0 or outcome.truncated:
        raise SubscriptionDeniedError(Denial.CONTRACT_UNPROVEN, version)
    defined: set[str] = set()
    for line in outcome.stdout.splitlines():
        if _DEFINITION.match(line):  # an option's own entry, never another option's description
            head = re.split(r"\s{2,}", line.strip(), maxsplit=1)[0]
            defined.update(_OPTION.findall(head))
    if not set(CONTRACT_OPTIONS) <= defined:
        raise SubscriptionDeniedError(Denial.CONTRACT_UNPROVEN, version)


def contract_proven(executable: Path, digest: str) -> bool:
    with _proven_lock:
        return (str(executable), digest) in _proven


def remember_contract(executable: Path, digest: str) -> None:
    with _proven_lock:
        if len(_proven) >= _PROVEN_LIMIT:
            _proven.clear()
        _proven.add((str(executable), digest))


def structured_result(outcome: "Outcome") -> _Wire:
    """The one closed structured result, or a typed refusal that never keeps the CLI's error body.

    Raises:
        SubscriptionUsageLimitError: If the CLI reports exactly its usage limit.
        SubscriptionDeniedError: For every other failure.
    """
    from heinzel.services.core import _claude_wire  # noqa: PLC0415 - a published process loads this file alone

    if outcome.timed_out:
        raise SubscriptionDeniedError(Denial.TIMEOUT)
    if outcome.truncated:
        raise SubscriptionDeniedError(Denial.OUTPUT_INVALID)
    found = _claude_wire.results(outcome.stdout)
    if not found:
        raise SubscriptionDeniedError(Denial.PROCESS_FAILED if outcome.returncode != 0 else Denial.OUTPUT_INVALID)
    result = found[-1]
    if result.get("is_error") is True:
        status = result.get("api_error_status")
        if (
            (type(status) is int and status == _RATE_LIMIT_STATUS) or (type(status) is str and status == "429")
        ) and result.get("api_error") == "usage_limit_reached":
            raise SubscriptionUsageLimitError
        if _TOO_LONG.match(str(result.get("result", ""))):
            raise SubscriptionDeniedError(Denial.TOO_LONG)
        raise SubscriptionDeniedError(Denial.CLI_ERROR)
    if outcome.returncode != 0:
        raise SubscriptionDeniedError(Denial.PROCESS_FAILED)
    if (
        len(found) != 1
        or result.get("subtype") != "success"
        or result.get("is_error") is not False
        or result.get("permission_denials", []) != []
    ):
        raise SubscriptionDeniedError(Denial.OUTPUT_INVALID)
    try:
        return _Wire.model_validate(result.get("structured_output"))
    except ValueError:
        raise SubscriptionDeniedError(Denial.OUTPUT_INVALID) from None


def require_no_model_override(model: str | None) -> None:
    """Chat cannot enforce a configured model, so a model override refuses chat and its access test alike.

    Raises:
        SubscriptionDeniedError: If a model is configured.
    """
    if model is not None:
        raise SubscriptionDeniedError(Denial.MODEL_OVERRIDE)


def _login_status(executable: Path, execute: Callable[..., "Outcome"], timeout: float) -> dict[str, object] | None:
    """What `claude auth status --json` says; None if it is missing or unreadable. No token is read, no field kept."""
    try:
        with tempfile.TemporaryDirectory(prefix="hz-auth-") as directory:
            result = execute(
                [str(executable), "auth", "status", "--json"],
                input=None,
                cwd=Path(directory),
                env=subscription_environment(),
                timeout=timeout,
                limit=16_384,
            )
        data: object = json.loads(result.stdout)
    except Exception:  # noqa: BLE001 - status may contain private user details
        return None
    if result.truncated or not isinstance(data, dict):
        return None
    # It exits with 1 when nobody is signed in, and says so all the same.
    return {**cast("dict[str, object]", data), "exited": result.returncode}


def require_subscription_login(executable: Path, execute: Callable[..., "Outcome"]) -> None:
    """Require a claude.ai first-party login from `claude auth status --json`; no token is read, no field kept.

    Raises:
        SubscriptionDeniedError: If the status is missing, unreadable or not a claude.ai subscription login.
    """
    fields = _login_status(executable, execute, 10) or {}
    if (
        fields.get("exited") != 0
        or fields.get("loggedIn") is not True
        or fields.get("authMethod") != "claude.ai"
        or fields.get("apiProvider") != "firstParty"
    ):
        raise SubscriptionDeniedError(Denial.LOGIN_UNCONFIRMED)


def subscription_signed_out(executable: Path, execute: Callable[..., "Outcome"]) -> bool:
    """Whether Claude Code says plainly that nobody is signed in; without a readable answer it is not known."""
    return (_login_status(executable, execute, 5) or {}).get("loggedIn") is False


def check_access(executable: Path, execute: Callable[..., "Outcome"], prompt: str, timeout: float) -> tuple[str, str]:
    """Run the chat's admission and one structured text answer; the release and the answer, or a typed refusal.

    The same version format, help contract, digest continuity, options and closed result as a chat turn; only the
    owner's turn verifier and slot ledger are absent, because a check belongs to no conversation.

    Raises:
        SubscriptionUsageLimitError: If the CLI reports its usage limit.
        SubscriptionDeniedError: If any step cannot be admitted or verified.
    """
    from heinzel.services.core import _claude_wire  # noqa: PLC0415 - a published process loads this file alone

    try:
        resolved = executable.resolve(strict=True)
        digest = executable_digest(resolved)
    except (OSError, HeinzelError):
        raise SubscriptionDeniedError(Denial.UNAVAILABLE) from None
    system, payload = _claude_wire.sent(_claude_wire.answering(allow_text=True), [json.dumps({"message": prompt})])
    environment = subscription_environment()

    def run(command: list[str], *, stdin: str | None, timeout: float, limit: int) -> "Outcome":
        try:
            return execute(command, input=stdin, cwd=cwd, env=environment, timeout=timeout, limit=limit)
        except OSError:  # errno and path stay out of the reply
            raise SubscriptionDeniedError(Denial.UNAVAILABLE) from None

    with tempfile.TemporaryDirectory(prefix="hz-ai-test-") as directory:
        cwd = Path(directory)
        version = supported_version(run([str(resolved), "--version"], stdin=None, timeout=5, limit=1024))
        prove_contract(run([str(resolved), "--help"], stdin=None, timeout=10, limit=MAX_HELP), version)
        try:
            unchanged = executable_digest(resolved) == digest
        except HeinzelError:
            raise SubscriptionDeniedError(Denial.UNAVAILABLE) from None
        if not unchanged:
            raise SubscriptionDeniedError(Denial.EXECUTABLE_CHANGED)
        remember_contract(resolved, digest)
        outcome = run(
            [str(resolved), *COMMAND_FLAGS, *system], stdin=payload, timeout=timeout, limit=_claude_wire.MAX_STREAM
        )
    wire = structured_result(outcome)
    if wire.kind != "text" or not wire.text or wire.name is not None or wire.arguments is not None:
        raise SubscriptionDeniedError(Denial.OUTPUT_INVALID)
    return version, wire.text


# The kernel path stays the home of every class and function (pickles, resident processes).
publish_namespace(globals(), "heinzel.kernel._claude_code", alias=True)
