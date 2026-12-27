"""The places a person can give their Heinzels, as the list behind "+" and in Settings shows them (ADR 0216).

The module that is hz's MCP client provides `McpPlaces`; the Heinzels' module puts their yes beside each row, and the
connectors' sign-in runs what `sign_in` gives. No row carries a program, an address or a key.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from dataclasses import dataclass
from typing import Literal

from heinzel.spec._errors import HeinzelError
from heinzel.spec._sign_in import SignInLet

State = Literal["ready", "signed-in", "unknown", "sign-in", "expired", "off", "not-possible"]
"""What a place needs: nothing, nothing more, one press, one press again, to be switched on, or what hz can't do.

`unknown` is one that never answered hz, so nobody knows whether it needs a sign-in.
"""
Source = Literal["known", "claude", "codex", "added"]
PLACE = "mcp-"
"""How the name of every place begins; no module of hz has such a name."""
GONE = "There is no such place on your list any more; look at it again"


@dataclass(frozen=True, slots=True)
class McpPlace:
    """One row of the list; `namespace` is its name among the tools, empty while no Heinzel can use it."""

    place: str
    name: str
    source: Source
    state: State
    about: str = ""
    letter: str = ""
    tools: int | None = None
    why: str = ""
    account: str = ""
    since: str | None = None
    namespace: str = ""
    last_used: str | None = None
    last_fault: tuple[str, str] | None = None
    """What went wrong the last time, in plain words, and when."""


@dataclass(frozen=True, slots=True)
class Renewed:
    """What a server offers since it was asked again; `changing` are those of `came` that change something."""

    came: list[str]
    went: list[str]
    changing: list[str]


class McpPlaces:
    """The person's places; a base class, so the kernel injects it by type. Without a provider there are none."""

    def places(self) -> list[McpPlace]:
        """Every place, from what hz knows; no server is asked for it."""
        return []

    def hidden(self) -> list[tuple[str, str]]:
        """The places the person removed and can bring back, each with its name."""
        return []

    def servers(self, places: frozenset[str]) -> frozenset[str]:
        """What the servers of these places are called among a Heinzel's tools; one without a server has no name."""
        del places
        return frozenset()

    def wake(self, names: frozenset[str]) -> None:
        """Start the servers of these names that could be used at once, beside: a Heinzel may be asked soon."""

    def refresh(self, place: str) -> Renewed:
        """Ask a place anew what it offers.

        Raises:
            HeinzelError: If it is off or can't be asked.
        """
        del place
        raise HeinzelError(GONE)

    def switch(self, place: str, *, on: bool) -> None:
        """Let every Heinzel here use a place, or none.

        Raises:
            HeinzelError: If there is no such place, or it can't be kept.
        """
        del place, on
        raise HeinzelError(GONE)

    def add(self, address: str, name: str | None) -> None:
        """Put a place on the list by its address.

        Raises:
            HeinzelError: If that is no address hz can use.
        """
        del address, name
        raise HeinzelError(GONE)

    def remove(self, place: str) -> None:
        """Take a place off the list and disconnect it; what other apps have set up stays as it is there.

        Raises:
            HeinzelError: If there is no such place, or it can't be kept.
        """
        del place
        raise HeinzelError(GONE)

    def show(self, place: str) -> None:
        """Bring a removed place back.

        Raises:
            HeinzelError: If it can't be kept.
        """
        del place
        raise HeinzelError(GONE)

    def sign_in(self, place: str) -> tuple[str, SignInLet] | None:
        """The name of a place and the sign-in hz can run there; None if there is no such place, or it needs none."""
        del place
        return None


class SignInsNow:
    """The sign-ins hz runs in this process; the connectors' module provides them. Without it there are none."""

    def running(self, name: str) -> str | None:
        """The id of the sign-in that runs for a connector or a place now."""
        del name
        return None


__all__ = ["GONE", "PLACE", "McpPlace", "McpPlaces", "Renewed", "SignInsNow", "Source", "State"]
