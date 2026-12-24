"""What the web service reports and holds: its observed status, a restart request, an integration change, a removal."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol, TypeGuard, cast

from pydantic import Field, JsonValue

from heinzel.kernel.install._tool_uninstall import OwnedFile
from heinzel.services.core._origins import MAX_ORIGINS, validate_origins
from heinzel.spec._model import BaseModel

_SCHEDULE_TEXT = 1024
"""The longest hold or held line a schedule answer may carry; a longer one makes the answer unavailable."""
_SCHEDULE_LINES = 64
SCHEDULE_UNAVAILABLE = "The web server, which runs automatic updates, did not say when it checks next."
"""Why `hz system update` names no next check: no owned web server answered over its private control socket."""


class WebStatus(BaseModel):
    """Observed OS ownership and live authenticated server identity; never contains a bearer credential."""

    installed: bool = Field(description="Exact owned integration files and private installation record exist.")
    loaded: bool = Field(description="The service manager identifies the exact installed service.")
    ready: bool = Field(description="Its live private endpoint confirms PID, generation, port and web instance.")
    port: int | None = Field(default=None, description="Fixed loopback port installed for this service.")
    pid: int | None = Field(default=None, description="Current PID reported by the exact owned service manager.")
    instance: str | None = Field(default=None, description="The live web lifecycle instance, when ready.")
    version: str | None = Field(default=None, description="Code loaded by that live web server, when ready.")
    problem: str | None = Field(default=None, description="A safe ownership or readiness problem.")


class WebRestart(BaseModel):
    """A restart request is distinct from observing its replacement."""

    requested: bool = Field(description="The owned server accepted the restart request.")
    retiring_instance: str = Field(description="The instance accepting the request; a replacement must differ.")
    message: str = Field(description="How to independently verify the replacement.")


class WebChange(BaseModel):
    """An explicit OS integration change; loaded and ready are distinct observations."""

    changed: bool = Field(description="Whether integration changed.")
    dry_run: bool = Field(default=False, description="Whether no changes were made.")
    files: dict[str, str] = Field(
        default_factory=dict, description="Exact integration files, containing no credentials."
    )
    status: WebStatus = Field(description="The independently observed service state.")


class WebStop(Protocol):
    """Stopping a historical launcher additionally requires the coordinator's exact compatibility token."""

    def __call__(self, token: str | None = None) -> None:
        """Stop only after every required fence is owned by this operation."""
        ...


@dataclass(frozen=True)
class WebRemoval:
    """One held, preflighted integration: stopping and final file cleanup are separate operations."""

    files: tuple[OwnedFile, ...]
    stop: WebStop
    finish: Callable[[], WebChange]
    manager_units: dict[str, dict[str, object]]
    compatibility_gates: tuple[Path, ...] = ()


class UpdateSchedule(BaseModel):
    """What the owned running web server says of its automatic updates, over its private control socket."""

    next_check_at: datetime | None = Field(default=None, description="Its next scheduled check; none when held.")
    hold: str | None = Field(default=None, description="Why no check is scheduled, or why the time is unknown.")
    held: list[str] = Field(default_factory=list[str], description="One line per release it holds back.")


def parse_schedule(live: dict[str, JsonValue]) -> UpdateSchedule | None:
    """The schedule in a live status answer; None unless it is exactly a zone-aware time or a reason, never both."""
    at, hold, held = live.get("next_update_check"), live.get("update_check_hold"), live.get("update_holds", [])
    if not isinstance(held, list) or len(held) > _SCHEDULE_LINES:
        return None
    lines = [line for line in held if _plain(line)]
    if len(lines) != len(held):
        return None
    if at is None and _plain(hold):
        return UpdateSchedule(hold=hold, held=lines)
    if not isinstance(at, str) or hold is not None:
        return None
    try:
        parsed = datetime.fromisoformat(at)
        parsed.astimezone()  # a time past this machine's calendar (year 1 or 9999) can't be printed: never trusted
    except (ValueError, OverflowError, OSError):
        return None
    return UpdateSchedule(next_check_at=parsed, held=lines) if parsed.utcoffset() is not None else None


def _plain(text: object) -> TypeGuard[str]:
    """Whether `text` is one short printable line, safe to print on the person's terminal."""
    return isinstance(text, str) and 0 < len(text) <= _SCHEDULE_TEXT and text.isprintable()


def parse_web_facts(live: dict[str, JsonValue] | None) -> tuple[int, frozenset[str]] | None:
    """The port and loaded origins in a live status answer; None unless they are exactly what the server holds."""
    if live is None:
        return None
    origins = live.get("origins")
    if not isinstance(origins, list) or len(origins) > MAX_ORIGINS:
        return None
    if not all(isinstance(origin, str) and origin.isascii() and origin.isprintable() for origin in origins):
        return None
    try:
        loaded = validate_origins(frozenset(cast("list[str]", origins)))
    except ValueError:
        return None
    port = live.get("port")
    return (port, loaded) if type(port) is int and len(loaded) == len(origins) else None


def schedule_of(live: dict[str, JsonValue] | None) -> UpdateSchedule:
    """The schedule a verified live status answer tells, or unavailable: never guessed."""
    return (parse_schedule(live) if live is not None else None) or UpdateSchedule(hold=SCHEDULE_UNAVAILABLE)
