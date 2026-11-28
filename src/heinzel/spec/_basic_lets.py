"""Basic module declaration contracts (ADR 0030, 0032).

The kernel facade retains the published names; this leaf imports no runtime kernel modules.
"""

import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal, cast, get_args

from pydantic import BaseModel


def published_let[T](contract: type[T]) -> type[T]:
    """Reuse a resident declaration before constructing classes that depend on it."""
    resident = sys.modules.get("heinzel.kernel._lets")
    if resident is None:
        return contract
    return cast("type[T]", vars(resident).get(contract.__name__, contract))


@published_let
@dataclass(frozen=True, kw_only=True, slots=True)
class Let:
    """Base class of everything a module can advertise."""

    __module__ = "heinzel.kernel._lets"

    name: str


@published_let
@dataclass(frozen=True, kw_only=True, slots=True)
class ServiceLet(Let):
    """A service the kernel injects, by type, into operations, info providers and other services."""

    __module__ = "heinzel.kernel._lets"

    provides: type[Any]
    factory: Callable[..., Any]


@published_let
@dataclass(frozen=True, kw_only=True, slots=True)
class CredentialLet(Let):
    """A secret a module needs (ADR 0030); `Credentials` hands out its value, `hz system credential` stores it."""

    __module__ = "heinzel.kernel._lets"

    purpose: str
    """What the credential is for and where to get one, shown by `hz system credential list` and doctor."""
    service: str | None = None
    """Where it is kept; the qualified name of the declaring module when None. Name another to share one."""
    required: bool = True
    """Whether absence itself degrades health; False when the owning feature checks conditional or alternate auth."""


@published_let
@dataclass(frozen=True, kw_only=True, slots=True)
class InfoLet(Let):
    """A section contributed to `hz system info`. The provider may ask for injected services."""

    __module__ = "heinzel.kernel._lets"

    provider: Callable[..., Mapping[str, Any] | BaseModel]


SetupPhase = Literal["identity", "membership", "connect", "work", "run"]
"""Who you are, whom you work with, which tools you use, what hz starts doing for you, and whether it runs alone."""
SETUP_PHASES: tuple[SetupPhase, ...] = get_args(SetupPhase)


@published_let
@dataclass(frozen=True, kw_only=True, slots=True)
class SetupLet(Let):
    """An interactive setup step (ADR 0032), named after its module: `hz setup <module>`, and part of `hz setup`.

    `func` is injected like an operation and asks its questions through `Prompter`; it writes settings through
    `ConfigEditor` and secrets through `Credentials`. Only interactive heads run it.
    """

    __module__ = "heinzel.kernel._lets"

    func: Callable[..., Any]
    summary: str
    required: bool = False
    """Whether `hz setup` runs it without offering to skip it."""
    phase: SetupPhase = "connect"
    """Where in `hz setup` it runs: phases run in `SETUP_PHASES` order (ADR 0032, amended)."""
