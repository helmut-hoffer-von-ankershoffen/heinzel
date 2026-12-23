"""Everything a paired device holds here, so that removing it removes all of it (ADR 0046, 0142).

Its own token and its sign-in link stop counting with its record; the head ends what they have open. The access tokens
for MCP made on it are revoked with it here. A token whose origin isn't known, made before hz kept it, stays: whoever
asks the person first lists those too, by `words`.

Only a person removes. A pairing that went unused for 30 days ends by itself, and ends nothing but its own sign-in and
its own pushes: `let_unused_go` first unties what others may still use, then takes the record away.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from heinzel.modules.system.client._devices import SHARED_SIGN_IN, Device, Devices
from heinzel.modules.system.client._mcp_tokens import McpToken, McpTokens


@dataclass(frozen=True, slots=True)
class Removal:
    """The devices removed, or that would be, and the access tokens that go or stay."""

    devices: list[Device] = field(default_factory=list[Device])
    tokens: list[McpToken] = field(default_factory=list[McpToken])
    """Made on them: revoked with them."""
    unknown: list[McpToken] = field(default_factory=list[McpToken])
    """Of unknown origin: they stay."""

    @property
    def shared(self) -> bool:
        """Whether the sign-in the Mac app shares through iCloud is among them."""
        return any(device.name == SHARED_SIGN_IN for device in self.devices)

    def words(self) -> list[str]:
        """What else the person has to know, one sentence or two per line; none when there is nothing to say."""
        lines: list[str] = []
        if self.shared:
            lines.append(
                f"{SHARED_SIGN_IN} is every device that signs in through iCloud. While Sync Sign-in with iCloud is on "
                "in the Mac app, it makes a new one within a minute, and they all get it. To keep a lost device out, "
                "remove it from your Apple account first."
            )
        if len(self.tokens) == 1:
            lines.append(f"1 access token made there is revoked with it: {_names(self.tokens)}.")
        elif self.tokens:
            lines.append(f"{len(self.tokens)} access tokens made there are revoked with it: {_names(self.tokens)}.")
        if self.unknown:
            count = "1 access token" if len(self.unknown) == 1 else f"{len(self.unknown)} access tokens"
            verb = "stays" if len(self.unknown) == 1 else "stay"
            lines.append(
                f"{count} of unknown origin {verb}: {_names(self.unknown)}. If one was made there, revoke it under MCP "
                "in Settings."
            )
        return lines


def _names(tokens: Iterable[McpToken]) -> str:
    return ", ".join(f"{token.actor} ({token.scope})" for token in tokens)


class DeviceAccess:
    """The paired devices of this machine together with the access tokens made on them."""

    def __init__(self, devices: Devices, tokens: McpTokens) -> None:
        """Both stores of one state directory."""
        self.devices = devices
        self.tokens = tokens

    def plan(self, which: str) -> Removal:
        """What removing the device `which` (an id, or `all`) would remove; nothing changes."""
        return self._of([device for device in self.devices.paired() if which in {"all", device.id}])

    def remove(self, which: str) -> Removal:
        """Remove the device `which` (an id, or `all`) and everything of it."""
        return self._ended(self.devices.revoke(which))

    def let_unused_go(self, untie: Callable[[set[str]], object]) -> tuple[list[Device], list[str]]:
        """Take the records of the devices whose pairing ended unused away; which, and the tokens made there, by name.

        `untie` takes them off the sign-in links they share. That and their access tokens come first: afterwards a
        missing record means that a person removed the device.
        """
        due = {device.id for device in self.devices.unused()}
        if not due:
            return [], []
        untie(due)
        kept = self.tokens.untie(due)
        return self.devices.forget(due), [f"{token.actor} ({token.scope})" for token in kept]

    def _of(self, devices: list[Device]) -> Removal:
        ids = {device.id for device in devices}
        tokens = self.tokens.tokens()
        return Removal(
            devices,
            [token for token in tokens if token.device in ids],
            [token for token in tokens if token.made_on is None] if devices else [],
        )

    def _ended(self, devices: list[Device]) -> Removal:
        found = self._of(devices)
        self.tokens.revoke_all_of({device.id for device in devices})
        return found


__all__ = ["DeviceAccess", "Removal"]
