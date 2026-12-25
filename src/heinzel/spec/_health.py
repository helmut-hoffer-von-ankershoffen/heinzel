"""Health declaration contracts (ADR 0055, 0145), with their published identities."""

import sys
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal, Self

from pydantic import Field, field_validator, model_validator

from heinzel.spec._basic_lets import Let, published_let
from heinzel.spec._model import BaseModel
from heinzel.spec._text import clean_text


@published_let
class Status(StrEnum):
    """Health of one check, or of everything: DOWN beats DEGRADED beats UP."""

    __module__ = "heinzel.kernel._lets"

    UP = "up"
    DEGRADED = "degraded"
    DOWN = "down"


LOGIN_TEXT = 200
"""Characters kept of a sign-in's account and site: a login, an address or a host name, never a paragraph."""


@published_let
class Login(BaseModel):
    """What a check found about the sign-in of the tool an adapter goes through, such as a vendor CLI (ADR 0055).

    The tool owns the sign-in (ADR 0035): this says only whether there is one, as whom and where, and the command
    that makes one, which the person runs in a terminal and where the tool itself asks for any secret.
    """

    __module__ = "heinzel.kernel._lets"

    signed_in: bool | None = Field(
        description="Whether the tool has a sign-in; none when that can't be known without asking the service."
    )
    account: str = Field(
        default="",
        description="Who it is signed in as, as the tool names them (a login or the person's own address); never a "
        "secret. Empty when the tool doesn't say.",
    )
    site: str = Field(default="", description="Where it is signed in: a host or site name; empty when it doesn't say.")
    command: str = Field(
        default="",
        description="The command line that signs it in, run by the person in a terminal; empty when there is none.",
    )

    @field_validator("account", "site", "command")
    @classmethod
    def _plain(cls, value: str) -> str:
        """One clean line: a tool's words are data, and a terminal or a prompt shows them (ADR 0028)."""
        resident = sys.modules.get("heinzel.kernel._lets")
        cleaner = getattr(resident, "clean_text", clean_text)
        limit = getattr(resident, "LOGIN_TEXT", LOGIN_TEXT)
        return " ".join(cleaner(value).split())[:limit]


CheckActionKind = Literal["bind", "sign-in", "install", "settings", "check"]
"""What the one action of a check does: choose which connector serves a capability, sign in to a connector, install
a plugin, open its settings, or check again."""


@published_let
class CheckAction(BaseModel):
    """The one thing to do about a check, as data a head turns into its own button (ADR 0145).

    A web head never shows `command`: it is the same action for a terminal, where `hz system doctor` prints it.
    """

    __module__ = "heinzel.kernel._lets"

    kind: CheckActionKind = Field(description="What the action does.")
    capability: str | None = Field(default=None, description="For `bind`: the capability to choose a connector for.")
    adapter: str | None = Field(
        default=None, description="For `bind`: the connector recommended or the only one installed, if any."
    )
    connector: str | None = Field(
        default=None, description="For `sign-in`, `install` and `settings`: the connector or plugin it is about."
    )
    command: str = Field(default="", description="The same action as a command line, for a terminal only.")


@published_let
class Check(BaseModel):
    """The outcome of one health check. Anything but UP must say what is wrong."""

    __module__ = "heinzel.kernel._lets"

    name: str = Field(description="What was checked.")
    status: Status = Field(description="Outcome: up, degraded or down.")
    detail: str = Field(default="", description="What was found; required unless UP.")
    fix: str = Field(default="", description="What to do about it, when not UP.")
    login: Login | None = Field(
        default=None,
        description="For a check of a sign-in: whether there is one, as whom, and how to make one; left out if none.",
        exclude_if=lambda login: login is None,  # most checks have none: their JSON stays as it was
    )
    cause: str | None = Field(
        default=None,
        description="The cause in a few plain words, e.g. `No connector is chosen for mail`, so heads group checks by "
        "cause; left out if none.",
        exclude_if=lambda cause: cause is None,
    )
    action: CheckAction | None = Field(
        default=None,
        description="The one action that fixes it, as data; left out if none.",
        exclude_if=lambda action: action is None,
    )
    remedy: str | None = Field(
        default=None,
        description="What the person does about it, as one plain sentence without a command, e.g. `Sign in under AI "
        "access in Settings`; left out if `fix` is one already.",
        exclude_if=lambda remedy: remedy is None,
    )
    by_itself: str | None = Field(
        default=None,
        description="What Heinzel does about it by itself, as one plain sentence, so nobody has to act; only what the "
        "code really does, left out otherwise.",
        exclude_if=lambda by_itself: by_itself is None,
    )

    @model_validator(mode="after")
    def _explain_problems(self) -> Self:
        if self.status is not Status.UP and not self.detail:
            msg = f"Check {self.name!r} is {self.status.value} and needs a detail saying why"
            raise ValueError(msg)
        return self


@published_let
@dataclass(frozen=True, kw_only=True, slots=True)
class HealthLet(Let):
    """Health checks for `hz system doctor`. The provider returns checks and may ask for injected services."""

    __module__ = "heinzel.kernel._lets"

    provider: Callable[..., list[Check]]
    live: bool = False
    """Whether the provider reaches the network to test a connection, as `hz system connector test` does on demand;
    doctor stays offline and leaves it out (ADR 0055)."""
