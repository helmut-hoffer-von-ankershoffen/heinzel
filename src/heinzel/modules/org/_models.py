"""Models of the org module: your profile in `[org]` and what `hz org show` reports (ADR 0024)."""

import json
import re
from collections.abc import Callable
from typing import Annotated, Any, ClassVar, Literal, Self, cast, get_args

from pydantic import (
    Field,
    JsonValue,
    ModelWrapValidatorHandler,
    PrivateAttr,
    ValidationInfo,
    WithJsonSchema,
    field_validator,
    model_validator,
)
from pydantic_settings import NoDecode

from heinzel import ModuleSettings
from heinzel.spec._model import BaseModel
from heinzel.spec._timezones import is_timezone

ROLES = (
    "engineer",
    "engineering-manager",
    "product-manager",
    "program-manager",
)
"""The core role vocabulary, in the order Settings and setup list it; layers may add roles, never rename these."""
REMOVED_ROLES = frozenset({"principal", "engineering-leadership", "product-leadership"})
"""Roles that were choices once. A configuration that still holds one loads as no role set, so doctor and Settings ask
for a new choice instead of failing."""
ROLE_MEANINGS = {
    "engineer": "builds and runs the product",
    "engineering-manager": "leads a team of engineers",
    "product-manager": "decides what a team builds",
    "program-manager": "coordinates work across teams",
}

ROLE_LABELS: dict[str, JsonValue] = {
    "engineer": "IC - Engineer",
    "engineering-manager": "EM - Engineering Manager",
    "product-manager": "PM - Product Manager",
    "program-manager": "TPM - Program Manager",
}
"""How Settings names each role."""

CodingAgent = Literal["claude-code", "command", "none"]
CODING_AGENTS: tuple[CodingAgent, ...] = get_args(CodingAgent)

HANDLE = re.compile(r"[a-z0-9](?:[a-z0-9]|-(?=[a-z0-9])){0,38}")
"""Lowercase letters, digits and single dashes inside, at most 39 characters: what GitHub allows for a login."""
GITHUB_LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}")
EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
HOURS = re.compile(r"(\d{1,2})\s*[-,]\s*(\d{1,2})")  # 09-18, or 9,18 as a list in an answers file gives it
DEFAULT_HOURS = (9, 18)
Hour = Annotated[int, Field(ge=0, le=24)]
"""An hour of the day; 24 ends a working day at midnight."""
TimeZoneName = Annotated[str, Field(json_schema_extra={"format": "iana-timezone"})]
"""An IANA time zone name; the format tells a form to offer the known zones."""


def handle_problem(handle: str) -> str | None:
    """Why `handle` can't be a handle, or None when it can."""
    if HANDLE.fullmatch(handle):
        return None
    return (
        f"{handle!r} is not a handle: use lowercase letters, digits and single dashes inside, at most 39 characters, "
        "e.g. mira or mira-example"
    )


def github_problem(login: str) -> str | None:
    """Why `login` can't be a GitHub login, or None when it can."""
    if GITHUB_LOGIN.fullmatch(login):
        return None
    return f"{login!r} is not a GitHub login: letters, digits and single dashes inside, at most 39 characters"


def email_problem(email: str) -> str | None:
    """Why `email` can't be an email address, or None when it can."""
    return None if EMAIL.fullmatch(email) else f"{email!r} is not an email address, e.g. mira@example.com"


def role_problem(role: str, roles: tuple[str, ...] = ROLES) -> str | None:
    """Why `role` isn't one of `roles`, or None when it is."""
    return None if role in roles else f"{role!r} is not a role; one of: {', '.join(roles)}"


def timezone_problem(name: str) -> str | None:
    """Why `name` isn't an IANA time zone, or None when it is."""
    return None if is_timezone(name) else f"{name!r} is not an IANA time zone, e.g. Europe/Berlin"


def parse_hours(value: object) -> tuple[int, int]:
    """Working hours from `"08-17"` or `[8, 17]`.

    Raises:
        ValueError: If it is neither, or not a working day: 0 <= start < end <= 24.
    """
    pair = _pair(value)
    if pair is None:
        msg = f"{value!r} is not working hours; write them as start-end, e.g. 09-18"
        raise ValueError(msg)
    start, end = pair
    if not 0 <= start < end <= 24:  # noqa: PLR2004 - hours of a day
        msg = f"working hours must be start-end with 0 <= start < end <= 24, not {start:02d}-{end:02d}"
        raise ValueError(msg)
    return start, end


def _pair(value: object) -> tuple[int, int] | None:
    match value:
        case str() if value.strip().startswith("["):  # a JSON list, as HZ_ORG__WORKING_HOURS='[9, 18]' gives it
            try:
                return _pair(json.loads(value))
            except ValueError:
                return None
        case str():
            found = HOURS.fullmatch(value.strip())
            return (int(found[1]), int(found[2])) if found else None
        case [int() as start, int() as end] if not isinstance(start, bool) and not isinstance(end, bool):
            return start, end
        case _:
            return None


def format_hours(hours: tuple[int, int]) -> str:
    """Working hours as `09-18`."""
    return f"{hours[0]:02d}-{hours[1]:02d}"


class OrgSettings(ModuleSettings):
    """Your profile: who you are to hz. Set by `hz setup`, kept in your user configuration, never in a repository.

    A project `hz.toml` can't set any of it: a repository someone else controls must not decide who you are.
    """

    section_title: ClassVar[str | None] = "Your profile"  # the heading in Settings

    handle: str | None = Field(
        default=None,
        title="Handle",
        description="Your short name in teams, pull requests and contracts: lowercase letters, digits and dashes. "
        "Your GitHub login is a good choice.",
        examples=["mira"],
    )
    role: Annotated[str, WithJsonSchema({"type": "string", "enum": list(ROLES)})] | None = Field(
        default=None,
        title="Role",
        description="What you do on your team, shown in your profile.",
        json_schema_extra={"x-labels": ROLE_LABELS},
    )
    timezone: TimeZoneName | None = Field(
        default=None,
        title="Time zone",
        description="Your time zone. The agenda and your default working hours use it.",
        examples=["Europe/Berlin"],
    )
    working_hours: Annotated[tuple[Hour, Hour], NoDecode] = Field(
        default=DEFAULT_HOURS,
        title="Working hours",
        description="When your working day starts and ends. In the environment, write them as 09-18.",
        examples=["09-18"],
        json_schema_extra={"x-unit": "hour-of-day"},
    )
    travel_minutes: int = Field(
        default=30,
        ge=0,
        le=240,
        title="Way to a place",
        description="How many minutes hz keeps free before and after an entry with a place when it looks for a free "
        "time. A call has no way. 0 keeps none.",
        json_schema_extra={"x-unit": "minutes"},
    )
    github: str | None = Field(
        default=None,
        title="GitHub login",
        description="Your GitHub login, needed to approve and own contracts in a team.",
        examples=["mira"],
    )
    coding_agent: CodingAgent | None = Field(
        default=None,
        title="Coding agent",
        description="The coding agent you write drafts with.",
        json_schema_extra={"x-labels": {"claude-code": "Claude Code", "command": "Your own command", "none": "None"}},
    )
    name: str | None = Field(
        default=None,
        title="Name",
        json_schema_extra={"x-live": True},  # the profile rereads it
        description="Your name, from your Google or GitHub sign-in. hz keeps it on this computer, never in a "
        "repository. The jobs of your Heinzels tell it to your AI, so that it knows you in what it reads.",
    )
    email: str | None = Field(
        default=None,
        title="Work email",
        description="Your work email, from your Google sign-in. It stays on this computer, never in a repository.",
        json_schema_extra={"format": "email"},
        examples=["mira@example.com"],
    )

    refused_on_write: ClassVar[dict[str, frozenset[str]]] = {"role": REMOVED_ROLES}

    _retired_role: str | None = PrivateAttr(default=None)

    ignored_in_project: ClassVar[frozenset[str]] = frozenset(
        {"handle", "role", "timezone", "working_hours", "travel_minutes", "github", "coding_agent", "name", "email"}
    )

    @property
    def retired_role(self) -> str | None:
        """A role this configuration still holds that is no longer offered; `role` then reads as not set."""
        return self._retired_role

    @model_validator(mode="wrap")
    @classmethod
    def _retire(cls, data: Any, handler: ModelWrapValidatorHandler[Self]) -> Self:  # noqa: ANN401 - what the sources give
        retired: str | None = None
        if isinstance(data, dict):
            table = cast("dict[str, Any]", data)
            if isinstance(role := table.get("role"), str) and role in REMOVED_ROLES:
                retired = table["role"]
                data = {**table, "role": None}
        settings = handler(data)
        settings._retired_role = retired  # noqa: SLF001 - the model's own validator
        return settings

    @field_validator("working_hours", mode="before")
    @classmethod
    def _hours(cls, value: Any) -> Any:  # noqa: ANN401 - whatever the configuration holds
        return parse_hours(value)

    @field_validator("handle", "role", "timezone", "github", "email")
    @classmethod
    def _valid(cls, value: str | None, info: ValidationInfo) -> str | None:
        # One validator per field, not per model, so an error names the key that `hz system config unset` resets.
        check = FIELD_CHECKS[info.field_name or ""]
        if value is not None and (problem := check(value)):
            raise ValueError(problem)
        return value


FIELD_CHECKS: dict[str, Callable[[str], str | None]] = {
    "handle": handle_problem,
    "role": role_problem,
    "timezone": timezone_problem,
    "github": github_problem,
    "email": email_problem,
}

REQUIRED = ("handle", "role", "timezone")
"""What a profile needs before you can join a team."""


class Profile(BaseModel):
    """Your profile as hz knows it, and what is still missing."""

    handle: str | None = Field(description="Your handle, e.g. mira; none until you set it.")
    role: str | None = Field(description="Your role, e.g. engineering-manager.")
    retired_role: str | None = Field(
        description="A role you chose once that is no longer offered; choose a new one. None otherwise."
    )
    timezone: str | None = Field(description="Your IANA time zone, e.g. Europe/Berlin.")
    working_hours: str = Field(description="Your working hours there, e.g. 09-18.")
    working_hours_set: bool = Field(description="Whether you chose the working hours; false while the default holds.")
    github: str | None = Field(description="Your GitHub login.")
    coding_agent: CodingAgent | None = Field(description="The coding agent you draft with.")
    name: str | None = Field(description="Your name; kept on this machine, and told to your AI by your Heinzels' jobs.")
    email: str | None = Field(description="Your work email; on this machine only.")
    complete: bool = Field(description="Whether handle, role and time zone are set.")
    missing: list[str] = Field(description="Settings still missing, e.g. org.handle.")
    fix: str = Field(description="What to run to complete or change the profile.")

    @classmethod
    def of(cls, settings: OrgSettings) -> Self:
        """The profile in `settings`."""
        missing = [f"org.{name}" for name in REQUIRED if getattr(settings, name) is None]
        return cls(
            handle=settings.handle,
            role=settings.role,
            retired_role=settings.retired_role,
            timezone=settings.timezone,
            working_hours=format_hours(settings.working_hours),
            working_hours_set="working_hours" in settings.model_fields_set,
            github=settings.github,
            coding_agent=settings.coding_agent,
            name=settings.name,
            email=settings.email,
            complete=not missing,
            missing=missing,
            fix="hz setup",
        )
