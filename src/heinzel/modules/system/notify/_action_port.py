"""The device-action part of `Notifications` (ADR 0181), over the service's `_device_action.DeviceActions`.

It also holds the notice actions `reply` and `decide` (`_notice_actions`): the grants a push carries, and the clear to
the other devices once a device acted.
"""

import threading
from collections.abc import Callable, Mapping
from datetime import datetime

from pydantic import JsonValue

from heinzel import Kernel, Notice, Notifications
from heinzel.modules.system.notify._device_action import DeviceActions
from heinzel.modules.system.notify._notice_actions import NoticeActions, NoticeDecider, kernel_replier
from heinzel.modules.system.notify._push import PushDevice, Pusher
from heinzel.modules.system.notify._push_payload import GrantOffer


class DeviceActionPort(Notifications):
    """What the web head asks about background actions; the checks themselves are in `_device_action`."""

    actions: DeviceActions
    """Background actions a device's action key signs (ADR 0181); `for_user` binds the paired devices."""
    notice_actions: NoticeActions
    """Reply and decide from a notice, with the grants its pushes carry (ADR 0176 as amended by 0181)."""
    pusher: Pusher
    push_feature: Callable[[], bool]
    push_in_background: bool

    def start_actions(self, notices: Callable[[], list[Notice]], clock: Callable[[], datetime]) -> None:
        """Make the notice actions and the check in front of every action; nothing is bound to a caller yet."""
        self.notice_actions = NoticeActions(self.pusher.directory, notices, clock, self._acted)
        self.actions = DeviceActions(self.pusher, lambda: self.push_feature(), clock, self.notice_actions.actions())  # noqa: PLW0108

    def bind_actions(self, kernel: Kernel) -> None:
        """Know the caller, and send a reply into its chat, through `kernel`."""
        self.actions.bind(kernel)
        self.notice_actions.replier = kernel_replier(kernel)

    def offer(self, notice: Notice, device: PushDevice) -> GrantOffer | None:
        """The grant `device`'s copy of `notice` carries, if any."""
        return self.notice_actions.offer(notice, device)

    def _acted(self, notice: str, device: str) -> None:
        """A device acted on `notice` from its notification: clear it from the others, like a notice shown elsewhere."""

        def clear() -> None:
            if self.pusher.on():
                self.pusher.clear_acted(notice, device, self.actions.clock())

        if self.push_in_background:
            threading.Thread(target=clear, name="hz-push-clear", daemon=True).start()
        else:
            clear()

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

    def add_notice_decider(self, key_prefix: str, decider: NoticeDecider) -> None:
        """Let notices whose key starts with `key_prefix` be decided from a notification, through `decider`."""
        self.notice_actions.deciders[key_prefix] = decider
