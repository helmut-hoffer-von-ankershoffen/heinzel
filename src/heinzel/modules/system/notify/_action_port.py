"""The device-action part of `Notifications` (ADR 0181), over the service's `_device_action.DeviceActions`."""

from collections.abc import Callable, Mapping
from datetime import datetime
from typing import TYPE_CHECKING

from pydantic import JsonValue

from heinzel import Notifications

if TYPE_CHECKING:
    from heinzel.modules.system.notify._device_action import DeviceActions
    from heinzel.modules.system.notify._notice_actions import NoticeActions, NoticeDecider


class DeviceActionPort(Notifications):
    """What the web head asks about background actions; the checks themselves are in `_device_action`."""

    actions: "DeviceActions"
    notice_actions: "NoticeActions"

    def trust_paired(self, paired: Callable[[str, datetime], bool]) -> None:
        """Learn whether a paired device still stands, from the web head (ADR 0181)."""
        self.actions.paired = paired

    def add_device_action(
        self,
        name: str,
        scope: str,
        run: Callable[[str, bytes], tuple[int, dict[str, JsonValue]]],
        enabled: Callable[[], bool],
    ) -> None:
        """Connect the background action `name`: `run` gets the verified device's id and the signed body."""
        self.actions.add(name, scope, run, enabled)

    def has_device_action(self, name: str) -> bool:
        """Whether the background action `name` exists and is on (ADR 0181)."""
        return self.actions.has(name)

    def device_action(self, name: str, headers: Mapping[str, str], body: bytes) -> tuple[int, dict[str, JsonValue]]:
        """Run a background action a device's action key signed (ADR 0181); refused unless every check holds."""
        return self.actions.run(name, headers, body)

    def add_notice_decider(self, key_prefix: str, decider: "NoticeDecider") -> None:
        """Let notices whose key starts with `key_prefix` be decided from a notification, through `decider`."""
        self.notice_actions.deciders[key_prefix] = decider
