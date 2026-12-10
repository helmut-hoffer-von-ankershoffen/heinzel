"""Where the person's team repository is checked out, and what it recommends: what modules ask for by type.

A team keeps its shared state in a Git repository: roster, people files, team contracts, policies. One module knows
which team a person joined and where its checkout is, and provides it as an `OrgContext`; others read it, so that
`workflow` finds `team:` contracts without knowing how a person joined. The kernel knows neither Git nor joining.

A team repository may recommend plugins, capability bindings, credential names and contracts (proposed onboarding
ADR). A recommendation is shown with its origin and applied only when the person accepts it, to their own user
configuration (`hz org sync`): nothing in a repository binds, installs, stores or schedules anything by itself.

`heinzel.kernel._org` stays the published path and is this very module: every class and function keeps it as its
`__module__`, a setting made at either path (a test's `monkeypatch`) is seen by both, and a module loaded fresh beneath
a process that held the published module serves that resident namespace.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from heinzel.spec._published import publish_namespace as _publish_namespace

RecommendationKind = Literal["plugin", "binding", "credential", "contract"]


@dataclass(frozen=True, kw_only=True, slots=True)
class Recommendation:
    """One thing a team repository recommends to its members."""

    kind: RecommendationKind
    name: str
    """A plugin distribution, a capability, a credential as `service/name`, or a team contract's name."""
    value: str | None = None
    """The adapter a binding names, or the `sha256:<hex>` of a contract's file; None for the other kinds."""
    origin: str
    """Where it comes from, for the person to judge, e.g. `team payments (https://...), hz.yaml`."""

    @property
    def id(self) -> str:
        """How the person accepts it: `<kind>:<name>`, e.g. `binding:documents`."""
        return f"{self.kind}:{self.name}"


class OrgContext:
    """The team a person belongs to; a module provides a subclass (the `team` module in the core).

    A base class rather than a protocol, so that the kernel can inject it by type like any other service. Only what
    readers need today is here. The team repository only
    holds data: nothing in it binds a capability, stores a credential, installs a plugin or schedules a contract.
    """

    def team_checkout(self) -> Path | None:
        """The local checkout of the person's team repository; None when they haven't joined one.

        Raises:
            NotImplementedError: Always; subclasses read the person's configuration.
        """
        raise NotImplementedError

    def recommendations(self) -> tuple[Recommendation, ...]:
        """What the person's team repository recommends; nothing by default."""
        return ()

    def layer(self) -> str | None:
        """The layer the person's team declares (ADR 0040), by its module name or its plugin's name.

        E.g. `acme-payments-checkout` or `heinzel-acme-payments-checkout`; the kernel stacks the installed
        layers from it (`Kernel.layer_stack`). None, the default, when nothing
        declares one; the kernel then takes the only team layer installed.

        Raises:
            HeinzelError: If the team's declaration can't be read; the kernel reports it and stacks what is installed.
        """
        return None


@dataclass(frozen=True, kw_only=True, slots=True)
class TeamPromise:
    """What one team contract promises the team: the artifact it keeps, what it reads, and when (ADR 0054).

    The part of a team contract every member sees and holds it to; its body, its drafts and how its user runs it stay
    with that user.
    """

    contract: str
    """Its qualified name, `team:<name>`."""
    title: str
    version: str
    """The author's `version` when it has one, else the file's `sha256:<hex>`."""
    schedule: str | None
    """Five cron fields in the runner's local time, or a shortcut such as `@daily`; None when it runs only by hand."""
    writes: str
    """The artifact it keeps true, as inputs name it: `contract:team/<name>#<output>`."""
    reads: tuple[str, ...] = ()
    """The team artifacts it reads, as `contract:team/<name>#<output>`; capability reads are not team artifacts."""
    publishes: tuple[str, ...] = ()
    """The publish operations its draft is meant for, `<module>.<operation>`."""


class TeamPromises:
    """The promises your team's contracts make: a module provides a subclass (`workflow` in the core)."""

    def promises(self) -> tuple[TeamPromise, ...]:
        """Every valid team contract's promise, by contract name; nothing without a team.

        Raises:
            NotImplementedError: Always; subclasses read the team's contracts.
        """
        raise NotImplementedError


@dataclass(frozen=True, kw_only=True, slots=True)
class CalendarSpeaker:
    """The personal Heinzel that keeps the owner's calendar: who speaks the countdown, and how it looks."""

    session: str
    """Its stable session id, `hz-` and 26 characters."""
    name: str
    hat: str | None = None
    """The hat's name from the closed list, or None when the hat is left on the theme's default."""


class CalendarHeinzel:
    """The Heinzel that manages the owner's calendar: a module provides a subclass (`heinzel` in the core)."""

    def speaker(self) -> CalendarSpeaker | None:
        """The one Heinzel to speak for the calendar, or None when there is none.

        Raises:
            NotImplementedError: Always; subclasses read the roster.
        """
        raise NotImplementedError


# The kernel path stays the home of every class and function (pickles, resident processes).
_publish_namespace(globals(), "heinzel.kernel._org")
