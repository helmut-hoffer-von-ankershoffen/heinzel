"""What the web service reports and holds: its observed status, a restart request, an integration change, a removal."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, Field

from heinzel.kernel.install._tool_uninstall import OwnedFile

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
